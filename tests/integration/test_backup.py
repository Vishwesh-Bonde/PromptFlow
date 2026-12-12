"""SQLite backup and restoration tests."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.database.backup import (
    BackupError,
    create_backup,
    restore_backup,
    validate_database,
)


def _make_database(path: Path, value: str) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        conn.execute("INSERT INTO marker (value) VALUES (?)", (value,))
        conn.commit()


def _read_marker(path: Path) -> str:
    with closing(sqlite3.connect(path)) as conn:
        return str(conn.execute("SELECT value FROM marker").fetchone()[0])


def test_backup_is_consistent_and_refuses_overwrite(tmp_path: Path) -> None:
    source = tmp_path / "promptflow.db"
    _make_database(source, "original")

    backup = create_backup(source)
    validate_database(backup)
    assert _read_marker(backup) == "original"
    with pytest.raises(BackupError):
        create_backup(source, backup)
    with pytest.raises(BackupError):
        create_backup(tmp_path / "missing.db", tmp_path / "out.db")


def test_restore_preserves_target_snapshot_and_data(tmp_path: Path) -> None:
    source = tmp_path / "promptflow.db"
    _make_database(source, "original")
    backup = create_backup(source, tmp_path / "manual-backup.db")

    _make_database(tmp_path / "changed.db", "changed")
    changed = tmp_path / "changed.db"
    with closing(sqlite3.connect(changed)) as conn:
        conn.execute("DELETE FROM marker")
        conn.execute("INSERT INTO marker (value) VALUES ('changed')")
        conn.commit()

    pre_restore = restore_backup(backup, changed, force=True)
    assert pre_restore is not None
    assert pre_restore.exists()
    assert _read_marker(changed) == "original"
    assert _read_marker(pre_restore) == "changed"


def test_restore_requires_force_for_existing_target(tmp_path: Path) -> None:
    source = tmp_path / "promptflow.db"
    _make_database(source, "original")
    backup = create_backup(source, tmp_path / "backup.db")
    with pytest.raises(BackupError):
        restore_backup(backup, source)


def test_integrity_check_rejects_corrupt_file(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a sqlite database")
    with pytest.raises(BackupError):
        validate_database(corrupt)
