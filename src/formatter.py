"""
Election Data Formatter Module

Handles reading, validating, and transforming election CSV data
into standardized formats for quality checking and database insertion.

Author: Election Data Team
Version: 2.0.0
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, List

import pandas as pd
import numpy as np

from .config import UATConfig, ElectionParams
from .logger import UATLogger


@dataclass
class ColumnMapping:
    """Defines column name mappings between input and internal formats."""
    
    # Input column names (from CSV)
    INPUT_COLUMNS = {
        'state': 'State_abb',
        'booth_name': 'Booth_Name',
        'year': 'Election Year',
        'election_type': 'Election Type',
        'ac': 'AC',
        'booth': 'Booth',
        'party': 'org_abb',
        'candidate': 'Candidate_Name',
        'votes': 'Votes',
        'rank': 'Rank_Booth_Wise'
    }
    
    # Internal/Database column names
    DB_COLUMNS = {
        'state': 'cr_state',
        'booth_name': 'booth_name',
        'year': 'year',
        'election_type': 'e_type',
        'ac': 'cr_cons_id',
        'booth': 'booth_no_voterroll',
        'party': 'candidate_party',
        'candidate': 'candidate_name',
        'votes': 'votes',
        'rank': 'booth_rank'
    }
    
    # QC-friendly column names (for raw_df)
    QC_COLUMNS = {
        'year': 'election_year',
        'election_type': 'election_type',
        'candidate': 'candidate_name',
        'party': 'org_abb',
        'booth': 'booth'
    }


@dataclass
class DataTypeSpec:
    """Specification for expected data types and validation."""
    
    EXPECTED_TYPES: Dict[str, str] = None
    
    def __post_init__(self):
        self.EXPECTED_TYPES = {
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


class DataFormatError(Exception):
    """Custom exception for data formatting errors."""
    pass


class ElectionDataFormatter:
    """
    Handles reading and formatting of election CSV data.
    
    Provides methods to:
    - Load and validate CSV structure
    - Convert data types
    - Create formatted DataFrames for QC and database insertion
    - Extract numeric booth numbers
    """
    
    def __init__(self, config: UATConfig, logger: UATLogger):
        """
        Initialize the formatter.
        
        Args:
            config: UAT configuration
            logger: Logger instance
        """
        self.config = config
        self.logger = logger
        self.column_mapping = ColumnMapping()
        self.dtype_spec = DataTypeSpec()
        
        # DataFrames
        self._raw_df: Optional[pd.DataFrame] = None
        self._formatted_df: Optional[pd.DataFrame] = None
    
    def load_and_format(self, filepath: Optional[Path] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Load CSV file and create both formatted and raw DataFrames.
        
        Args:
            filepath: Path to CSV file (uses config if not provided)
            
        Returns:
            Tuple of (formatted_df, raw_df)
            
        Raises:
            DataFormatError: If file cannot be loaded or has invalid structure
        """
        filepath = filepath or self.config.paths.input_csv
        self.logger.log_section("Data Loading and Formatting")
        
        # Step 1: Load CSV
        df = self._load_csv(filepath)
        
        # Step 2: Validate and standardize columns
        df = self._standardize_columns(df)
        
        # Step 3: Add unique row identifier
        df['unique_row_id'] = range(len(df))
        
        # Step 4: Convert data types
        df = self._convert_data_types(df)
        
        # Step 5: Create raw_df for QC
        self._raw_df = self._create_raw_df(df)
        
        # Step 6: Create formatted_df for database
        self._formatted_df = self._create_formatted_df(df)
        
        self.logger.info(f"Formatting complete: {len(df)} rows processed")
        
        return self._formatted_df, self._raw_df
    
    def _load_csv(self, filepath: Path) -> pd.DataFrame:
        """
        Load CSV file with error handling.
        
        Args:
            filepath: Path to the CSV file
            
        Returns:
            Raw DataFrame from CSV
            
        Raises:
            DataFormatError: If file not found or unreadable
        """
        self.logger.info(f"Loading CSV file: {filepath}")
        
        if not filepath.exists():
            raise DataFormatError(f"Input file not found: {filepath}")
        
        try:
            df = pd.read_csv(filepath)
            self.logger.info(f"Successfully loaded {len(df)} rows, {len(df.columns)} columns")
            return df
        except pd.errors.EmptyDataError:
            raise DataFormatError(f"CSV file is empty: {filepath}")
        except pd.errors.ParserError as e:
            raise DataFormatError(f"CSV parsing error: {e}")
        except Exception as e:
            raise DataFormatError(f"Failed to read CSV: {e}")
    
    def _standardize_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Standardize column names (strip whitespace) and validate presence.
        
        Args:
            df: Input DataFrame
            
        Returns:
            DataFrame with standardized column names
            
        Raises:
            DataFormatError: If required columns are missing
        """
        self.logger.info("Standardizing column names...")
        
        # Strip whitespace from column names
        df.columns = df.columns.str.strip()
        
        # Check for required columns
        required_columns = list(self.column_mapping.INPUT_COLUMNS.values())
        missing = set(required_columns) - set(df.columns)
        
        if missing:
            self.logger.warning(f"Missing columns: {missing}")
            # Don't raise error for optional columns like Booth_Name
            critical_missing = missing - {'Booth_Name'}
            if critical_missing:
                raise DataFormatError(f"Critical columns missing: {critical_missing}")
        
        return df
    
    def _convert_data_types(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Convert columns to expected data types with error handling.
        
        Args:
            df: Input DataFrame
            
        Returns:
            DataFrame with corrected data types
        """
        self.logger.info("Converting data types...")
        
        for col, dtype in self.dtype_spec.EXPECTED_TYPES.items():
            if col not in df.columns:
                continue
            
            try:
                if 'int' in dtype:
                    # Handle numeric conversion with coercion
                    df[col] = pd.to_numeric(df[col], errors='coerce')
                    
                    # Log any rows that couldn't be converted
                    null_count = df[col].isna().sum()
                    if null_count > 0:
                        self.logger.warning(
                            f"Column '{col}': {null_count} values could not be converted to integer"
                        )
                    
                    # Fill NaN with 0 for critical columns, then convert
                    if col in ['Votes', 'Rank_Booth_Wise']:
                        df[col] = df[col].fillna(0).astype(dtype)
                    else:
                        df.dropna(subset=[col], inplace=True)
                        df[col] = df[col].astype(dtype)
                else:
                    # String conversion
                    df[col] = df[col].astype(str).str.strip()
                    
            except Exception as e:
                self.logger.error(f"Failed to convert column '{col}' to {dtype}: {e}")
        
        return df
    
    def _extract_booth_numeric(self, booth_series: pd.Series) -> pd.Series:
        """
        Extract numeric value from booth column.
        
        Handles formats like: '1', '001', 'B-1', 'Booth 1', etc.
        
        Args:
            booth_series: Series containing booth values
            
        Returns:
            Series with numeric booth values
        """
        # Extract first numeric sequence from the string
        numeric_values = booth_series.astype(str).str.extract(r'(\d+)', expand=False)
        return pd.to_numeric(numeric_values, errors='coerce')
    
    def _create_raw_df(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Create raw DataFrame for QC checks.
        
        Preserves original column names where needed for QC logic.
        
        Args:
            df: Standardized input DataFrame
            
        Returns:
            DataFrame configured for QC checks
        """
        self.logger.debug("Creating raw DataFrame for QC...")
        
        raw_df = df.copy()
        
        # Rename columns for QC compatibility
        rename_map = {
            'Election Year': 'election_year',
            'Election Type': 'election_type',
            'Candidate_Name': 'candidate_name',
            'org_abb': 'org_abb',
            'Booth': 'booth'
        }
        
        raw_df.rename(columns=rename_map, inplace=True)
        
        # Keep original candidate name for comparison
        raw_df['candidate_name_original'] = raw_df['candidate_name']
        
        # Add numeric booth extraction
        raw_df['booth_numeric'] = self._extract_booth_numeric(raw_df['booth'])
        
        return raw_df
    
    def _create_formatted_df(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Create formatted DataFrame for database insertion.
        
        Uses database-compatible column names.
        
        Args:
            df: Standardized input DataFrame
            
        Returns:
            DataFrame configured for database insertion
        """
        self.logger.debug("Creating formatted DataFrame for database...")
        
        formatted_df = df.copy()
        
        # Add numeric booth column
        formatted_df['booth_no_numeric'] = self._extract_booth_numeric(
            formatted_df['Booth']
        )
        
        # Rename to database schema
        rename_map = {
            'Booth': 'booth_no_voterroll',
            'Election Year': 'year',
            'Election Type': 'e_type',
            'Candidate_Name': 'candidate_name',
            'org_abb': 'candidate_party',
            'Votes': 'votes',
            'AC': 'cr_cons_id',
            'Rank_Booth_Wise': 'booth_rank',
            'Booth_Name': 'booth_name',
            'State_abb': 'cr_state'
        }
        
        formatted_df.rename(columns=rename_map, inplace=True)
        
        return formatted_df
    
    @property
    def raw_df(self) -> Optional[pd.DataFrame]:
        """Get the raw DataFrame for QC checks."""
        return self._raw_df
    
    @property
    def formatted_df(self) -> Optional[pd.DataFrame]:
        """Get the formatted DataFrame for database insertion."""
        return self._formatted_df
    
    def get_ac_summary(self) -> pd.DataFrame:
        """
        Get summary statistics by AC (constituency).
        
        Returns:
            DataFrame with AC-level summary statistics
        """
        if self._formatted_df is None:
            raise DataFormatError("Data not loaded. Call load_and_format() first.")
        
        summary = self._formatted_df.groupby('cr_cons_id').agg({
            'votes': ['sum', 'count'],
            'booth_no_numeric': 'nunique',
            'candidate_name': 'nunique'
        }).reset_index()
        
        summary.columns = ['ac', 'total_votes', 'record_count', 
                          'booth_count', 'candidate_count']
        
        return summary
    
    def get_candidate_ac_totals(self) -> pd.DataFrame:
        """
        Aggregate booth-level data to AC-level candidate totals.
        
        Used for top-N ranking validation.
        
        Returns:
            DataFrame with AC-level candidate vote totals
        """
        if self._formatted_df is None:
            raise DataFormatError("Data not loaded. Call load_and_format() first.")
        
        # Aggregate votes by AC and candidate
        ac_totals = self._formatted_df.groupby(
            ['cr_cons_id', 'candidate_name', 'candidate_party']
        ).agg({
            'votes': 'sum'
        }).reset_index()
        
        # Calculate rank within each AC
        ac_totals['rank'] = ac_totals.groupby('cr_cons_id')['votes'].rank(
            method='dense', ascending=False
        ).astype(int)
        
        # Sort by AC and rank
        ac_totals = ac_totals.sort_values(['cr_cons_id', 'rank'])
        
        return ac_totals
