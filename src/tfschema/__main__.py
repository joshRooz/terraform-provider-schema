"""Allow ``python -m tfschema`` so the tooling runs without being installed."""

from __future__ import annotations

import sys

from tfschema.cli import main

if __name__ == "__main__":
    sys.exit(main())
