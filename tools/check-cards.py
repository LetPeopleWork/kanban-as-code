#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Say what is wrong with the Kanban as Code files in a folder.

Usage: tools/check-cards.py [FOLDER]     (default: the current folder)

Finds every workflow.md below the folder and checks it and its cards.
Exit code 1 if there is an error. Warnings alone give 0.
"""

import argparse
import sys

from kanban_cards import check_folder

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("folder", nargs="?", default=".")
found = list(check_folder(ap.parse_args().folder))
for level, path, problem in found:
    print(f"{level.upper()} {path}: {problem}")
errors = sum(level == "error" for level, _, _ in found)
print(f"{errors} error(s), {len(found) - errors} warning(s)", file=sys.stderr)
sys.exit(1 if errors else 0)
