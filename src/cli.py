"""
Election UAT Command Line Interface Module

Provides a professional CLI for running the UAT pipeline with:
- Argument parsing
- Verbose/quiet modes
- Exit codes
- Help documentation

Author: Election Data Team
Version: 2.0.0
"""

import argparse
import sys
from pathlib import Path
from typing import Optional, List

from .config import ExitCode


def create_parser() -> argparse.ArgumentParser:
    """
    Create and configure the argument parser.
    
    Returns:
        Configured ArgumentParser instance
    """
    parser = argparse.ArgumentParser(
        prog='election-uat',
        description="""
╔═══════════════════════════════════════════════════════════════╗
║           Election Data UAT (User Acceptance Testing)          ║
║                        Pipeline v2.0                           ║
╚═══════════════════════════════════════════════════════════════╝

Comprehensive data quality validation for election booth-level data.
Validates against reference election results and calculates UAT scores.
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s data/MN_2022_AE.csv
  %(prog)s data/MN_2022_AE.csv -v --output-dir ./reports
  %(prog)s data/MN_2022_AE.csv --skip-db-checks --tolerance 0.05
  %(prog)s --list-checks

Exit Codes:
  0 - Success (all checks passed)
  1 - Configuration error
  2 - Input file not found
  3 - Database connection error
  4 - Validation error
  5 - Data quality checks failed
  99 - Unexpected error

For more information, visit the project documentation.
        """
    )
    
    # Positional arguments - NOW OPTIONAL (reads from .env if not provided)
    parser.add_argument(
        'input_file',
        nargs='?',
        type=Path,
        default=None,
        help='Path to input CSV file (optional - reads from .env if not provided)'
    )
    
    # Output options
    output_group = parser.add_argument_group('Output Options')
    output_group.add_argument(
        '-o', '--output-dir',
        type=Path,
        default=None,
        help='Directory for output reports (default: ./reports)'
    )
    output_group.add_argument(
        '--clean-dir',
        type=Path,
        default=None,
        help='Directory for clean data output (default: ./clean)'
    )
    output_group.add_argument(
        '--log-dir',
        type=Path,
        default=None,
        help='Directory for log files (default: ./logs)'
    )
    
    # Validation options
    validation_group = parser.add_argument_group('Validation Options')
    validation_group.add_argument(
        '--tolerance',
        type=float,
        default=0.03,
        help='AC-level vote tolerance percentage (default: 0.03 = 3%%)'
    )
    validation_group.add_argument(
        '--top-n',
        type=int,
        default=1,
        help='Number of top candidates to validate ranking (default: 1 = winner only)'
    )
    validation_group.add_argument(
        '--max-booth-votes',
        type=int,
        default=2000,
        help='Maximum plausible votes per booth (default: 2000)'
    )
    validation_group.add_argument(
        '--skip-db-checks',
        action='store_true',
        help='Skip database validation checks (offline mode)'
    )
    
    # Override election parameters (optional)
    override_group = parser.add_argument_group('Parameter Overrides')
    override_group.add_argument(
        '--state',
        type=str,
        help='Override state abbreviation (auto-detected from filename)'
    )
    override_group.add_argument(
        '--year',
        type=int,
        help='Override election year (auto-detected from filename)'
    )
    override_group.add_argument(
        '--election-type',
        type=str,
        help='Override election type (auto-detected from filename)'
    )
    
    # Verbosity options
    verbosity_group = parser.add_argument_group('Verbosity Options')
    verbosity_group.add_argument(
        '-v', '--verbose',
        action='store_true',
        help='Enable verbose output (DEBUG level logging)'
    )
    verbosity_group.add_argument(
        '-q', '--quiet',
        action='store_true',
        help='Suppress all output except errors'
    )
    verbosity_group.add_argument(
        '--no-color',
        action='store_true',
        help='Disable colored console output'
    )
    
    # Utility options
    utility_group = parser.add_argument_group('Utility Options')
    utility_group.add_argument(
        '--list-checks',
        action='store_true',
        help='List all available quality checks and exit'
    )
    utility_group.add_argument(
        '--version',
        action='version',
        version='%(prog)s 2.0.0'
    )
    utility_group.add_argument(
        '--dry-run',
        action='store_true',
        help='Validate configuration without running checks'
    )
    
    return parser


