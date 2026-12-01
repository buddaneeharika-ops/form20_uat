"""
Election UAT (User Acceptance Testing) Package

A comprehensive data quality validation framework for election booth-level data.

Modules:
    config: Configuration management and database utilities
    logger: Logging framework with colored output
    formatter: Data loading and transformation
    quality_checks: All validation checks and UAT scoring
    report_generator: Report generation in multiple formats
    cli: Command line interface
    main: Pipeline orchestration
    batch_processor: Batch processing for multiple elections

Usage:
    # Single file mode (command line)
    python run.py
    
    # Batch mode (command line)
    python run.py --batch
    
    # Programmatic
    from election_uat import UATPipeline, UATConfig
    config = UATConfig.from_env()
    pipeline = UATPipeline(config)
    exit_code = pipeline.run()

Author: Election Data Team
Version: 2.0.0
"""

__version__ = "2.0.0"
__author__ = "Election Data Team"

from .config import (
    UATConfig,
    DatabaseConfig,
    PathConfig,
    ElectionParams,
    QCThresholds,
    DatabaseManager,
    ExitCode,
    CheckStatus
)
from .logger import UATLogger, setup_logger, LogLevel
from .formatter import ElectionDataFormatter, DataFormatError
from .quality_checks import QualityChecker, CheckResult, UATScore
from .report_generator import ReportGenerator
from .main import UATPipeline, main

# Batch processing (optional - requires asyncpg)
try:
    from .batch_processor import BatchProcessor, BatchConfig, run_batch_sync
    __all_batch__ = ['BatchProcessor', 'BatchConfig', 'run_batch_sync']
except ImportError:
    __all_batch__ = []

__all__ = [
    # Config
    'UATConfig',
    'DatabaseConfig', 
    'PathConfig',
    'ElectionParams',
    'QCThresholds',
    'DatabaseManager',
    'ExitCode',
    'CheckStatus',
    
    # Logger
    'UATLogger',
    'setup_logger',
    'LogLevel',
    
    # Formatter
    'ElectionDataFormatter',
    'DataFormatError',
    
    # Quality Checks
    'QualityChecker',
    'CheckResult',
    'UATScore',
    
    # Reports
    'ReportGenerator',
    
    # Main
    'UATPipeline',
    'main',
] + __all_batch__
