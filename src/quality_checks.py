"""
Election UAT Quality Checks Module

Provides comprehensive data quality validation checks including:
- Metadata validation (year, election type, state)
- Candidate and party validation against reference data
- Vote total reconciliation
- Duplicate and deviation detection
- NEW: Top-N candidate ranking validation
- UAT Score calculation

Author: Election Data Team
Version: 2.0.0
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple, Any
from enum import Enum

import pandas as pd
import numpy as np

from .config import (
    UATConfig, ElectionParams, DatabaseManager, 
    CheckStatus, QCThresholds
)
from .logger import UATLogger


@dataclass
class CheckResult:
    """Result of a single quality check."""
    name: str
    status: CheckStatus
    passed_count: int = 0
    failed_count: int = 0
    total_count: int = 0
    failed_row_ids: List[int] = field(default_factory=list)
    details: str = ""
    score_contribution: float = 0.0
    
    @property
    def pass_rate(self) -> float:
        """Calculate pass rate as percentage."""
        if self.total_count == 0:
            return 100.0
        return (self.passed_count / self.total_count) * 100


@dataclass
class UATScore:
    """UAT Score breakdown and calculation."""
    # Component scores (0-100 scale)
    vote_score: float = 0.0
    metadata_score: float = 0.0
    candidate_score: float = 0.0
    ranking_score: float = 0.0
    
    # AC-level details
    ac_scores: Dict[int, float] = field(default_factory=dict)
    failing_acs: List[int] = field(default_factory=list)
    
    # Weights from config
    weights: QCThresholds = field(default_factory=QCThresholds)
    
    @property
    def total_score(self) -> float:
        """Calculate weighted total UAT score."""
        return (
            self.vote_score * self.weights.weight_votes +
            self.metadata_score * self.weights.weight_metadata +
            self.candidate_score * self.weights.weight_candidate +
            self.ranking_score * self.weights.weight_ranking
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for reporting."""
        return {
            'total_score': round(float(self.total_score), 2),
            'vote_score': round(float(self.vote_score), 2),
            'metadata_score': round(float(self.metadata_score), 2),
            'candidate_score': round(float(self.candidate_score), 2),
            'ranking_score': round(float(self.ranking_score), 2),
            'vote_weight': float(self.weights.weight_votes),
            'metadata_weight': float(self.weights.weight_metadata),
            'candidate_weight': float(self.weights.weight_candidate),
            'ranking_weight': float(self.weights.weight_ranking),
            'failing_ac_count': len(self.failing_acs),
            'failing_acs': [int(ac) for ac in self.failing_acs[:10]]  # Convert to native int
        }


