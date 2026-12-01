#!/usr/bin/env python
"""
Election UAT Pipeline - Entry Point

Supports two modes:
1. Single file mode: python run.py [options]
2. Batch mode: python run.py --batch [options]

Configuration is read from .env file.

Usage:
    python run.py                      # Run UAT on single file from .env
    python run.py -v                   # Verbose mode
    python run.py --batch              # Run UAT on all elections in tracking CSV
    python run.py --help               # Show all options
"""

import sys
import os
from pathlib import Path

# ============================================
# CRITICAL: Load .env BEFORE importing anything else
# ============================================
script_dir = Path(__file__).parent.resolve()
env_file = script_dir / '.env'

print(f"Looking for .env at: {env_file}")

if env_file.exists():
    print(f"✓ Found .env file")
    try:
        from dotenv import load_dotenv
        load_dotenv(env_file, override=True)
        
        # Debug: show what was loaded
        input_file = os.getenv("INPUT_CSV_FILE")
        tracking_file = os.getenv("FORM20_TRACKING_CSV")
        
        if input_file:
            print(f"✓ INPUT_CSV_FILE = {input_file}")
        if tracking_file:
            print(f"✓ FORM20_TRACKING_CSV = {tracking_file}")
        if not input_file and not tracking_file:
            print("✗ No INPUT_CSV_FILE or FORM20_TRACKING_CSV found in .env")
    except ImportError:
        print("Error: python-dotenv not installed. Run: pip install python-dotenv")
        sys.exit(1)
else:
    print(f"✗ No .env file found")
    print(f"  Create one by copying .env.example to .env")

print("-" * 50)


def run_single_mode():
    """Run UAT on a single file."""
    from src.main import main
    return main()


def run_batch_mode():
    """Run UAT on all elections in tracking CSV."""
    from src.batch_processor import run_batch_sync
    from src.config import DatabaseConfig, QCThresholds
    from src.logger import setup_logger
    
    # Get paths from environment
    tracking_csv = os.getenv("FORM20_TRACKING_CSV")
    output_dir = os.getenv("OUTPUT_REPORT_PATH", "./reports")
    
    if not tracking_csv:
        print("Error: FORM20_TRACKING_CSV not set in .env file", file=sys.stderr)
        print("Add: FORM20_TRACKING_CSV=path/to/Form_20_Data.csv", file=sys.stderr)
        return 1
    
    tracking_path = Path(tracking_csv)
    if not tracking_path.exists():
        print(f"Error: Tracking file not found: {tracking_path}", file=sys.stderr)
        return 2
    
    print(f"\n{'='*60}")
    print("  BATCH MODE - Processing Multiple Elections")
    print(f"{'='*60}")
    print(f"Tracking file: {tracking_csv}")
    print(f"Output dir: {output_dir}")
    print()
    
    # Setup
    db_config = DatabaseConfig.from_env()
    if not db_config.validate():
        print("Error: Database configuration incomplete", file=sys.stderr)
        return 3
    
    thresholds = QCThresholds()
    logger = setup_logger("batch_uat", Path(output_dir) / "logs", verbose=True)
    
    try:
        results_df = run_batch_sync(
            tracking_csv=tracking_csv,
            output_dir=output_dir,
            db_config=db_config,
            thresholds=thresholds,
            logger=logger
        )
        
        # Save consolidated results
        results_file = Path(output_dir) / f"UAT_Batch_Results_{Path(tracking_csv).stem}.csv"
        results_df.to_csv(results_file, index=False)
        print(f"\nConsolidated results saved: {results_file}")
        
        return 0
        
    except Exception as e:
        print(f"Batch processing failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 99


def main():
    """Main entry point."""
    # Check for batch mode flag
    if '--batch' in sys.argv or '-b' in sys.argv:
        # Remove batch flag from argv before processing
        sys.argv = [arg for arg in sys.argv if arg not in ('--batch', '-b')]
        return run_batch_mode()
    else:
        return run_single_mode()


if __name__ == "__main__":
    sys.exit(main())

