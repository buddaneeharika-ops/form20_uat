"""
Election UAT Logging Module

Provides centralized logging configuration with file and console handlers,
structured log formatting, and log level management.

Author: Election Data Team
Version: 2.0.0
"""

import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional
from enum import Enum


class LogLevel(Enum):
    """Log level enumeration for type-safe log level specification."""
    DEBUG = logging.DEBUG
    INFO = logging.INFO
    WARNING = logging.WARNING
    ERROR = logging.ERROR
    CRITICAL = logging.CRITICAL


class ColoredFormatter(logging.Formatter):
    """
    Custom formatter that adds colors to console output.
    
    Colors are applied based on log level for better visibility.
    """
    
    # ANSI color codes
    COLORS = {
        logging.DEBUG: '\033[36m',     # Cyan
        logging.INFO: '\033[32m',      # Green
        logging.WARNING: '\033[33m',   # Yellow
        logging.ERROR: '\033[31m',     # Red
        logging.CRITICAL: '\033[35m',  # Magenta
    }
    RESET = '\033[0m'
    
    def format(self, record: logging.LogRecord) -> str:
        """Format log record with colors."""
        color = self.COLORS.get(record.levelno, self.RESET)
        record.levelname = f"{color}{record.levelname}{self.RESET}"
        return super().format(record)


class UATLogger:
    """
    Centralized logger for the UAT pipeline.
    
    Provides both file and console logging with appropriate formatting,
    and methods to track check results in a structured way.
    """
    
    DEFAULT_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    FILE_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(funcName)s:%(lineno)d | %(message)s"
    DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
    
    def __init__(
        self,
        name: str = "election_uat",
        log_dir: Optional[Path] = None,
        console_level: LogLevel = LogLevel.INFO,
        file_level: LogLevel = LogLevel.DEBUG,
        enable_file_logging: bool = True
    ):
        """
        Initialize the UAT logger.
        
        Args:
            name: Logger name
            log_dir: Directory for log files
            console_level: Minimum level for console output
            file_level: Minimum level for file output
            enable_file_logging: Whether to write logs to file
        """
        self.name = name
        self.log_dir = log_dir or Path("./logs")
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.DEBUG)
        
        # Clear any existing handlers
        self.logger.handlers.clear()
        
        # Setup handlers
        self._setup_console_handler(console_level)
        if enable_file_logging:
            self._setup_file_handler(file_level)
        
        # Track check statistics
        self.check_stats = {
            'passed': 0,
            'failed': 0,
            'skipped': 0,
            'warnings': 0
        }
    
    def _setup_console_handler(self, level: LogLevel) -> None:
        """Configure console handler with colored output."""
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level.value)
        console_formatter = ColoredFormatter(self.DEFAULT_FORMAT, self.DATE_FORMAT)
        console_handler.setFormatter(console_formatter)
        self.logger.addHandler(console_handler)
    
    def _setup_file_handler(self, level: LogLevel) -> None:
        """Configure file handler with detailed output."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = self.log_dir / f"uat_run_{timestamp}.log"
        
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(level.value)
        file_formatter = logging.Formatter(self.FILE_FORMAT, self.DATE_FORMAT)
        file_handler.setFormatter(file_formatter)
        self.logger.addHandler(file_handler)
        
        self.logger.info(f"Log file created: {log_file}")
    
    def get_logger(self) -> logging.Logger:
        """Get the underlying logger instance."""
        return self.logger
    
    # Convenience methods
    def debug(self, msg: str, *args, **kwargs) -> None:
        self.logger.debug(msg, *args, **kwargs)
    
    def info(self, msg: str, *args, **kwargs) -> None:
        self.logger.info(msg, *args, **kwargs)
    
    def warning(self, msg: str, *args, **kwargs) -> None:
        self.logger.warning(msg, *args, **kwargs)
    
    def error(self, msg: str, *args, **kwargs) -> None:
        self.logger.error(msg, *args, **kwargs)
    
    def critical(self, msg: str, *args, **kwargs) -> None:
        self.logger.critical(msg, *args, **kwargs)
    
    # Check result logging
    def log_check_start(self, check_name: str) -> None:
        """Log the start of a quality check."""
        self.logger.info(f"{'─' * 50}")
        self.logger.info(f"Starting Check: {check_name}")
    
    def log_check_passed(self, check_name: str, details: str = "") -> None:
        """Log a passed check."""
        self.check_stats['passed'] += 1
        msg = f"✓ PASSED: {check_name}"
        if details:
            msg += f" | {details}"
        self.logger.info(msg)
    
    def log_check_failed(self, check_name: str, count: int, details: str = "") -> None:
        """Log a failed check."""
        self.check_stats['failed'] += 1
        msg = f"✗ FAILED: {check_name} | {count} issues found"
        if details:
            msg += f" | {details}"
        self.logger.warning(msg)
    
    def log_check_skipped(self, check_name: str, reason: str) -> None:
        """Log a skipped check."""
        self.check_stats['skipped'] += 1
        self.logger.warning(f"⊘ SKIPPED: {check_name} | Reason: {reason}")
    
    def log_check_warning(self, check_name: str, details: str) -> None:
        """Log a warning for a check."""
        self.check_stats['warnings'] += 1
        self.logger.warning(f"⚠ WARNING: {check_name} | {details}")
    
    def log_section(self, title: str) -> None:
        """Log a section header."""
        border = "═" * 60
        self.logger.info(f"\n{border}")
        self.logger.info(f"  {title.upper()}")
        self.logger.info(f"{border}")
    
    def log_summary(self) -> None:
        """Log a summary of all checks."""
        self.log_section("UAT Check Summary")
        self.logger.info(f"  Passed:   {self.check_stats['passed']}")
        self.logger.info(f"  Failed:   {self.check_stats['failed']}")
        self.logger.info(f"  Skipped:  {self.check_stats['skipped']}")
        self.logger.info(f"  Warnings: {self.check_stats['warnings']}")
        self.logger.info("═" * 60)
        
        total = self.check_stats['passed'] + self.check_stats['failed']
        if total > 0:
            pass_rate = (self.check_stats['passed'] / total) * 100
            self.logger.info(f"  Pass Rate: {pass_rate:.1f}%")


def setup_logger(
    name: str = "election_uat",
    log_dir: Optional[Path] = None,
    verbose: bool = False
) -> UATLogger:
    """
    Factory function to create a configured UATLogger.
    
    Args:
        name: Logger name
        log_dir: Directory for log files
        verbose: If True, set console level to DEBUG
        
    Returns:
        Configured UATLogger instance
    """
    console_level = LogLevel.DEBUG if verbose else LogLevel.INFO
    return UATLogger(
        name=name,
        log_dir=log_dir,
        console_level=console_level
    )
