"""Restore a PromptFlow SQLite backup.

Stop the application before running this command.

Usage:
    python scripts/restore_db.py BACKUP --database PATH --force
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.database.backup import BackupError, restore_backup  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--database", type=Path, help="Target SQLite database")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing target database",
    )
    parser.add_argument(
        "--no-pre-restore-backup",
        action="store_true",
        help="Do not snapshot the current target before replacing it",
    )
    args = parser.parse_args()
    target = args.database or load_settings().database_path
    try:
        pre_restore = restore_backup(
            args.backup,
            target,
            force=args.force,
            backup_current=not args.no_pre_restore_backup,
        )
    except BackupError as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1
    print(f"Restored {target}")
    if pre_restore is not None:
        print(f"Pre-restore backup: {pre_restore}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
