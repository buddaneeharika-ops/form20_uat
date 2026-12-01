"""
Election UAT Batch Processor Module

Processes multiple elections from a tracking CSV file:
1. Reads elections list from Form_20_Data.csv
2. Fetches booth-level data from database for each election
3. Runs UAT checks
4. Updates tracking file with results

Author: Election Data Team
Version: 2.0.0
"""

import os
import asyncio
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import pandas as pd
import numpy as np

try:
    import asyncpg
    HAS_ASYNCPG = True
except ImportError:
    HAS_ASYNCPG = False

from .config import (
    UATConfig, DatabaseConfig, PathConfig, ElectionParams,
    QCThresholds, DatabaseManager, ExitCode
)
from .logger import UATLogger, setup_logger, LogLevel
from .formatter import ElectionDataFormatter
from .quality_checks import QualityChecker, UATScore
from .report_generator import ReportGenerator


# Column mapping: DB columns -> CSV columns (for fetching from form_20)
DB_TO_CSV_MAPPING = {
    'el_year': 'Election Year',
    'el_type': 'Election Type',
    'ac_no': 'AC',
    'booth_no': 'Booth',
    'party_abb': 'org_abb',
    'ca_full_name': 'Candidate_Name',
    'votes': 'Votes',
    'booth_rank': 'Rank_Booth_Wise',
    'booth_name': 'Booth_Name',
    'state_abb': 'State_abb'
}

# Target column order and dtypes
TARGET_COLUMNS = [
    'State_abb', 'Booth_Name', 'Election Year', 'Election Type',
    'AC', 'Booth', 'org_abb', 'Candidate_Name', 'Votes', 'Rank_Booth_Wise'
]

TARGET_DTYPES = {
    'Election Year': 'int64',
    'Election Type': 'str',
    'AC': 'int64',
    'Booth': 'str',
    'org_abb': 'str',
    'Candidate_Name': 'str',
    'Votes': 'int64',
    'Rank_Booth_Wise': 'int64',
    'Booth_Name': 'str',
    'State_abb': 'str'
}


@dataclass
class ElectionResult:
    """Result of UAT processing for a single election."""
    state: str
    year: int
    election_type: str
    uat_score: float = 0.0
    total_acs_retro: int = 0
    total_acs_form20: int = 0
    missing_acs: int = 0
    total_rows: int = 0
    error_rows: int = 0
    status: str = "pending"
    error_message: str = ""
    
    # Detailed scores
    vote_score: float = 0.0
    metadata_score: float = 0.0
    candidate_score: float = 0.0
    ranking_score: float = 0.0


@dataclass
class BatchConfig:
    """Configuration for batch processing."""
    tracking_csv: Path
    output_base_dir: Path
    temp_dir: Path = field(default_factory=lambda: Path(tempfile.gettempdir()) / "uat_batch")
    max_concurrent: int = 1  # Process one at a time for stability
    save_individual_reports: bool = True
    update_tracking_file: bool = True


