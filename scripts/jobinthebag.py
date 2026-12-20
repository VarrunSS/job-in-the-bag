#!/usr/bin/env python3
"""Run the JobInTheBag engine from a plugin checkout without installing it (used by the Claude Code skills)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from jobinthebag.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
