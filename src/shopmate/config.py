"""Application settings, loaded from environment variables and the .env file.

Every other module gets its configuration from `get_settings()` instead of reading
`os.environ` directly. That gives one place to see every setting the app needs, and
the app fails at startup with a clear message if a required one is missing.
"""

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def sample_invoices_only() -> bool:
    """Shared process setting so Streamlit never needs the API's database secrets."""
    mode = os.environ.get("SHOPMATE_INVOICE_MODE", "all")
    if mode not in ("all", "samples"):
        raise ValueError("SHOPMATE_INVOICE_MODE must be 'all' or 'samples'")
    return mode == "samples"


class Settings(BaseSettings):
    """All configuration for ShopMate. Field names match .env keys, case-insensitively."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # Startup errors can otherwise include raw input before SecretStr validation.
        hide_input_in_errors=True,
        # .env may hold keys for tools that aren't wired up yet; don't crash on them.
        extra="ignore",
    )

    # --- LLM ---
    # Adding a provider (e.g. "azure_openai") = add it here + one branch in llm.py.
    llm_provider: Literal["gemini", "groq"] = "gemini"
    # SecretStr hides the value in print(), logs and error messages.
    # Call .get_secret_value() only at the moment the real value is needed.
    gemini_api_key: SecretStr
    groq_api_key: SecretStr = SecretStr("")
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    llm_model: str = "gemini-3.6-flash"
    llm_model_lite: str = "gemini-3.5-flash-lite"
    # Both have a minimum of 1 because the Google SDK quietly treats 0 as something else:
    # a timeout that rounds to 0 ms means "no timeout at all", and 0 attempts means
    # "use the SDK default of 5". Rejecting those here turns a silent surprise into a
    # clear startup error.
    llm_timeout_seconds: float = Field(default=30.0, ge=1)
    llm_max_attempts: int = Field(default=3, ge=1)

    # --- Embeddings (local model, no API key) ---
    # Must be an E5-family model: rag/embeddings.py adds E5's "query: " / "passage: "
    # prefixes and the pgvector column expects its 384 dimensions.
    embedding_model: str = "intfloat/multilingual-e5-small"

    # --- Database ---
    # Secret because the URL contains the database password.
    database_url: SecretStr
    # The read-only role for "Ask your data" (db/migrations/005_analytics.sql).
    # Optional, so the rest of the app runs without them. The password is what
    # scripts/migrate.py gives the role; the URL logs in with that same password.
    # 16+ characters: this login is reachable from the internet through the pooler.
    analytics_db_password: SecretStr | None = Field(default=None, min_length=16)
    analytics_database_url: SecretStr | None = None

    # --- Auth (JWT access tokens) ---
    # Signs every login token: whoever knows it can mint a token for any customer.
    # Generate the key with the command in .env.example.
    jwt_secret_key: SecretStr = Field(min_length=32)

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_example_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value().strip()
        if len(key) < 32 or key.startswith("replace-me-"):
            raise ValueError("Generate a new JWT_SECRET_KEY as shown in .env.example")
        return value

    # Short-lived on purpose: a stolen token works only until it expires, because
    # tokens are not stored anywhere and so cannot be revoked one by one.
    jwt_expire_minutes: int = Field(default=60, ge=1)

    # --- Tracing (Langfuse, step 5.6) ---
    # On only when BOTH keys are set; empty (the default) = off. The public key only
    # names the project; the secret key is what lets someone write to it.
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "https://cloud.langfuse.com"

    # --- Public demo limits (step 6.3, rate_limiter.py) ---
    # "AI requests" = /chat, /staff/ask and /staff/invoices: each one costs Gemini calls.
    # Per visitor (IP address): a burst limit and a daily limit. 3 a minute, because
    # gemini-3.5-flash-lite allows 15 calls a minute for the WHOLE app and one AI request
    # takes 2-3 calls.
    ai_requests_per_minute: int = Field(default=3, ge=1)
    ai_requests_per_day: int = Field(default=20, ge=1)
    # Per account. Every visitor shares the demo logins, so this stops one account from
    # using up the whole day's budget (200 calls = about 80 AI requests).
    ai_requests_per_account_per_day: int = Field(default=40, ge=1)
    # Gemini calls per day for the whole app (UTC day). gemini-3.5-flash-lite's free tier
    # allows 500 a day (AI Studio, 2026-11-17). Under HALF of it on purpose: Google's day
    # starts at midnight Pacific and ours at 00:00 UTC, so one Google day can overlap two
    # of ours. The rest is room for the owner's own runs on the same key.
    llm_daily_call_budget: int = Field(default=200, ge=1)
    # Login and tickets cost no Gemini calls, but a login is slow on purpose (Argon2), so
    # a flood of them could tie up the server.
    light_requests_per_minute: int = Field(default=10, ge=1)

    def model_label(self, kind: Literal["main", "lite"] = "main") -> str:
        """Identify the configured route for reports and cache keys, including failover."""
        primary = self.llm_model if kind == "main" else self.llm_model_lite
        if self.llm_provider == "gemini":
            return primary
        if not self.groq_api_key.get_secret_value().strip():
            return self.gemini_fallback_model
        return f"{primary} (fallback {self.gemini_fallback_model})"

    @property
    def tracing_configured(self) -> bool:
        """True when both Langfuse keys are present."""
        return bool(self.langfuse_public_key and self.langfuse_secret_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only once per process."""
    return Settings()