class BatchProcessor:
    """
    Batch processor for running UAT on multiple elections.
    
    Reads a tracking CSV with (state, year, type) combinations,
    fetches data from database, runs UAT, and updates results.
    """
    
    def __init__(
        self,
        batch_config: BatchConfig,
        db_config: DatabaseConfig,
        thresholds: QCThresholds,
        logger: UATLogger
    ):
        """
        Initialize batch processor.
        
        Args:
            batch_config: Batch processing configuration
            db_config: Database configuration
            thresholds: QC thresholds
            logger: Logger instance
        """
        self.batch_config = batch_config
        self.db_config = db_config
        self.thresholds = thresholds
        self.logger = logger
        self.results: List[ElectionResult] = []
        
        # Ensure directories exist
        self.batch_config.temp_dir.mkdir(parents=True, exist_ok=True)
        self.batch_config.output_base_dir.mkdir(parents=True, exist_ok=True)
    
    def load_tracking_file(self) -> pd.DataFrame:
        """Load the tracking CSV file."""
        self.logger.info(f"Loading tracking file: {self.batch_config.tracking_csv}")
        
        df = pd.read_csv(self.batch_config.tracking_csv)
        
        # Standardize column names
        df.columns = df.columns.str.strip().str.lower()
        
        # Ensure required columns exist
        required = ['state_abb', 'el_year', 'el_type']
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns: {missing}")
        
        self.logger.info(f"Found {len(df)} elections to process")
        return df
    
    async def fetch_election_data(
        self,
        pool,
        state: str,
        year: int,
        el_type: str
    ) -> Tuple[pd.DataFrame, int]:
        """
        Fetch booth-level data for a specific election from database.
        
        Schema:
        - form_20: form20_id, el_res_id, state_abb, ac_no, booth_name, booth_no, 
                   el_id, party_abb, ca_full_name, votes, booth_rank
        - election: el_id, el_year, el_type
        
        Returns:
            Tuple of (DataFrame with election data, count of ACs in retro)
        """
        # Ensure proper types
        state = str(state).strip().upper()
        year = int(year)
        el_type = str(el_type).strip().upper()
        
        # Join form_20 with election table to get el_year and el_type
        # Using explicit public schema for all tables
        query = """
            SELECT 
                e.el_year,
                e.el_type,
                f.ac_no,
                f.booth_no,
                f.party_abb,
                f.ca_full_name,
                f.votes,
                f.booth_rank,
                f.booth_name,
                f.state_abb
            FROM public.form_20 f 
            JOIN public.election e ON e.el_id = f.el_id 
            WHERE f.state_abb = $1 AND e.el_year = $2 AND e.el_type = $3
        """
        
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(query, state, year, el_type)
        except Exception as e:
            self.logger.error(f"  Query failed (form_20): {e}")
            raise
        
        if not rows:
            return pd.DataFrame(), 0
        
        df = pd.DataFrame([dict(row) for row in rows])
        
        # Rename columns to match UAT expected format
        df = df.rename(columns=DB_TO_CSV_MAPPING)
        
        # Apply dtypes
        for col, dtype in TARGET_DTYPES.items():
            if col in df.columns:
                if dtype == 'str':
                    df[col] = df[col].astype(str)
                elif dtype == 'int64':
                    df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0).astype('int64')
        
        # Reorder columns
        available_cols = [c for c in TARGET_COLUMNS if c in df.columns]
        df = df[available_cols]
        
        # Get count of ACs in retro (election_result table) for this election
        # election_result has el_id, need to join with election to filter by year/type
        retro_query = """
            SELECT COUNT(DISTINCT er.ac_no) as ac_count
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE er.state_abb = $1 AND e.el_year = $2 AND e.el_type = $3
        """
        try:
            async with pool.acquire() as conn:
                retro_result = await conn.fetchrow(retro_query, state, year, el_type)
                retro_ac_count = retro_result['ac_count'] if retro_result else 0
        except Exception as e:
            self.logger.warning(f"  Retro query failed: {e}")
            retro_ac_count = 0
        
        return df, retro_ac_count
    
    def run_uat_for_dataframe(
        self,
        df: pd.DataFrame,
        state: str,
        year: int,
        el_type: str
    ) -> Tuple[UATScore, Dict, int]:
        """
        Run UAT checks on a DataFrame.
        
        Returns:
            Tuple of (UATScore, check_results dict, error_count)
        """
        # Create temporary CSV file
        temp_file = self.batch_config.temp_dir / f"{state}_{year}_{el_type}.csv"
        df.to_csv(temp_file, index=False)
        
        try:
            # Build config for this election
            election_params = ElectionParams(
                state=state,
                year=year,
                election_type=el_type
            )
            
            # Output directory for this election
            election_output_dir = self.batch_config.output_base_dir / state
            election_output_dir.mkdir(parents=True, exist_ok=True)
            
            paths = PathConfig(
                input_csv=temp_file,
                output_report_dir=election_output_dir,
                clean_output_dir=election_output_dir / "clean",
                log_dir=self.batch_config.output_base_dir / "logs"
            )
            
            config = UATConfig(
                db=self.db_config,
                paths=paths,
                election=election_params,
                thresholds=self.thresholds
            )
            
            # Create a sub-logger for this election
            election_logger = UATLogger(
                name=f"uat_{state}_{year}_{el_type}",
                log_dir=paths.log_dir,
                enable_file_logging=False,  # Use main logger
                console_level=LogLevel.WARNING  # Reduce console noise
            )
            
            # Initialize database manager
            db_manager = DatabaseManager(self.db_config, election_logger.get_logger())
            db_manager.connect()
            
            try:
                # Format data
                formatter = ElectionDataFormatter(config, election_logger)
                formatted_df, raw_df = formatter.load_and_format()
                
                if formatted_df is None or formatted_df.empty:
                    raise ValueError("No data after formatting")
                
                # Run quality checks
                checker = QualityChecker(config, db_manager, election_logger)
                df_with_remarks, vote_comparison, deviation_df, uat_score = checker.perform_all_checks(
                    formatted_df, raw_df
                )
                
                # Count errors
                remark_cols = [c for c in df_with_remarks.columns if c.startswith('REMARK')]
                error_mask = (df_with_remarks[remark_cols].astype(str)
                             .replace('', np.nan).notna().any(axis=1))
                error_count = int(error_mask.sum())
                
                # Generate reports if requested
                if self.batch_config.save_individual_reports:
                    report_gen = ReportGenerator(config, election_logger)
                    report_gen.generate_all_reports(
                        df_with_remarks, vote_comparison, deviation_df,
                        uat_score, checker.check_results
                    )
                
                return uat_score, checker.check_results, error_count
                
            finally:
                db_manager.disconnect()
                
        finally:
            # Clean up temp file
            if temp_file.exists():
                temp_file.unlink()
    
    async def process_single_election(
        self,
        pool,
        state: str,
        year: int,
        el_type: str
    ) -> ElectionResult:
        """Process a single election and return results."""
        result = ElectionResult(
            state=state,
            year=year,
            election_type=el_type
        )
        
        try:
            self.logger.info(f"Processing: {state} {year} {el_type}")
            
            # Ensure proper types for DB query
            state = str(state).strip().upper()
            year = int(year)
            el_type = str(el_type).strip().upper()
            
            # Fetch data from database
            df, retro_ac_count = await self.fetch_election_data(pool, state, year, el_type)
            
            if df.empty:
                result.status = "no_data"
                result.error_message = "No form_20 data found"
                self.logger.warning(f"  No data found for {state} {year} {el_type}")
                return result
            
            result.total_rows = len(df)
            result.total_acs_retro = retro_ac_count
            result.total_acs_form20 = df['AC'].nunique() if 'AC' in df.columns else 0
            result.missing_acs = max(0, retro_ac_count - result.total_acs_form20)
            
            # Run UAT (this is synchronous)
            uat_score, check_results, error_count = self.run_uat_for_dataframe(
                df, state, year, el_type
            )
            
            result.uat_score = round(float(uat_score.total_score), 2)
            result.vote_score = round(float(uat_score.vote_score), 2)
            result.metadata_score = round(float(uat_score.metadata_score), 2)
            result.candidate_score = round(float(uat_score.candidate_score), 2)
            result.ranking_score = round(float(uat_score.ranking_score), 2)
            result.error_rows = error_count
            result.status = "completed"
            
            self.logger.info(f"  ✓ UAT Score: {result.uat_score}/100 ({result.total_rows:,} rows)")
            
        except Exception as e:
            result.status = "error"
            result.error_message = str(e)
            self.logger.error(f"  ✗ Error: {e}")
            import traceback
            self.logger.debug(traceback.format_exc())
        
        return result
    
    async def process_all(self) -> pd.DataFrame:
        """
        Process all elections in the tracking file.
        
        Returns:
            DataFrame with results for all elections
        """
        if not HAS_ASYNCPG:
            raise ImportError("asyncpg is required for batch processing. Install with: pip install asyncpg")
        
        # Load tracking file
        tracking_df = self.load_tracking_file()
        
        self.logger.log_section("BATCH PROCESSING")
        self.logger.info(f"Elections to process: {len(tracking_df)}")
        
        # Create database pool
        pool = await asyncpg.create_pool(
            user=self.db_config.user,
            password=self.db_config.password,
            database=self.db_config.database,
            host=self.db_config.host,
            port=self.db_config.port,
            min_size=2,
            max_size=5
        )
        
        try:
            # Test query to verify schema access
            self.logger.info("Testing database schema access...")
            async with pool.acquire() as conn:
                # Check which schemas contain 'election' table
                schema_query = """
                    SELECT table_schema, table_name 
                    FROM information_schema.tables 
                    WHERE table_name = 'election'
                """
                schemas = await conn.fetch(schema_query)
                self.logger.info(f"  'election' table found in schemas: {[(r['table_schema'], r['table_name']) for r in schemas]}")
                
                # Check election table columns
                test_query = """
                    SELECT column_name 
                    FROM information_schema.columns 
                    WHERE table_schema = 'public' AND table_name = 'election'
                    ORDER BY ordinal_position
                """
                cols = await conn.fetch(test_query)
                election_cols = [r['column_name'] for r in cols]
                self.logger.info(f"  public.election columns: {election_cols}")
                
                # Test the actual query we'll use
                test_query_actual = """
                    SELECT e.el_year, e.el_type, f.state_abb, COUNT(*) as cnt
                    FROM public.form_20 f 
                    JOIN public.election e ON e.el_id = f.el_id 
                    GROUP BY e.el_year, e.el_type, f.state_abb
                    LIMIT 5
                """
                test_result = await conn.fetch(test_query_actual)
                self.logger.info(f"  Test query returned {len(test_result)} rows")
                if test_result:
                    self.logger.info(f"  Sample: {dict(test_result[0])}")
            
            # Process each election
            for idx, row in tracking_df.iterrows():
                state = str(row['state_abb']).strip().upper()
                year = int(row['el_year'])
                el_type = str(row['el_type']).strip().upper()
                
                result = await self.process_single_election(pool, state, year, el_type)
                self.results.append(result)
                
        finally:
            await pool.close()
        
        # Create results DataFrame
        results_df = self._create_results_dataframe()
        
        # Update tracking file if requested
        if self.batch_config.update_tracking_file:
            self._update_tracking_file(results_df)
        
        # Print summary
        self._print_summary()
        
        return results_df
    
    def _create_results_dataframe(self) -> pd.DataFrame:
        """Create DataFrame from results."""
        data = []
        for r in self.results:
            data.append({
                'state_abb': r.state,
                'el_year': r.year,
                'el_type': r.election_type,
                'UAT_Score': r.uat_score if r.status == 'completed' else None,
                'Total_Acs_in_Retro': r.total_acs_retro,
                'Total_Acs_in_Form20': r.total_acs_form20,
                'Total_Missing_Acs': r.missing_acs,
                'Vote_Score': r.vote_score if r.status == 'completed' else None,
                'Metadata_Score': r.metadata_score if r.status == 'completed' else None,
                'Candidate_Score': r.candidate_score if r.status == 'completed' else None,
                'Ranking_Score': r.ranking_score if r.status == 'completed' else None,
                'Total_Rows': r.total_rows,
                'Error_Rows': r.error_rows,
                'Status': r.status,
                'Error_Message': r.error_message if r.error_message else None
            })
        return pd.DataFrame(data)
    
    def _update_tracking_file(self, results_df: pd.DataFrame) -> None:
        """Update the original tracking file with results."""
        # Create backup
        backup_path = self.batch_config.tracking_csv.with_suffix('.csv.bak')
        
        # Load original
        original_df = pd.read_csv(self.batch_config.tracking_csv)
        original_df.columns = original_df.columns.str.strip().str.lower()
        
        # Merge results
        merge_cols = ['state_abb', 'el_year', 'el_type']
        results_df.columns = results_df.columns.str.lower()
        
        # Update columns that exist in original
        for col in results_df.columns:
            if col in original_df.columns and col not in merge_cols:
                # Create mapping
                mapping = results_df.set_index(merge_cols)[col].to_dict()
                original_df[col] = original_df.apply(
                    lambda row: mapping.get((row['state_abb'], row['el_year'], row['el_type']), row[col]),
                    axis=1
                )
        
        # Save backup and updated file
        original_df.to_csv(backup_path, index=False)
        original_df.to_csv(self.batch_config.tracking_csv, index=False)
        
        self.logger.info(f"Updated tracking file: {self.batch_config.tracking_csv}")
        self.logger.info(f"Backup saved: {backup_path}")
    
    def _print_summary(self) -> None:
        """Print processing summary."""
        self.logger.log_section("BATCH PROCESSING SUMMARY")
        
        completed = [r for r in self.results if r.status == 'completed']
        errors = [r for r in self.results if r.status == 'error']
        no_data = [r for r in self.results if r.status == 'no_data']
        
        self.logger.info(f"Total elections: {len(self.results)}")
        self.logger.info(f"  Completed: {len(completed)}")
        self.logger.info(f"  No data:   {len(no_data)}")
        self.logger.info(f"  Errors:    {len(errors)}")
        
        if completed:
            scores = [r.uat_score for r in completed]
            self.logger.info(f"\nUAT Score Statistics:")
            self.logger.info(f"  Average: {np.mean(scores):.2f}")
            self.logger.info(f"  Min:     {np.min(scores):.2f}")
            self.logger.info(f"  Max:     {np.max(scores):.2f}")
            
            # Score distribution
            excellent = len([s for s in scores if s >= 90])
            good = len([s for s in scores if 70 <= s < 90])
            fair = len([s for s in scores if 50 <= s < 70])
            poor = len([s for s in scores if s < 50])
            
            self.logger.info(f"\nScore Distribution:")
            self.logger.info(f"  Excellent (≥90): {excellent}")
            self.logger.info(f"  Good (70-89):    {good}")
            self.logger.info(f"  Fair (50-69):    {fair}")
            self.logger.info(f"  Poor (<50):      {poor}")


def run_batch_sync(
    tracking_csv: str,
    output_dir: str,
    db_config: DatabaseConfig,
    thresholds: Optional[QCThresholds] = None,
    logger: Optional[UATLogger] = None
) -> pd.DataFrame:
    """
    Synchronous wrapper to run batch processing.
    
    Args:
        tracking_csv: Path to tracking CSV file
        output_dir: Base output directory for reports
        db_config: Database configuration
        thresholds: QC thresholds (optional)
        logger: Logger instance (optional)
        
    Returns:
        DataFrame with results
    """
    if logger is None:
        logger = setup_logger("batch_uat", Path(output_dir) / "logs", verbose=True)
    
    if thresholds is None:
        thresholds = QCThresholds()
    
    batch_config = BatchConfig(
        tracking_csv=Path(tracking_csv),
        output_base_dir=Path(output_dir),
        save_individual_reports=True,
        update_tracking_file=True
    )
    
    processor = BatchProcessor(batch_config, db_config, thresholds, logger)
    
    # Run async processing
    return asyncio.run(processor.process_all())
