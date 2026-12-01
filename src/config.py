"""
Election UAT Configuration Module

This module provides centralized configuration management for the Election UAT pipeline.
It uses dataclasses for type safety, loads configuration from environment variables,
and provides database connection utilities.

Author: Election Data Team
Version: 2.0.0
"""

import os
import sys
from dataclasses import dataclass, field
from typing import Optional, Set, Tuple, Dict, Any
from pathlib import Path
from enum import Enum, auto
import logging

import psycopg2
from psycopg2.extensions import connection as PgConnection
import pandas as pd
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


class ExitCode(Enum):
    """Exit codes for the UAT pipeline."""
    SUCCESS = 0
    CONFIG_ERROR = 1
    FILE_NOT_FOUND = 2
    DATABASE_ERROR = 3
    VALIDATION_ERROR = 4
    DATA_QUALITY_FAILED = 5
    UNEXPECTED_ERROR = 99


class CheckStatus(Enum):
    """Status indicators for quality checks."""
    PASSED = auto()
    FAILED = auto()
    SKIPPED = auto()
    WARNING = auto()


@dataclass
class DatabaseConfig:
    """Database connection configuration."""
    user: str
    password: str
    database: str
    host: str
    port: int = 5432
    
    @classmethod
    def from_env(cls) -> 'DatabaseConfig':
        """Create DatabaseConfig from environment variables."""
        return cls(
            user=os.getenv("DB_USER", ""),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", ""),
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "5432"))
        )
    
    def validate(self) -> bool:
        """Validate that all required fields are present."""
        return all([self.user, self.password, self.database, self.host])
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for psycopg2 connection."""
        return {
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "host": self.host,
            "port": self.port
        }


@dataclass
class ElectionParams:
    """Election parameters parsed from filename or CLI."""
    state: str = ""
    year: int = 0
    election_type: str = ""
    
    @classmethod
    def from_filename(cls, filepath: str) -> 'ElectionParams':
        """
        Parse election parameters from filename.
        
        Expected format: Stateabb_year_Electiontype.csv
        Example: MN_2022_AE.csv
        
        Args:
            filepath: Path to the input file
            
        Returns:
            ElectionParams instance
            
        Raises:
            ValueError: If filename is not in expected format
        """
        filename = Path(filepath).stem
        parts = filename.split('_')
        
        if len(parts) != 3:
            raise ValueError(
                f"Filename '{filename}' is not in expected format 'Stateabb_year_Electiontype'. "
                f"Got {len(parts)} parts instead of 3."
            )
        
        state_abb, year_str, e_type = parts
        
        try:
            year = int(year_str)
        except ValueError:
            raise ValueError(f"Year '{year_str}' in filename is not a valid integer.")
        
        return cls(
            state=state_abb.upper(),
            year=year,
            election_type=e_type.upper()
        )


@dataclass
class PathConfig:
    """File path configuration."""
    input_csv: Path
    output_report_dir: Path
    clean_output_dir: Path
    log_dir: Path
    
    @classmethod
    def from_env(cls) -> 'PathConfig':
        """Create PathConfig from environment variables."""
        return cls(
            input_csv=Path(os.getenv("INPUT_CSV_FILE", "")),
            output_report_dir=Path(os.getenv("OUTPUT_REPORT_PATH", "./reports")),
            clean_output_dir=Path(os.getenv("CLEAN_OUTPUT_PATH", "./clean")),
            log_dir=Path(os.getenv("LOG_DIR", "./logs"))
        )
    
    def ensure_directories(self) -> None:
        """Create output directories if they don't exist."""
        self.output_report_dir.mkdir(parents=True, exist_ok=True)
        self.clean_output_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


@dataclass
class QCThresholds:
    """Quality check thresholds and weights for UAT scoring."""
    # Vote validation
    max_booth_votes: int = 2000
    vote_tolerance_percent: float = 0.02  # 2% tolerance for AC-level totals
    
    # UAT Score weights (must sum to 1.0)
    weight_votes: float = 0.40  # 40% weight for vote validation
    weight_metadata: float = 0.20  # 20% for year, election type, state
    weight_candidate: float = 0.20  # 20% for candidate/party validation
    weight_ranking: float = 0.20  # 20% for top-5 ranking validation
    
    # AC-level tolerance for UAT score
    ac_tolerance_percent: float = 0.03  # 3% tolerance per AC
    
    # Top N candidates to validate ranking
    top_n_candidates: int = 1
    
    def __post_init__(self):
        """Validate that weights sum to 1.0."""
        total = (self.weight_votes + self.weight_metadata + 
                 self.weight_candidate + self.weight_ranking)
        if abs(total - 1.0) > 0.001:
            raise ValueError(f"QC weights must sum to 1.0, got {total}")


@dataclass
class UATConfig:
    """Master configuration container."""
    db: DatabaseConfig
    paths: PathConfig
    election: ElectionParams
    thresholds: QCThresholds = field(default_factory=QCThresholds)
    
    @classmethod
    def from_env(cls) -> 'UATConfig':
        """Create complete configuration from environment."""
        paths = PathConfig.from_env()
        election = ElectionParams()  # Will be populated from filename later
        
        return cls(
            db=DatabaseConfig.from_env(),
            paths=paths,
            election=election,
            thresholds=QCThresholds()
        )


