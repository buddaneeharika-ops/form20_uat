# Election Data UAT Pipeline v2.0

A comprehensive, industry-standard User Acceptance Testing (UAT) framework for validating election booth-level data against reference election results.

## 🎯 Overview

This pipeline validates election data quality by:
- Checking metadata consistency (year, state, election type)
- Validating candidate names and party abbreviations against reference data
- Reconciling AC-level vote totals with reference data
- **NEW:** Validating top-N candidate rankings at AC level
- Calculating a weighted UAT score with configurable tolerances

## 📁 Project Structure

```
election_uat/
├── src/
│   ├── __init__.py          # Package initialization
│   ├── config.py            # Configuration management & DB utilities
│   ├── logger.py            # Logging framework with colored output
│   ├── formatter.py         # Data loading and transformation
│   ├── quality_checks.py    # All validation checks & UAT scoring
│   ├── report_generator.py  # Multi-format report generation
│   ├── cli.py               # Command line interface
│   └── main.py              # Pipeline orchestration
├── tests/
│   ├── __init__.py
│   └── test_uat.py          # Unit tests
├── reports/                 # Generated reports
├── logs/                    # Log files
├── clean/                   # Clean data output
├── requirements.txt
├── .env.example
└── README.md
```

## 🚀 Quick Start

### 1. Installation

```bash
# Clone or copy the project
cd election_uat

# Create virtual environment (recommended)
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt
```

### 2. Configuration

```bash
# Copy example environment file
cp .env.example .env

# Edit with your settings
notepad .env  # Windows
# or: nano .env  # Linux/Mac
```

**Required .env settings:**
```ini
# Input CSV file path (REQUIRED)
INPUT_CSV_FILE=./data/MN_2022_AE.csv

# Database credentials (for reference data validation)
DB_USER=your_username
DB_PASSWORD=your_password
DB_NAME=election_db
DB_HOST=localhost
DB_PORT=5432
```

### 3. Run the Pipeline

```bash
# Simply run (reads config from .env)
python run.py

# With verbose logging
python run.py -v

# Skip database checks (offline mode)
python run.py --skip-db-checks

# Override tolerance via CLI
python run.py --tolerance 0.05

# List all available checks
python run.py --list-checks
```

## 📊 UAT Score Calculation

The UAT Score is a weighted composite of four components:

| Component | Weight | Description |
|-----------|--------|-------------|
| Vote Validation | 40% | AC-level vote totals within tolerance |
| Metadata Validation | 20% | Year, election type, state, booth numbers |
| Candidate Validation | 20% | Party abbreviations, candidate names, mappings |
| Ranking Validation | 20% | Top-N candidate rankings match reference |

### AC-Level Scoring

The Vote Score (40%) is distributed across all ACs:
- Each AC contributes equally: `40% / num_acs`
- ACs within 3% tolerance get full score
- Score decreases linearly beyond tolerance
- ACs outside 10% get zero score for that AC

### Example Score Calculation

```
Total ACs: 60
ACs within tolerance: 58
ACs outside tolerance: 2

Vote Score = (58/60) * 100 = 96.7
Metadata Score = 100 (all checks passed)
Candidate Score = 95 (5% invalid names)
Ranking Score = 90 (90% of ACs have correct top-5)

Final UAT Score = 0.4*96.7 + 0.2*100 + 0.2*95 + 0.2*90
                = 38.68 + 20 + 19 + 18
                = 95.68
```

## 📋 Quality Checks

### Metadata Checks
- **Year Validation**: All rows match expected election year
- **Election Type Validation**: All rows match expected type (AE/GE/etc)
- **State Validation**: All rows match expected state abbreviation
- **Booth Number Validation**: No blank or zero booth numbers

### Data Validation Checks
- **Party Abbreviation**: Valid against reference data
- **Candidate Name Formatting**: No digits, no extra spaces
- **Candidate Name Validation**: Names exist in reference data
- **Candidate-Party Mapping**: Valid combinations only
- **Vote Count**: Booth-level votes within plausible range

### Integrity Checks
- **Duplicate Detection**: Identify duplicate records
- **Deviation Check**: AC vs booth candidate count consistency
- **Vote Total Reconciliation**: AC totals match reference within tolerance
- **Top-N Ranking**: Candidate rankings match reference data

