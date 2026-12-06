"""`uv run python -m kiwi_ask.ingest [--dry-run | --parse-only] [--reparse] [--force]`"""

import sys

from kiwi_ask.ingest.run import main

sys.exit(main())
