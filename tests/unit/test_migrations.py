"""Unit tests for the migration runner's file handling. No database needed."""

from pathlib import Path

import pytest

from shopmate.db.migrations import (
    DEFAULT_MIGRATIONS_DIR,
    find_pending,
    list_migration_files,
)


def make_files(directory: Path, names: list[str]) -> None:
    """Create empty files with the given names."""
    for name in names:
        (directory / name).write_text("SELECT 1;", encoding="utf-8")


def test_files_are_sorted_by_number(tmp_path: Path) -> None:
    make_files(tmp_path, ["010_later.sql", "002_users.sql", "001_init.sql"])

    names = [path.name for path in list_migration_files(tmp_path)]

    assert names == ["001_init.sql", "002_users.sql", "010_later.sql"]


def test_non_sql_files_are_ignored(tmp_path: Path) -> None:
    make_files(tmp_path, ["001_init.sql"])
    (tmp_path / "README.md").write_text("notes", encoding="utf-8")

    names = [path.name for path in list_migration_files(tmp_path)]

    assert names == ["001_init.sql"]


@pytest.mark.parametrize("bad_name", ["init.sql", "1_init.sql", "001-init.sql", "001_Init.sql"])
def test_badly_named_file_is_rejected(tmp_path: Path, bad_name: str) -> None:
    make_files(tmp_path, [bad_name])

    with pytest.raises(ValueError, match="Bad migration filename"):
        list_migration_files(tmp_path)


def test_duplicate_number_is_rejected(tmp_path: Path) -> None:
    make_files(tmp_path, ["002_users.sql", "002_tickets.sql"])

    with pytest.raises(ValueError, match="share the number 002"):
        list_migration_files(tmp_path)


def test_find_pending_skips_applied_and_keeps_order() -> None:
    files = [Path("001_init.sql"), Path("002_users.sql"), Path("003_vectors.sql")]

    pending = find_pending(files, applied={"001_init.sql"})

    assert [path.name for path in pending] == ["002_users.sql", "003_vectors.sql"]


def test_find_pending_is_empty_when_everything_is_applied() -> None:
    files = [Path("001_init.sql")]

    assert find_pending(files, applied={"001_init.sql"}) == []


def test_real_migrations_folder_is_valid() -> None:
    """Catches a badly named file in db/migrations/ before it reaches the database."""
    names = [path.name for path in list_migration_files(DEFAULT_MIGRATIONS_DIR)]

    assert names[0] == "001_init.sql"