class QualityChecker:
    """
    Comprehensive quality checker for election data.
    
    Performs all validation checks and calculates UAT scores.
    """
    
    # Remark column names
    REMARK_COLUMNS = [
        'REMARK_YEAR',
        'REMARK_ELECTION_TYPE',
        'REMARK_STATE',
        'REMARK_BOOTH_NO',
        'REMARK_ORG_ABB',
        'REMARK_CANDIDATE_NAME',
        'REMARK_VOTES',
        'REMARK_CANDIDATE_PARTY_MAPPING',
        'REMARK_DUPLICATE_ROW',
        'REMARK_DEVIATION',
        'REMARK_VOTE_TOTALS',
        'REMARK_RANKING'
    ]
    
    def __init__(
        self, 
        config: UATConfig, 
        db_manager: DatabaseManager,
        logger: UATLogger
    ):
        """
        Initialize the quality checker.
        
        Args:
            config: UAT configuration
            db_manager: Database manager for reference data
            logger: Logger instance
        """
        self.config = config
        self.db = db_manager
        self.logger = logger
        self.thresholds = config.thresholds
        
        # Results storage
        self.check_results: Dict[str, CheckResult] = {}
        self.uat_score = UATScore(weights=self.thresholds)
        
        # Reference data (lazy loaded)
        self._retro_parties: Optional[Set[str]] = None
        self._retro_names: Optional[Set[str]] = None
        self._retro_mappings: Optional[Set[Tuple[str, str]]] = None
        self._retro_vote_totals: Optional[pd.DataFrame] = None
        self._retro_rankings: Optional[pd.DataFrame] = None
    
    def _load_reference_data(self) -> bool:
        """
        Load all reference data from database.
        
        Returns:
            True if all data loaded successfully, False otherwise
        """
        self.logger.info("Loading reference data from database...")
        
        try:
            election = self.config.election
            
            self._retro_parties = self.db.get_party_abbreviations(election)
            self._retro_names = self.db.get_candidate_names(election)
            self._retro_mappings = self.db.get_candidate_party_mappings(election)
            self._retro_vote_totals = self.db.get_ac_vote_totals(election)
            self._retro_rankings = self.db.get_ac_candidate_rankings(election)
            
            if not all([self._retro_parties, self._retro_names, 
                       not self._retro_vote_totals.empty]):
                self.logger.warning("Some reference data is empty")
                return False
            
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to load reference data: {e}")
            return False
    
    def perform_all_checks(
        self, 
        formatted_df: pd.DataFrame, 
        raw_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, UATScore]:
        """
        Perform all quality checks on the data.
        
        Args:
            formatted_df: Formatted DataFrame for DB insertion
            raw_df: Raw DataFrame for QC checks
            
        Returns:
            Tuple of (df_with_remarks, vote_comparison_df, deviation_df, uat_score)
        """
        self.logger.log_section("Quality Checks Execution")
        
        # Initialize remark columns
        df = formatted_df.copy()
        for col in self.REMARK_COLUMNS:
            df[col] = ''
        
        # Load reference data
        if not self._load_reference_data():
            self.logger.warning("Reference data not fully loaded - some checks will be skipped")
        
        # Run duplicate/deviation checks first (uses raw_df)
        duplicate_ids, deviation_ids, deviation_df = self._check_duplicates_and_deviations(raw_df)
        df.loc[df['unique_row_id'].isin(duplicate_ids), 'REMARK_DUPLICATE_ROW'] = 'Duplicate row;'
        df.loc[df['unique_row_id'].isin(deviation_ids), 'REMARK_DEVIATION'] = 'Booth candidate count deviation;'
        
        # Metadata checks
        df = self._check_year(df)
        df = self._check_election_type(df)
        df = self._check_state(df)
        df = self._check_booth_number(df)
        
        # Data validation checks
        df = self._check_party(df)
        df = self._check_candidate_name_formatting(df)
        df = self._check_candidate_name_against_retro(df)
        df = self._check_votes(df)
        df = self._check_candidate_party_mapping(df)
        
        # Vote totals reconciliation
        vote_comparison_df = self._check_vote_totals(df)
        if vote_comparison_df is not None:
            failing_acs = vote_comparison_df[
                vote_comparison_df['percent_diff'] > self.thresholds.vote_tolerance_percent
            ]['cr_cons_id']
            df.loc[df['cr_cons_id'].isin(failing_acs), 'REMARK_VOTE_TOTALS'] = 'AC vote total outside tolerance;'
        
        # NEW: Top-N ranking check
        ranking_comparison_df = self._check_top_n_rankings(df)
        
        # Calculate UAT Score
        self._calculate_uat_score(df, vote_comparison_df, ranking_comparison_df)
        
        # Log summary
        self.logger.log_summary()
        
        return df, vote_comparison_df, deviation_df, self.uat_score
    
    def _check_year(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check that all years match expected value."""
        check_name = "Year Validation"
        self.logger.log_check_start(check_name)
        
        expected = self.config.election.year
        mismatch_mask = df['year'] != expected
        
        df.loc[mismatch_mask, 'REMARK_YEAR'] = f'Year mismatch (expected {expected});'
        
        failed_count = mismatch_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df),
            failed_row_ids=df[mismatch_mask]['unique_row_id'].tolist()
        )
        self.check_results['year'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, f"All {len(df)} rows match year {expected}")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_election_type(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check that all election types match expected value."""
        check_name = "Election Type Validation"
        self.logger.log_check_start(check_name)
        
        expected = self.config.election.election_type
        mismatch_mask = df['e_type'].str.strip().str.upper() != expected.upper()
        
        df.loc[mismatch_mask, 'REMARK_ELECTION_TYPE'] = f'Type mismatch (expected {expected});'
        
        failed_count = mismatch_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['election_type'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, f"All rows match type '{expected}'")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_state(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check that all state abbreviations match expected value."""
        check_name = "State Validation"
        self.logger.log_check_start(check_name)
        
        expected = self.config.election.state
        mismatch_mask = df['cr_state'].str.strip().str.upper() != expected.upper()
        
        df.loc[mismatch_mask, 'REMARK_STATE'] = f'State mismatch (expected {expected});'
        
        failed_count = mismatch_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['state'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, f"All rows match state '{expected}'")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_booth_number(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check for blank or zero booth numbers."""
        check_name = "Booth Number Validation"
        self.logger.log_check_start(check_name)
        
        booth_str = df['booth_no_voterroll'].astype(str).str.strip()
        invalid_mask = (booth_str == '') | (booth_str == '0') | (booth_str.str.lower() == 'nan')
        
        df.loc[invalid_mask, 'REMARK_BOOTH_NO'] = 'Invalid booth number (blank or zero);'
        
        failed_count = invalid_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['booth_number'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, "No invalid booth numbers")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_party(self, df: pd.DataFrame) -> pd.DataFrame:
        """Validate party abbreviations against reference data."""
        check_name = "Party Abbreviation Validation"
        self.logger.log_check_start(check_name)
        
        if not self._retro_parties:
            self.logger.log_check_skipped(check_name, "No reference party data available")
            return df
        
        invalid_mask = ~df['candidate_party'].isin(self._retro_parties)
        
        df.loc[invalid_mask, 'REMARK_ORG_ABB'] = 'Invalid party abbreviation;'
        
        failed_count = invalid_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['party'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, "All party abbreviations valid")
        else:
            invalid_parties = df[invalid_mask]['candidate_party'].unique()[:5]
            self.logger.log_check_failed(
                check_name, failed_count, 
                f"Invalid parties include: {list(invalid_parties)}"
            )
        
        return df
    
    def _check_candidate_name_formatting(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check candidate name formatting (digits, extra spaces)."""
        check_name = "Candidate Name Formatting"
        self.logger.log_check_start(check_name)
        
        # Skip names with suffix pattern like _1, _2 (disambiguated names)
        original_mask = ~df['candidate_name'].str.contains(r'_\d+$', na=False)
        
        # Check for digits in names
        digit_mask = original_mask & df['candidate_name'].str.contains(r'\d', regex=True, na=False)
        df.loc[digit_mask, 'REMARK_CANDIDATE_NAME'] = (
            df.loc[digit_mask, 'REMARK_CANDIDATE_NAME'].fillna('') + 'Contains digits;'
        )
        
        # Check for extra spaces
        space_mask = original_mask & df['candidate_name'].str.contains(r'\s{2,}', regex=True, na=False)
        df.loc[space_mask, 'REMARK_CANDIDATE_NAME'] = (
            df.loc[space_mask, 'REMARK_CANDIDATE_NAME'].fillna('') + 'Extra spaces;'
        )
        
        failed_count = (digit_mask | space_mask).sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.WARNING,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['name_formatting'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, "No formatting issues")
        else:
            self.logger.log_check_warning(check_name, f"{failed_count} names have formatting issues")
        
        return df
    
    def _check_candidate_name_against_retro(self, df: pd.DataFrame) -> pd.DataFrame:
        """Validate candidate names against reference data."""
        check_name = "Candidate Name Validation"
        self.logger.log_check_start(check_name)
        
        if not self._retro_names:
            self.logger.log_check_skipped(check_name, "No reference candidate data available")
            return df
        
        # Normalize reference names (lowercase, no spaces)
        retro_normalized = {
            name.lower().replace(" ", "") 
            for name in self._retro_names if isinstance(name, str)
        }
        
        # Normalize input names (remove suffix, lowercase, no spaces)
        df['_temp_name'] = (
            df['candidate_name']
            .astype(str)
            .str.replace(r'_\d+$', '', regex=True)
            .str.lower()
            .str.replace(" ", "", regex=False)
        )
        
        unmatched_mask = ~df['_temp_name'].isin(retro_normalized)
        
        df.loc[unmatched_mask, 'REMARK_CANDIDATE_NAME'] = (
            df.loc[unmatched_mask, 'REMARK_CANDIDATE_NAME'].fillna('') + 
            'Name not in reference data;'
        )
        
        df.drop(columns=['_temp_name'], inplace=True)
        
        failed_count = unmatched_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['candidate_name'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, "All candidate names valid")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_votes(self, df: pd.DataFrame) -> pd.DataFrame:
        """Check for implausibly high vote counts at booth level."""
        check_name = "Vote Count Validation"
        self.logger.log_check_start(check_name)
        
        max_threshold = self.thresholds.max_booth_votes
        high_mask = df['votes'] > max_threshold
        
        df.loc[high_mask, 'REMARK_VOTES'] = f'Exceeds max threshold ({max_threshold});'
        
        failed_count = high_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.WARNING,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['votes'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, f"All votes within threshold ({max_threshold})")
        else:
            self.logger.log_check_warning(check_name, f"{failed_count} rows with high vote counts")
        
        return df
    
    def _check_candidate_party_mapping(self, df: pd.DataFrame) -> pd.DataFrame:
        """Validate candidate-party combinations against reference data."""
        check_name = "Candidate-Party Mapping Validation"
        self.logger.log_check_start(check_name)
        
        if not self._retro_mappings:
            self.logger.log_check_skipped(check_name, "No reference mapping data available")
            return df
        
        # Remove suffix from candidate names for comparison
        df['_temp_name'] = df['candidate_name'].str.replace(r'_\d+$', '', regex=True)
        
        # Check if (name, party) tuple exists in reference
        unmatched_mask = ~df.apply(
            lambda row: (row['_temp_name'], row['candidate_party']) in self._retro_mappings,
            axis=1
        )
        
        df.loc[unmatched_mask, 'REMARK_CANDIDATE_PARTY_MAPPING'] = 'Combination not in reference;'
        df.drop(columns=['_temp_name'], inplace=True)
        
        failed_count = unmatched_mask.sum()
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(df) - failed_count,
            failed_count=failed_count,
            total_count=len(df)
        )
        self.check_results['candidate_party_mapping'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(check_name, "All mappings valid")
        else:
            self.logger.log_check_failed(check_name, failed_count)
        
        return df
    
    def _check_duplicates_and_deviations(
        self, 
        raw_df: pd.DataFrame
    ) -> Tuple[pd.Series, pd.Series, pd.DataFrame]:
        """
        Check for duplicate rows and candidate count deviations.
        
        Args:
            raw_df: Raw DataFrame with original column names
            
        Returns:
            Tuple of (duplicate_ids, deviation_ids, deviation_report_df)
        """
        check_name = "Duplicate and Deviation Check"
        self.logger.log_check_start(check_name)
        
        # Define duplicate key columns
        dup_cols = ['election_year', 'election_type', 'AC', 'booth', 
                   'candidate_name_original', 'org_abb']
        
        # Find duplicates
        duplicates_df = raw_df[raw_df.duplicated(subset=dup_cols, keep=False)]
        duplicate_ids = duplicates_df['unique_row_id'] if not duplicates_df.empty else pd.Series(dtype='int')
        
        dup_count = len(duplicate_ids.unique()) if not duplicate_ids.empty else 0
        if dup_count > 0:
            self.logger.log_check_warning("Duplicate Check", f"{dup_count} duplicate rows found")
        else:
            self.logger.log_check_passed("Duplicate Check", "No duplicates")
        
        # Check candidate count deviations (AC vs booth level)
        raw_df['_key'] = raw_df['candidate_name'] + " - " + raw_df['org_abb']
        
        ac_counts = raw_df.groupby('AC')['_key'].nunique().reset_index(name='ac_candidate_count')
        booth_counts = raw_df.groupby(['AC', 'booth_numeric'])['_key'].nunique().reset_index(
            name='booth_candidate_count'
        )
        
        merged = pd.merge(ac_counts, booth_counts, on='AC', how='outer')
        merged['deviation'] = merged['ac_candidate_count'] - merged['booth_candidate_count']
        
        deviations = merged[merged['deviation'] != 0].copy()
        
        if not deviations.empty:
            failing_rows = raw_df.merge(
                deviations[['AC', 'booth_numeric']], 
                on=['AC', 'booth_numeric'], 
                how='inner'
            )
            deviation_ids = failing_rows['unique_row_id']
            self.logger.log_check_warning(
                "Deviation Check", 
                f"{len(deviations)} AC-booth combinations have candidate count deviations"
            )
        else:
            deviation_ids = pd.Series(dtype='int')
            self.logger.log_check_passed("Deviation Check", "No deviations")
        
        raw_df.drop(columns=['_key'], inplace=True)
        
        return duplicate_ids, deviation_ids, deviations
    
    def _check_vote_totals(self, df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """
        Reconcile AC-level vote totals with reference data.
        
        Returns:
            DataFrame with vote comparison by AC
        """
        check_name = "AC Vote Total Reconciliation"
        self.logger.log_check_start(check_name)
        
        if self._retro_vote_totals is None or self._retro_vote_totals.empty:
            self.logger.log_check_skipped(check_name, "No reference vote data available")
            return None
        
        # Calculate current totals by AC
        current_totals = df.groupby('cr_cons_id')['votes'].sum().reset_index(
            name='current_total_votes'
        )
        
        # Merge with reference
        comparison = pd.merge(
            current_totals, 
            self._retro_vote_totals, 
            on='cr_cons_id', 
            how='left'
        )
        
        # Calculate differences
        comparison['difference'] = comparison['current_total_votes'] - comparison['retro_total_votes']
        comparison['percent_diff'] = np.abs(
            comparison['difference'] / comparison['retro_total_votes'].replace(0, np.nan)
        )
        
        tolerance = self.thresholds.vote_tolerance_percent
        failing_acs = comparison[comparison['percent_diff'] > tolerance]
        
        failed_count = len(failing_acs)
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if failed_count == 0 else CheckStatus.FAILED,
            passed_count=len(comparison) - failed_count,
            failed_count=failed_count,
            total_count=len(comparison),
            details=f"Tolerance: {tolerance*100:.1f}%"
        )
        self.check_results['vote_totals'] = result
        
        if failed_count == 0:
            self.logger.log_check_passed(
                check_name, 
                f"All {len(comparison)} ACs within {tolerance*100:.1f}% tolerance"
            )
        else:
            self.logger.log_check_failed(
                check_name, 
                failed_count,
                f"ACs outside tolerance: {failing_acs['cr_cons_id'].tolist()[:5]}"
            )
        
        return comparison
    
    def _check_top_n_rankings(self, df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """
        Validate top-N candidate rankings at AC level against reference data.
        
        This check:
        1. Aggregates booth-level data to AC-level candidate totals
        2. Ranks candidates by total votes within each AC
        3. Compares top-N rankings with reference data
        
        When top_n=1, this validates that the winner matches in each AC.
        
        Returns:
            DataFrame with ranking comparison by AC
        """
        top_n = self.thresholds.top_n_candidates
        
        # Dynamic check name based on top_n
        if top_n == 1:
            check_name = "Winner Validation (Top-1 Ranking)"
        else:
            check_name = f"Top-{top_n} Ranking Validation"
        
        self.logger.log_check_start(check_name)
        
        if self._retro_rankings is None or self._retro_rankings.empty:
            self.logger.log_check_skipped(check_name, "No reference ranking data available")
            return None
        
        top_n = self.thresholds.top_n_candidates
        
        # Aggregate current data to AC-level
        current_ac = df.groupby(['cr_cons_id', 'candidate_name', 'candidate_party']).agg({
            'votes': 'sum'
        }).reset_index()
        
        # Normalize candidate names for comparison
        current_ac['candidate_normalized'] = (
            current_ac['candidate_name']
            .str.replace(r'_\d+$', '', regex=True)
            .str.lower()
            .str.replace(" ", "", regex=False)
        )
        
        # Calculate rankings
        current_ac['current_rank'] = current_ac.groupby('cr_cons_id')['votes'].rank(
            method='dense', ascending=False
        ).astype(int)
        
        # Get top N for current data
        current_top_n = current_ac[current_ac['current_rank'] <= top_n].copy()
        
        # Prepare reference top N
        retro_top_n = self._retro_rankings[self._retro_rankings['rank'] <= top_n].copy()
        retro_top_n['candidate_normalized'] = (
            retro_top_n['candidate_name']
            .str.lower()
            .str.replace(" ", "", regex=False)
        )
        retro_top_n = retro_top_n.rename(columns={
            'ac_no': 'cr_cons_id',
            'rank': 'retro_rank',
            'total_votes': 'retro_votes'
        })
        
        # Only evaluate ACs present in current data (supports single-AC and partial files)
        present_acs = current_top_n['cr_cons_id'].unique()
        retro_top_n = retro_top_n[retro_top_n['cr_cons_id'].isin(present_acs)]
        
        # Merge on AC and normalized candidate name
        comparison = pd.merge(
            current_top_n,
            retro_top_n[['cr_cons_id', 'candidate_normalized', 'retro_rank', 'retro_votes']],
            on=['cr_cons_id', 'candidate_normalized'],
            how='outer',
            indicator=True
        )
        
        # Identify mismatches
        comparison['rank_match'] = comparison['current_rank'] == comparison['retro_rank']
        comparison['in_both'] = comparison['_merge'] == 'both'
        
        # AC-level summary
        ac_summary = comparison.groupby('cr_cons_id').agg({
            'rank_match': lambda x: x.fillna(False).sum(),
            'in_both': 'sum'
        }).reset_index()
        ac_summary.columns = ['cr_cons_id', 'matching_ranks', 'candidates_in_both']
        ac_summary['rank_match_rate'] = ac_summary['matching_ranks'] / top_n
        
        # ACs with perfect top-N match
        perfect_matches = (ac_summary['matching_ranks'] == top_n).sum()
        total_acs = len(ac_summary)
        
        # Mark failing ACs (those where not all top-N match)
        failing_acs = ac_summary[ac_summary['matching_ranks'] < top_n]['cr_cons_id'].tolist()
        
        result = CheckResult(
            name=check_name,
            status=CheckStatus.PASSED if len(failing_acs) == 0 else CheckStatus.FAILED,
            passed_count=perfect_matches,
            failed_count=len(failing_acs),
            total_count=total_acs,
            details=f"Top-{top_n} ranking comparison"
        )
        self.check_results['top_n_ranking'] = result
        
        if len(failing_acs) == 0:
            self.logger.log_check_passed(
                check_name,
                f"All {total_acs} ACs have matching top-{top_n} rankings"
            )
        else:
            self.logger.log_check_failed(
                check_name,
                len(failing_acs),
                f"ACs with ranking mismatches: {failing_acs[:5]}"
            )
        
        # Mark rows with ranking issues
        df.loc[df['cr_cons_id'].isin(failing_acs), 'REMARK_RANKING'] = f'Top-{top_n} ranking mismatch;'
        
        return comparison
    
    def _calculate_uat_score(
        self,
        df: pd.DataFrame,
        vote_comparison_df: Optional[pd.DataFrame],
        ranking_comparison_df: Optional[pd.DataFrame]
    ) -> None:
        """
        Calculate comprehensive UAT score with component breakdown.
        
        Scoring methodology:
        - Vote Score (40%): Based on AC-level vote total accuracy
        - Metadata Score (20%): Year, election type, state validation
        - Candidate Score (20%): Party, name, mapping validation
        - Ranking Score (20%): Top-N ranking accuracy
        
        Within vote score, each AC contributes equally (40% / num_acs).
        Tolerance is 3% - ACs within tolerance get full score.
        """
        self.logger.log_section("UAT Score Calculation")
        
        # 1. Metadata Score (year, election_type, state, booth)
        metadata_checks = ['year', 'election_type', 'state', 'booth_number']
        metadata_passes = sum(
            1 for c in metadata_checks 
            if c in self.check_results and self.check_results[c].status == CheckStatus.PASSED
        )
        self.uat_score.metadata_score = (metadata_passes / len(metadata_checks)) * 100
        self.logger.info(f"Metadata Score: {self.uat_score.metadata_score:.1f}/100")
        
        # 2. Candidate Score (party, name, mapping)
        candidate_checks = ['party', 'candidate_name', 'candidate_party_mapping']
        candidate_total = 0
        candidate_passed = 0
        for c in candidate_checks:
            if c in self.check_results:
                result = self.check_results[c]
                candidate_total += result.total_count
                candidate_passed += result.passed_count
        
        self.uat_score.candidate_score = (
            (candidate_passed / candidate_total * 100) if candidate_total > 0 else 0
        )
        self.logger.info(f"Candidate Score: {self.uat_score.candidate_score:.1f}/100")
        
        # 3. Vote Score (40% total, distributed across ACs with 3% tolerance)
        if vote_comparison_df is not None and not vote_comparison_df.empty:
            tolerance = self.thresholds.ac_tolerance_percent  # 3%
            num_acs = len(vote_comparison_df)
            
            # Each AC gets equal share of 100 points
            per_ac_score = 100.0 / num_acs if num_acs > 0 else 0
            
            total_vote_score = 0
            failing_acs = []
            
            for _, row in vote_comparison_df.iterrows():
                ac = row['cr_cons_id']
                pct_diff = row.get('percent_diff', 0) or 0
                
                if pct_diff <= tolerance:
                    # Full score for this AC
                    ac_score = per_ac_score
                else:
                    # Partial score based on how far outside tolerance
                    # Score decreases linearly after tolerance
                    overage = pct_diff - tolerance
                    ac_score = max(0, per_ac_score * (1 - overage / 0.10))  # Lose all points at 10% over
                    failing_acs.append(ac)
                
                self.uat_score.ac_scores[ac] = ac_score
                total_vote_score += ac_score
            
            self.uat_score.vote_score = total_vote_score
            self.uat_score.failing_acs = failing_acs
            self.logger.info(f"Vote Score: {self.uat_score.vote_score:.1f}/100 ({num_acs} ACs evaluated)")
        else:
            self.uat_score.vote_score = 0
            self.logger.warning("Vote Score: N/A (no comparison data)")
        
        # 4. Ranking Score (top-N accuracy)
        if 'top_n_ranking' in self.check_results:
            result = self.check_results['top_n_ranking']
            self.uat_score.ranking_score = result.pass_rate
            self.logger.info(f"Ranking Score: {self.uat_score.ranking_score:.1f}/100")
        else:
            self.uat_score.ranking_score = 0
            self.logger.warning("Ranking Score: N/A (check not performed)")
        
        # Final weighted score
        self.logger.info("─" * 40)
        self.logger.info(f"TOTAL UAT SCORE: {self.uat_score.total_score:.2f}/100")
        self.logger.info(
            f"  Breakdown: Votes({self.thresholds.weight_votes*100:.0f}%) + "
            f"Metadata({self.thresholds.weight_metadata*100:.0f}%) + "
            f"Candidate({self.thresholds.weight_candidate*100:.0f}%) + "
            f"Ranking({self.thresholds.weight_ranking*100:.0f}%)"
        )
