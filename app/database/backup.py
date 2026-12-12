"""Consistent SQLite backup, validation, and restoration helpers.

The online SQLite backup API is used so a running application cannot produce a
torn copy. Restoration is deliberately explicit and protects an existing target
by taking a pre-restore snapshot before replacing it.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.core.errors import PromptFlowError


class BackupError(PromptFlowError):
    """Raised when a backup cannot be created, validated, or restored."""


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def validate_database(path: Path) -> None:
    if not path.exists():
        raise BackupError(f"Database does not exist: {path}")
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.Error as exc:
        raise BackupError(f"Could not open database {path}: {exc}") from exc
    result = str(row[0]) if row else ""
    if result.lower() != "ok":
        raise BackupError(f"Integrity check failed for {path}: {result}")


def create_backup(
    source: Path,
    destination: Path | None = None,
    *,
    backup_dir: Path | None = None,
) -> Path:
    source = Path(source)
    if not source.exists():
        raise BackupError(f"Database does not exist: {source}")
    if destination is None:
        target_dir = backup_dir or (source.parent / "backups")
        destination = target_dir / f"{source.stem}-{_timestamp()}.db"
    destination = Path(destination)
    if destination.exists():
        raise BackupError(f"Refusing to overwrite existing backup: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    try:
        with closing(sqlite3.connect(source)) as src, closing(
            sqlite3.connect(destination)
        ) as dst:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.Error as exc:
        destination.unlink(missing_ok=True)
        raise BackupError(f"Backup failed: {exc}") from exc

    try:
        validate_database(destination)
    except BackupError:
        destination.unlink(missing_ok=True)
        raise
    return destination


def restore_backup(
    backup: Path,
    target: Path,
    *,
    force: bool = False,
    backup_current: bool = True,
) -> Path | None:
    """Replace ``target`` with a validated copy of ``backup``.

    The application must be stopped before restoring. If the target already
    exists, a pre-restore backup is created next to it unless disabled.
    """
    backup = Path(backup)
    target = Path(target)
    validate_database(backup)
    if target.exists() and not force:
        raise BackupError(
            f"Target database already exists: {target}. Pass --force to replace it."
        )

    pre_restore: Path | None = None
    if target.exists() and backup_current:
        pre_restore = create_backup(target)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.restore-{os.getpid()}.tmp")
    temporary.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(backup)) as src, closing(
            sqlite3.connect(temporary)
        ) as dst:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
        validate_database(temporary)
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return pre_restore
