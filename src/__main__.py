"""
Module entry point for running election_uat as a module.

Usage:
    python -m election_uat data/MN_2022_AE.csv [options]
"""

import sys
from .main import main

if __name__ == "__main__":
    sys.exit(main())
