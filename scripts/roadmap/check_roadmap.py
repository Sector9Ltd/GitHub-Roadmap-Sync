"""Validate the roadmap's feature files and print counts by area, status and milestone.

python -I scripts/roadmap/check_roadmap.py [--root DIR]

Checks every docs/roadmap/<area>/<id>.md: required fields and their enums, id matching the file name and unique
across areas, area matching the folder, the Goal, Done when and Brief sections, every depends_on resolving, no
cycles. Warns on size L, a done item with a dependency not done, and a dependency at a later milestone.
Exit status 1 on any error.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roadmap  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=roadmap.ROADMAP_DIR, help="roadmap folder (default docs/roadmap)")
    args = ap.parse_args()

    features, errors, warnings = roadmap.load_checked(args.root)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"error: {e}")

    c = roadmap.counts(features)
    print(f"roadmap: {len(features)} features")
    for key in ("area", "status", "milestone"):
        print(f"  {key + ':':11}" + (", ".join(f"{k} {n}" for k, n in c[key]) or "none"))
    print(f"  ready now: {len(roadmap.ready(features))}, waiting on the owner: {len(roadmap.waiting(features))}")
    print(f"{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