class DatabaseManager:
    """
    Database connection manager with context management support.
    
    Handles connection pooling, error handling, and provides
    methods to fetch reference data for UAT validation.
    """
    
    def __init__(self, config: DatabaseConfig, logger: logging.Logger):
        self.config = config
        self.logger = logger
        self._connection: Optional[PgConnection] = None
    
    def __enter__(self) -> 'DatabaseManager':
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.disconnect()
    
    def connect(self) -> None:
        """Establish database connection."""
        try:
            self._connection = psycopg2.connect(**self.config.to_dict())
            self.logger.info("Database connection established successfully")
        except psycopg2.Error as e:
            self.logger.error(f"Failed to connect to database: {e}")
            raise
    
    def disconnect(self) -> None:
        """Close database connection."""
        if self._connection:
            self._connection.close()
            self._connection = None
            self.logger.info("Database connection closed")
    
    @property
    def connection(self) -> PgConnection:
        """Get active connection, reconnecting if necessary."""
        if not self._connection or self._connection.closed:
            self.connect()
        return self._connection
    
    def execute_query(self, query: str, params: Tuple = ()) -> pd.DataFrame:
        """
        Execute a query and return results as DataFrame.
        
        Args:
            query: SQL query string
            params: Query parameters
            
        Returns:
            Query results as pandas DataFrame
        """
        try:
            cursor = self.connection.cursor()
            cursor.execute(query, params)
            columns = [desc[0] for desc in cursor.description]
            data = cursor.fetchall()
            cursor.close()
            return pd.DataFrame(data, columns=columns)
        except psycopg2.Error as e:
            self.logger.error(f"Query execution failed: {e}")
            raise
    
    def check_data_exists(self, election: ElectionParams) -> bool:
        """
        Verify that reference data exists for the given election parameters.
        
        Args:
            election: Election parameters to check
            
        Returns:
            True if data exists, False otherwise
        """
        query = """
            SELECT COUNT(*) as cnt
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            count = df['cnt'].iloc[0]
            
            if count > 0:
                self.logger.info(
                    f"Found {count} records for {election.state} "
                    f"{election.year} {election.election_type}"
                )
                return True
            else:
                self.logger.warning(
                    f"No reference data found for {election.state} "
                    f"{election.year} {election.election_type}"
                )
                return False
        except Exception as e:
            self.logger.error(f"Data existence check failed: {e}")
            return False
    
    def get_candidate_party_mappings(self, election: ElectionParams) -> Set[Tuple[str, str]]:
        """Fetch valid (candidate_name, party_abb) tuples from election_result."""
        query = """
            SELECT er.ca_full_name, er.party_abb
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            mappings = set(zip(df['ca_full_name'], df['party_abb']))
            self.logger.info(f"Fetched {len(mappings)} candidate/party mappings")
            return mappings
        except Exception as e:
            self.logger.error(f"Failed to fetch candidate/party mappings: {e}")
            return set()
    
    def get_party_abbreviations(self, election: ElectionParams) -> Set[str]:
        """Fetch valid party abbreviations from election_result."""
        query = """
            SELECT DISTINCT er.party_abb
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            parties = set(df['party_abb'].dropna())
            self.logger.info(f"Fetched {len(parties)} party abbreviations")
            return parties
        except Exception as e:
            self.logger.error(f"Failed to fetch party abbreviations: {e}")
            return set()
    
    def get_candidate_names(self, election: ElectionParams) -> Set[str]:
        """Fetch valid candidate names from election_result."""
        query = """
            SELECT DISTINCT er.ca_full_name
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            names = set(df['ca_full_name'].dropna())
            self.logger.info(f"Fetched {len(names)} candidate names")
            return names
        except Exception as e:
            self.logger.error(f"Failed to fetch candidate names: {e}")
            return set()
    
    def get_ac_vote_totals(self, election: ElectionParams) -> pd.DataFrame:
        """Fetch AC-level vote totals from election_result."""
        query = """
            SELECT 
                er.ac_no as cr_cons_id,
                SUM(er.el_vote_count) AS retro_total_votes
            FROM public.election_result er
            JOIN election e ON e.el_id = er.el_id
            WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
            GROUP BY er.ac_no
            ORDER BY er.ac_no
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            self.logger.info(f"Fetched vote totals for {len(df)} ACs")
            return df
        except Exception as e:
            self.logger.error(f"Failed to fetch AC vote totals: {e}")
            return pd.DataFrame()
    
    def get_ac_candidate_rankings(self, election: ElectionParams) -> pd.DataFrame:
        """
        Fetch AC-level candidate rankings (top N by votes) from election_result.
        
        Returns DataFrame with columns: ac_no, candidate_name, party_abb, 
                                        total_votes, rank
        """
        query = """
            WITH ranked AS (
                SELECT 
                    er.ac_no,
                    er.ca_full_name as candidate_name,
                    er.party_abb,
                    er.el_vote_count as total_votes,
                    ROW_NUMBER() OVER (
                        PARTITION BY er.ac_no 
                        ORDER BY er.el_vote_count DESC
                    ) as rank
                FROM public.election_result er
                JOIN election e ON e.el_id = er.el_id
                WHERE e.el_type = %s AND e.el_year = %s AND er.state_abb = %s
            )
            SELECT * FROM ranked
            ORDER BY ac_no, rank
        """
        params = (election.election_type, election.year, election.state)
        
        try:
            df = self.execute_query(query, params)
            self.logger.info(f"Fetched rankings for {df['ac_no'].nunique()} ACs")
            return df
        except Exception as e:
            self.logger.error(f"Failed to fetch candidate rankings: {e}")
            return pd.DataFrame()
