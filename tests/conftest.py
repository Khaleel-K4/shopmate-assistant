"""Shared by every test, unit and integration.

Tests disable tracing regardless of the keys in .env. The tracing tests use a fake
client (tests/unit/fake_langfuse.py) so no test sends data to Langfuse.
"""

import pytest

from shopmate import observability


@pytest.fixture(autouse=True)
def no_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observability, "get_tracing_client", lambda: None)
