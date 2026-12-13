"""Run from a checkout of GitHub Roadmap Sync to install or upgrade another project."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts/roadmap"))
from installer import main

if __name__ == "__main__":
    main()