def list_available_checks() -> None:
    """Print list of available quality checks."""
    checks = [
        ("Year Validation", "Verifies all records match expected election year"),
        ("Election Type Validation", "Verifies all records match expected election type (AE/GE/etc)"),
        ("State Validation", "Verifies all records match expected state abbreviation"),
        ("Booth Number Validation", "Checks for blank or invalid booth numbers"),
        ("Party Abbreviation Validation", "Validates party codes against reference data"),
        ("Candidate Name Formatting", "Checks for digits and extra spaces in names"),
        ("Candidate Name Validation", "Validates candidate names against reference data"),
        ("Vote Count Validation", "Flags implausibly high booth-level vote counts"),
        ("Candidate-Party Mapping", "Validates candidate-party combinations"),
        ("Duplicate Row Detection", "Identifies duplicate records"),
        ("Candidate Count Deviation", "Detects AC-booth candidate count mismatches"),
        ("AC Vote Total Reconciliation", "Compares AC totals with reference data"),
        ("Top-N Ranking Validation", "Validates top candidate rankings at AC level"),
    ]
    
    print("\n╔═══════════════════════════════════════════════════════════════╗")
    print("║              Available Quality Checks                          ║")
    print("╚═══════════════════════════════════════════════════════════════╝\n")
    
    for name, description in checks:
        print(f"  ▸ {name}")
        print(f"    {description}\n")
    
    print("UAT Score Components:")
    print("  • Vote Validation:     40% weight")
    print("  • Metadata Validation: 20% weight")
    print("  • Candidate Validation: 20% weight")
    print("  • Ranking Validation:  20% weight")
    print()


def validate_args(args: argparse.Namespace) -> Optional[ExitCode]:
    """
    Validate parsed arguments.
    
    Args:
        args: Parsed arguments
        
    Returns:
        ExitCode if validation fails, None if valid
    """
    import os
    from dotenv import load_dotenv
    
    # Check for utility commands that don't need input file
    if args.list_checks:
        return None
    
    # Try to find and load .env file
    # Look in current directory and script directory
    script_dir = Path(__file__).parent.parent  # Go up from src/ to project root
    possible_env_paths = [
        Path.cwd() / '.env',           # Current working directory
        script_dir / '.env',           # Script's parent directory
        Path.cwd() / 'config' / '.env' # Config subdirectory
    ]
    
    env_loaded = False
    env_path_used = None
    for env_path in possible_env_paths:
        if env_path.exists():
            load_dotenv(env_path)
            env_loaded = True
            env_path_used = env_path
            break
    
    if not env_loaded:
        load_dotenv()  # Try default behavior
    
    # Input file can come from CLI or .env
    if args.input_file is None:
        env_input = os.getenv("INPUT_CSV_FILE")
        
        if not env_input:
            print("Error: No input file specified.", file=sys.stderr)
            print("", file=sys.stderr)
            print("Options:", file=sys.stderr)
            print("  1. Provide via CLI:  python run.py data/file.csv", file=sys.stderr)
            print("  2. Set in .env file: INPUT_CSV_FILE=path/to/file.csv", file=sys.stderr)
            print("", file=sys.stderr)
            print("Debug info:", file=sys.stderr)
            print(f"  Current directory: {Path.cwd()}", file=sys.stderr)
            print(f"  .env file found: {env_loaded}", file=sys.stderr)
            if env_path_used:
                print(f"  .env location: {env_path_used}", file=sys.stderr)
            print(f"  Checked paths:", file=sys.stderr)
            for p in possible_env_paths:
                exists = "EXISTS" if p.exists() else "NOT FOUND"
                print(f"    {p} - {exists}", file=sys.stderr)
            return ExitCode.CONFIG_ERROR
        
        # Convert to Path and normalize (strip quotes and whitespace)
        clean_path = env_input.strip().strip('"').strip("'")
        args.input_file = Path(clean_path)
        print(f"Using INPUT_CSV_FILE from .env: {args.input_file}")
    
    # Validate input file exists
    if not args.input_file.exists():
        print(f"Error: Input file not found: {args.input_file}", file=sys.stderr)
        return ExitCode.FILE_NOT_FOUND
    
    # Validate tolerance range
    if not 0 < args.tolerance < 1:
        print(f"Error: Tolerance must be between 0 and 1, got {args.tolerance}", file=sys.stderr)
        return ExitCode.CONFIG_ERROR
    
    # Validate top-n range
    if not 1 <= args.top_n <= 20:
        print(f"Error: Top-N must be between 1 and 20, got {args.top_n}", file=sys.stderr)
        return ExitCode.CONFIG_ERROR
    
    # Warn about conflicting verbosity options
    if args.verbose and args.quiet:
        print("Warning: Both --verbose and --quiet specified, using --verbose", file=sys.stderr)
    
    return None


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """
    Parse command line arguments.
    
    Args:
        argv: Command line arguments (defaults to sys.argv)
        
    Returns:
        Parsed arguments namespace
    """
    parser = create_parser()
    return parser.parse_args(argv)


def print_banner() -> None:
    """Print application banner."""
    banner = """
╔═══════════════════════════════════════════════════════════════╗
║           Election Data UAT Pipeline v2.0                      ║
║                  Quality Assurance System                      ║
╚═══════════════════════════════════════════════════════════════╝
    """
    print(banner)
