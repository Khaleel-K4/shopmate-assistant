"""The one-click login buttons must select the intended seeded accounts."""

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from shopmate.chat_client import LoginResult
from shopmate.db.demo_users import DEMO_USERS

UI_DIR = Path(__file__).resolve().parents[2] / "ui"


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.syspath_prepend(str(UI_DIR))
    return AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=10)


def test_the_ui_lists_exactly_the_seeded_logins(app: AppTest) -> None:
    app.run()
    assert not app.exception
    table = next(item.value for item in app.markdown if item.value.startswith("| Email"))
    assert table.splitlines()[2:] == [
        f"| `{user.email}` | `{user.password}` | {user.role} |" for user in DEMO_USERS
    ]


@pytest.mark.parametrize(
    ("role", "email"),
    [("customer", "hala.momani19@example.com"), ("staff", "staff@example.com")],
)
def test_one_click_login_uses_seeded_credentials(app: AppTest, role: str, email: str) -> None:
    account = next(user for user in DEMO_USERS if user.email == email)
    assert account.role == role
    with patch("shopmate.chat_client.login", return_value=LoginResult("token", role, 60)) as login:
        app.run()
        app.button(key=f"try_{role}").click().run()
    assert not app.exception
    login.assert_called_once()
    assert login.call_args.args[:2] == (email, account.password)
    assert app.session_state.role == role
