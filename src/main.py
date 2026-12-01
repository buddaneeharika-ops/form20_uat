"""
Election UAT Main Entry Point

Orchestrates the complete UAT pipeline:
1. Parse command line arguments
2. Load and validate configuration
3. Format input data
4. Run quality checks
5. Generate reports
6. Return appropriate exit code

Author: Election Data Team
Version: 2.0.0
"""

import sys
from pathlib import Path
from typing import Optional

from .config import (
    UATConfig, DatabaseConfig, PathConfig, ElectionParams,
    QCThresholds, DatabaseManager, ExitCode
)
from .logger import setup_logger, UATLogger, LogLevel
from .formatter import ElectionDataFormatter, DataFormatError
from .quality_checks import QualityChecker
from .report_generator import ReportGenerator
from .cli import parse_args, validate_args, list_available_checks, print_banner


class UATPipeline:
    """
    Main UAT pipeline orchestrator.
    
    Coordinates all components to run the complete quality
    assurance workflow.
    """
    
    def __init__(self, config: UATConfig, logger: UATLogger):
        """
        Initialize the pipeline.
        
        Args:
            config: Complete UAT configuration
            logger: Logger instance
        """
        self.config = config
        self.logger = logger
        self.db_manager: Optional[DatabaseManager] = None
        self.checker: Optional[QualityChecker] = None
    
    def run(self, skip_db_checks: bool = False) -> ExitCode:
        """
        Execute the complete UAT pipeline.
        
        Args:
            skip_db_checks: If True, skip database validation checks
            
        Returns:
            ExitCode indicating success or failure type
        """
        try:
            print_banner()
            
            self.logger.log_section("Pipeline Initialization")
            self.logger.info(f"Input file: {self.config.paths.input_csv}")
            self.logger.info(f"State: {self.config.election.state}")
            self.logger.info(f"Year: {self.config.election.year}")
            self.logger.info(f"Election Type: {self.config.election.election_type}")
            
            # Ensure output directories exist
            self.config.paths.ensure_directories()
            
            # Initialize database connection (if not skipping)
            if not skip_db_checks:
                if not self._initialize_database():
                    return ExitCode.DATABASE_ERROR
            
            # Format input data
            formatted_df, raw_df = self._format_data()
            if formatted_df is None:
                return ExitCode.VALIDATION_ERROR
            
            # Run quality checks
            if skip_db_checks:
                self.logger.warning("Database checks skipped - running offline validation only")
            
            df_with_remarks, vote_comparison_df, deviation_df, uat_score = self._run_quality_checks(
                formatted_df, raw_df, skip_db_checks
            )
            
            # Generate reports
            report_paths = self._generate_reports(
                df_with_remarks, vote_comparison_df, deviation_df, uat_score
            )
            
            # Determine exit code based on results
            has_errors = (df_with_remarks[self._get_remark_columns(df_with_remarks)]
                         .astype(str).replace('', None).notna().any(axis=1).any())
            
            if has_errors:
                self.logger.warning("Quality checks completed with errors")
                return ExitCode.DATA_QUALITY_FAILED
            else:
                self.logger.info("All quality checks passed successfully!")
                return ExitCode.SUCCESS
                
        except DataFormatError as e:
            self.logger.error(f"Data format error: {e}")
            return ExitCode.VALIDATION_ERROR
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=True)
            return ExitCode.UNEXPECTED_ERROR
        finally:
            self._cleanup()
    
    def _initialize_database(self) -> bool:
        """
        Initialize database connection and verify reference data exists.
        
        Returns:
            True if successful, False otherwise
        """
        self.logger.log_section("Database Initialization")
        
        if not self.config.db.validate():
            self.logger.error("Database configuration is incomplete")
            return False
        
        try:
            self.db_manager = DatabaseManager(self.config.db, self.logger.get_logger())
            self.db_manager.connect()
            
            # Verify reference data exists
            if not self.db_manager.check_data_exists(self.config.election):
                self.logger.error("Required reference data not found in database")
                return False
            
            return True
            
        except Exception as e:
            self.logger.error(f"Database initialization failed: {e}")
            return False
    
    def _format_data(self):
        """
        Load and format input data.
        
        Returns:
            Tuple of (formatted_df, raw_df) or (None, None) on failure
        """
        formatter = ElectionDataFormatter(self.config, self.logger)
        return formatter.load_and_format()
    
    def _run_quality_checks(self, formatted_df, raw_df, skip_db_checks: bool):
        """
        Run all quality checks.
        
        Returns:
            Tuple of (df_with_remarks, vote_comparison_df, deviation_df, uat_score)
        """
        # Create a mock database manager if skipping DB checks
        if skip_db_checks:
            db_manager = None
        else:
            db_manager = self.db_manager
        
        self.checker = QualityChecker(self.config, db_manager, self.logger)
        return self.checker.perform_all_checks(formatted_df, raw_df)
    
    def _generate_reports(self, df_with_remarks, vote_comparison_df, deviation_df, uat_score):
        """
        Generate all output reports.
        
        Returns:
            Dictionary mapping report type to file path
        """
        generator = ReportGenerator(self.config, self.logger)
        
        # Get check results from the quality checker
        check_results = self.checker.check_results if self.checker else {}
        
        return generator.generate_all_reports(
            df_with_remarks,
            vote_comparison_df,
            deviation_df,
            uat_score,
            check_results
        )
    
    def _get_remark_columns(self, df):
        """Get list of remark columns in DataFrame."""
        return [col for col in df.columns if col.startswith('REMARK')]
    
    def _cleanup(self):
        """Cleanup resources."""
        if self.db_manager:
            self.db_manager.disconnect()


