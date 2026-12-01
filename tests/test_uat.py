"""
Election UAT Unit Tests

Comprehensive test suite for the UAT pipeline components.

Run with: pytest tests/ -v
Run with coverage: pytest tests/ --cov=src --cov-report=html

Author: Election Data Team
Version: 2.0.0
"""

import pytest
import pandas as pd
import numpy as np
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime
import tempfile
import os

# Import modules to test
import sys
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from config import (
    ElectionParams, DatabaseConfig, PathConfig, 
    QCThresholds, UATConfig, ExitCode, CheckStatus
)
from logger import UATLogger, setup_logger, LogLevel
from formatter import ElectionDataFormatter, DataFormatError, ColumnMapping
from quality_checks import QualityChecker, CheckResult, UATScore


class TestElectionParams:
    """Tests for ElectionParams dataclass."""
    
    def test_from_filename_valid(self):
        """Test parsing valid filename."""
        params = ElectionParams.from_filename("data/MN_2022_AE.csv")
        assert params.state == "MN"
        assert params.year == 2022
        assert params.election_type == "AE"
    
    def test_from_filename_uppercase(self):
        """Test that state and type are uppercased."""
        params = ElectionParams.from_filename("mn_2022_ae.csv")
        assert params.state == "MN"
        assert params.election_type == "AE"
    
    def test_from_filename_invalid_format(self):
        """Test error on invalid filename format."""
        with pytest.raises(ValueError, match="not in expected format"):
            ElectionParams.from_filename("invalid_filename.csv")
    
    def test_from_filename_invalid_year(self):
        """Test error on non-numeric year."""
        with pytest.raises(ValueError, match="not a valid integer"):
            ElectionParams.from_filename("MN_XXXX_AE.csv")


class TestDatabaseConfig:
    """Tests for DatabaseConfig dataclass."""
    
    def test_validate_complete(self):
        """Test validation passes with all fields."""
        config = DatabaseConfig(
            user="test",
            password="pass",
            database="testdb",
            host="localhost",
            port=5432
        )
        assert config.validate() is True
    
    def test_validate_missing_field(self):
        """Test validation fails with missing field."""
        config = DatabaseConfig(
            user="",
            password="pass",
            database="testdb",
            host="localhost"
        )
        assert config.validate() is False
    
    def test_to_dict(self):
        """Test conversion to dictionary."""
        config = DatabaseConfig(
            user="test",
            password="pass",
            database="testdb",
            host="localhost",
            port=5432
        )
        d = config.to_dict()
        assert d['user'] == "test"
        assert d['port'] == 5432


class TestQCThresholds:
    """Tests for QCThresholds dataclass."""
    
    def test_default_weights_sum_to_one(self):
        """Test that default weights sum to 1.0."""
        thresholds = QCThresholds()
        total = (thresholds.weight_votes + thresholds.weight_metadata +
                thresholds.weight_candidate + thresholds.weight_ranking)
        assert abs(total - 1.0) < 0.001
    
    def test_invalid_weights(self):
        """Test that invalid weights raise error."""
        with pytest.raises(ValueError, match="must sum to 1.0"):
            QCThresholds(
                weight_votes=0.5,
                weight_metadata=0.5,
                weight_candidate=0.5,
                weight_ranking=0.5
            )


class TestUATLogger:
    """Tests for UATLogger class."""
    
    def test_logger_creation(self):
        """Test logger is created properly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = UATLogger(
                name="test_logger",
                log_dir=Path(tmpdir),
                enable_file_logging=True
            )
            assert logger.logger is not None
            assert logger.name == "test_logger"
    
    def test_check_stats_tracking(self):
        """Test that check stats are tracked."""
        logger = UATLogger(name="test", enable_file_logging=False)
        
        logger.log_check_passed("test1")
        logger.log_check_failed("test2", 5)
        logger.log_check_skipped("test3", "reason")
        
        assert logger.check_stats['passed'] == 1
        assert logger.check_stats['failed'] == 1
        assert logger.check_stats['skipped'] == 1


class TestCheckResult:
    """Tests for CheckResult dataclass."""
    
    def test_pass_rate_calculation(self):
        """Test pass rate is calculated correctly."""
        result = CheckResult(
            name="test",
            status=CheckStatus.PASSED,
            passed_count=90,
            failed_count=10,
            total_count=100
        )
        assert result.pass_rate == 90.0
    
    def test_pass_rate_zero_total(self):
        """Test pass rate with zero total."""
        result = CheckResult(
            name="test",
            status=CheckStatus.PASSED,
            total_count=0
        )
        assert result.pass_rate == 100.0


class TestUATScore:
    """Tests for UATScore dataclass."""
    
    def test_total_score_calculation(self):
        """Test weighted total score calculation."""
        score = UATScore(
            vote_score=80,
            metadata_score=100,
            candidate_score=90,
            ranking_score=70
        )
        # With default weights: 0.4*80 + 0.2*100 + 0.2*90 + 0.2*70 = 32 + 20 + 18 + 14 = 84
        assert abs(score.total_score - 84.0) < 0.01
    
    def test_to_dict(self):
        """Test conversion to dictionary."""
        score = UATScore(
            vote_score=80,
            metadata_score=100,
            candidate_score=90,
            ranking_score=70,
            failing_acs=[1, 2, 3]
        )
        d = score.to_dict()
        assert 'total_score' in d
        assert 'failing_acs' in d
        assert d['failing_ac_count'] == 3


class TestExitCodes:
    """Tests for exit code values."""
    
    def test_success_is_zero(self):
        """Test that SUCCESS exit code is 0."""
        assert ExitCode.SUCCESS.value == 0
    
    def test_errors_are_nonzero(self):
        """Test that error codes are non-zero."""
        assert ExitCode.CONFIG_ERROR.value != 0
        assert ExitCode.FILE_NOT_FOUND.value != 0
        assert ExitCode.DATABASE_ERROR.value != 0
        assert ExitCode.DATA_QUALITY_FAILED.value != 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
