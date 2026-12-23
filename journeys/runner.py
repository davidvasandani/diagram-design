"""Isolated Action launcher. Import from the pinned checkout, never the caller's cwd."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from journeys.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