## 📈 Generated Reports

The pipeline generates multiple report formats:

### 1. Error Report (CSV)
Contains only rows with validation issues, including all remark columns.

### 2. Summary Report (TXT)
Human-readable summary with:
- Data statistics
- UAT score breakdown
- Check results with pass/fail counts

### 3. Vote Comparison Report (CSV)
AC-level comparison showing:
- Current vs reference vote totals
- Difference and percentage difference
- Pass/fail status

### 4. UAT Score Card (JSON)
Machine-readable format for integration:
```json
{
  "metadata": {...},
  "uat_score": {
    "total_score": 95.68,
    "vote_score": 96.7,
    "metadata_score": 100,
    "candidate_score": 95,
    "ranking_score": 90
  },
  "checks": {...}
}
```

### 5. HTML Dashboard
Visual dashboard with:
- Score card with color coding
- Data summary statistics
- Check results table
- Progress indicators

## 🔧 CLI Reference

```
usage: python run.py [-h] [-o OUTPUT_DIR] [--tolerance TOLERANCE]
                     [--top-n TOP_N] [--skip-db-checks] [-v] [-q]
                     [--list-checks] [--dry-run] [input_file]

Options:
  input_file              Path to input CSV (optional - reads from .env)
  
Output Options:
  -o, --output-dir        Directory for reports (default: from .env or ./reports)
  --clean-dir             Directory for clean output (default: from .env or ./clean)
  --log-dir               Directory for logs (default: from .env or ./logs)

Validation Options:
  --tolerance             AC vote tolerance % (default: 0.03)
  --top-n                 Top N candidates to validate (default: 5)
  --max-booth-votes       Max plausible booth votes (default: 2000)
  --skip-db-checks        Skip database validation

Parameter Overrides:
  --state                 Override state abbreviation
  --year                  Override election year
  --election-type         Override election type

Verbosity:
  -v, --verbose           Enable DEBUG level logging
  -q, --quiet             Suppress all output except errors

Utility:
  --list-checks           List available checks and exit
  --dry-run               Validate config without running
  --version               Show version and exit
```

## 🔢 Exit Codes

| Code | Name | Description |
|------|------|-------------|
| 0 | SUCCESS | All checks passed |
| 1 | CONFIG_ERROR | Configuration/parameter error |
| 2 | FILE_NOT_FOUND | Input file not found |
| 3 | DATABASE_ERROR | Database connection failed |
| 4 | VALIDATION_ERROR | Data format/validation error |
| 5 | DATA_QUALITY_FAILED | Quality checks found issues |
| 99 | UNEXPECTED_ERROR | Unexpected runtime error |

## 🧪 Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=src --cov-report=html

# Run specific test class
pytest tests/test_uat.py::TestElectionParams -v
```

## 📝 Input File Format

The input CSV must have the following columns:

| Column | Type | Description |
|--------|------|-------------|
| State_abb | string | State abbreviation (e.g., MN) |
| Booth_Name | string | Booth name (optional) |
| Election Year | int | Election year (e.g., 2022) |
| Election Type | string | Election type (AE/GE) |
| AC | int | Assembly Constituency number |
| Booth | string | Booth number |
| org_abb | string | Party abbreviation |
| Candidate_Name | string | Candidate full name |
| Votes | int | Vote count |
| Rank_Booth_Wise | int | Rank within booth |

### Filename Convention

The filename must follow the pattern: `{State}_{Year}_{Type}.csv`

Examples:
- `MN_2022_AE.csv` → Manipur 2022 Assembly Election
- `TN_2024_GE.csv` → Tamil Nadu 2024 General Election

## 🔄 Programmatic Usage

```python
from src import UATPipeline, UATConfig, setup_logger
from pathlib import Path

# Setup
logger = setup_logger("my_uat", verbose=True)
config = UATConfig.from_env()
config.paths.input_csv = Path("data/MN_2022_AE.csv")
config.election = ElectionParams.from_filename("MN_2022_AE.csv")

# Run pipeline
pipeline = UATPipeline(config, logger)
exit_code = pipeline.run(skip_db_checks=False)

print(f"Pipeline completed with exit code: {exit_code}")
```

## 📄 License

Internal use only - Varahe Analytics

## 👥 Authors

Election Data Team - Varahe Analytics
