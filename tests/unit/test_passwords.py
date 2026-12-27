"""Tests for Argon2 password hashing. Each hash takes ~50 ms on purpose (that's the point)."""

from shopmate.auth.passwords import dummy_password_hash, hash_password, verify_password


def test_hash_is_not_the_password_and_is_argon2id() -> None:
    password_hash = hash_password("demo1234")

    assert "demo1234" not in password_hash
    assert password_hash.startswith("$argon2id$")


def test_correct_password_verifies() -> None:
    assert verify_password("demo1234", hash_password("demo1234")) is True


def test_wrong_password_does_not_verify() -> None:
    password_hash = hash_password("demo1234")

    assert verify_password("demo1235", password_hash) is False
    assert verify_password("DEMO1234", password_hash) is False
    assert verify_password("", password_hash) is False


def test_same_password_gets_a_different_hash_each_time() -> None:
    """A random salt per hash: equal passwords can't be spotted in a stolen table."""
    first = hash_password("demo1234")
    second = hash_password("demo1234")

    assert first != second
    assert verify_password("demo1234", first)
    assert verify_password("demo1234", second)


def test_a_stored_value_that_is_not_a_hash_never_verifies() -> None:
    # e.g. someone put a plain password into the column by mistake
    assert verify_password("demo1234", "demo1234") is False


def test_dummy_hash_is_a_real_hash_that_matches_nothing_we_use() -> None:
    assert dummy_password_hash().startswith("$argon2id$")
    assert verify_password("demo1234", dummy_password_hash()) is False
