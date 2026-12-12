"""Create a consistent PromptFlow SQLite backup.

Usage:
    python scripts/backup_db.py [--database PATH] [--output PATH]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.database.backup import BackupError, create_backup  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="Source SQLite database")
    parser.add_argument("--output", type=Path, help="Exact backup file path")
    args = parser.parse_args()
    source = args.database or load_settings().database_path
    try:
        destination = create_backup(source, args.output)
    except BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