def build_config_from_args(args) -> UATConfig:
    """
    Build UATConfig from parsed command line arguments and .env file.
    
    Priority: CLI arguments > .env file
    
    Args:
        args: Parsed argparse namespace
        
    Returns:
        Configured UATConfig instance
    """
    import os
    from dotenv import load_dotenv
    
    # Load .env file
    load_dotenv()
    
    # Determine input file: CLI arg takes priority, then .env
    if args.input_file:
        input_csv = args.input_file
    else:
        env_path = os.getenv("INPUT_CSV_FILE")
        if not env_path:
            raise ValueError(
                "No input file specified. Either:\n"
                "  1. Provide via command line: python run.py data/file.csv\n"
                "  2. Set INPUT_CSV_FILE in .env file"
            )
        input_csv = Path(env_path)
    
    # Parse election parameters from filename (or use overrides)
    if args.state and args.year and args.election_type:
        election = ElectionParams(
            state=args.state.upper(),
            year=args.year,
            election_type=args.election_type.upper()
        )
    else:
        election = ElectionParams.from_filename(str(input_csv))
    
    # Override individual params if provided via CLI
    if args.state:
        election.state = args.state.upper()
    if args.year:
        election.year = args.year
    if args.election_type:
        election.election_type = args.election_type.upper()
    
    # Build path config - CLI args take priority, then .env, then defaults
    paths = PathConfig(
        input_csv=input_csv,
        output_report_dir=args.output_dir or Path(os.getenv("OUTPUT_REPORT_PATH", "./reports")),
        clean_output_dir=args.clean_dir or Path(os.getenv("CLEAN_OUTPUT_PATH", "./clean")),
        log_dir=args.log_dir or Path(os.getenv("LOG_DIR", "./logs"))
    )
    
    # Build thresholds
    thresholds = QCThresholds(
        max_booth_votes=args.max_booth_votes,
        ac_tolerance_percent=args.tolerance,
        top_n_candidates=args.top_n
    )
    
    # Build database config from environment
    db_config = DatabaseConfig.from_env()
    
    return UATConfig(
        db=db_config,
        paths=paths,
        election=election,
        thresholds=thresholds
    )


def main(argv=None) -> int:
    """
    Main entry point for the UAT pipeline.
    
    Args:
        argv: Command line arguments (uses sys.argv if None)
        
    Returns:
        Exit code as integer
    """
    # Parse arguments
    args = parse_args(argv)
    
    # Handle utility commands
    if args.list_checks:
        list_available_checks()
        return ExitCode.SUCCESS.value
    
    # Validate arguments
    validation_error = validate_args(args)
    if validation_error:
        return validation_error.value
    
    # Setup logging
    log_dir = args.log_dir or Path('./logs')
    logger = setup_logger(
        name="election_uat",
        log_dir=log_dir,
        verbose=args.verbose
    )
    
    try:
        # Build configuration
        config = build_config_from_args(args)
        
        # Dry run - just validate config
        if args.dry_run:
            logger.info("Dry run - configuration validated successfully")
            logger.info(f"  State: {config.election.state}")
            logger.info(f"  Year: {config.election.year}")
            logger.info(f"  Type: {config.election.election_type}")
            logger.info(f"  Tolerance: {config.thresholds.ac_tolerance_percent*100}%")
            return ExitCode.SUCCESS.value
        
        # Run the pipeline
        pipeline = UATPipeline(config, logger)
        exit_code = pipeline.run(skip_db_checks=args.skip_db_checks)
        
        return exit_code.value
        
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        return ExitCode.CONFIG_ERROR.value
    except Exception as e:
        logger.critical(f"Fatal error: {e}", exc_info=True)
        return ExitCode.UNEXPECTED_ERROR.value


if __name__ == "__main__":
    sys.exit(main())
