"""Tests for shopmate.config.

Each test passes `_env_file=None` or a temporary file, so the real .env (with real
secrets) is never read during tests.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from shopmate.config import Settings

REQUIRED_VARS = ("GEMINI_API_KEY", "DATABASE_URL", "JWT_SECRET_KEY")
# 32+ characters, like the real setting requires.
TEST_JWT_KEY = "test-jwt-key-" + "x" * 32
OPTIONAL_VARS = (
    "LLM_PROVIDER",
    "GROQ_API_KEY",
    "GEMINI_FALLBACK_MODEL",
    "LLM_MODEL",
    "LLM_MODEL_LITE",
    "LLM_TIMEOUT_SECONDS",
    "LLM_MAX_ATTEMPTS",
    "EMBEDDING_MODEL",
    "JWT_EXPIRE_MINUTES",
    "ANALYTICS_DB_PASSWORD",
    "ANALYTICS_DATABASE_URL",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_BASE_URL",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with none of our variables set in the process environment."""
    for name in REQUIRED_VARS + OPTIONAL_VARS:
        monkeypatch.delenv(name, raising=False)


def test_settings_errors_hide_supplied_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "private-test-value")
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short")
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None)

    message = str(exc.value)
    assert "database_url" in message
    assert "jwt_secret_key" in message
    assert "private-test-value" not in message
    assert "too-short" not in message


@pytest.mark.parametrize("template", [".env.example", "deploy/aws/app.env.example"])
def test_example_signing_keys_cannot_start_the_app(template: str) -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=Path(__file__).resolve().parents[2] / template)
    assert "Generate a new JWT_SECRET_KEY" in str(error.value)


def test_loads_values_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@localhost:5432/db")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_KEY)
    monkeypatch.setenv("LLM_MODEL", "some-other-model")

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key.get_secret_value() == "test-key"
    assert settings.database_url.get_secret_value() == "postgresql://user:pw@localhost:5432/db"
    assert settings.llm_model == "some-other-model"


def test_loads_values_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=file-key\nDATABASE_URL=postgresql://u:p@h:5432/d\n"
        f"JWT_SECRET_KEY={TEST_JWT_KEY}\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.gemini_api_key.get_secret_value() == "file-key"


def test_model_names_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_KEY)

    settings = Settings(_env_file=None)

    assert settings.llm_model == "gemini-3.6-flash"
    assert settings.llm_model_lite == "gemini-3.5-flash-lite"
    assert settings.llm_provider == "gemini"
    assert settings.llm_timeout_seconds == 30
    assert settings.llm_max_attempts == 3
    assert settings.jwt_expire_minutes == 60
    # Optional: only "Ask your data" needs the analytics role.
    assert settings.analytics_db_password is None
    assert settings.analytics_database_url is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LLM_TIMEOUT_SECONDS", "0"),  # would round to 0 ms = no timeout in the Google SDK
        ("LLM_TIMEOUT_SECONDS", "0.5"),
        ("LLM_MAX_ATTEMPTS", "0"),  # the Google SDK reads 0 as "use the default of 5"
        ("LLM_PROVIDER", "openai"),  # no factory branch for it yet
        ("JWT_SECRET_KEY", "too-short"),  # under 32 characters
        ("JWT_EXPIRE_MINUTES", "0"),
        ("ANALYTICS_DB_PASSWORD", "short"),  # under 16 characters
    ],
)
def test_bad_settings_are_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_KEY)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_missing_required_values_fail_with_clear_message() -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    message = str(error.value)
    assert "gemini_api_key" in message
    assert "database_url" in message
    assert "jwt_secret_key" in message
    assert "Field required" in message


def test_secrets_are_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:db-password@h:5432/d")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_KEY)

    settings = Settings(_env_file=None)

    printed = repr(settings) + str(settings)
    assert "super-secret-key" not in printed
    assert "db-password" not in printed
    assert TEST_JWT_KEY not in printed
