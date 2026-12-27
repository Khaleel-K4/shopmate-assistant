"""Rate limits and the daily LLM budget for the public demo (step 6.3).

Why: the demo runs on Gemini's free tier and a small server. Without limits, one visitor
(or one script) could use up the day's free model quota, or tie up the server with logins
(password hashing is slow on purpose), and the demo would be dead for everyone else.

What is limited (the numbers come from the settings, see config.py):
* AI requests (/chat, /staff/ask, /staff/invoices), each costing Gemini calls:
  - per visitor per minute and per visitor per day (visitor = IP address, visitor_ip.py),
  - per account per day: everyone shares the demo logins, so no single account may use
    up the whole budget,
  - the whole app's Gemini calls per day. Counted exactly AFTER each request (a chat
    message can take 2 to 5 calls), so the last request of the day may go a few calls
    over: the budget is set with room to spare.
* Light requests (/auth/login, /tickets): per visitor per minute.

A refused request is not counted. Windows: "per minute" = the last 60 seconds; "per day"
= the UTC calendar day, so the daily counts reset at 00:00 UTC (03:00 in Jordan).

Where the counts live: in this process's memory, behind a lock. Enough for ONE container
running ONE API process; everything resets when it restarts. Several servers would need a
shared store (Redis or Postgres). IP addresses are kept for the current day only and are
never logged or saved.

This module knows nothing about HTTP: api/limits.py turns LimitReached into a 429.
"""

import math
import threading
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from shopmate.config import Settings

MINUTE = timedelta(seconds=60)

TOO_MANY_MESSAGE = "Too many requests. Please wait {seconds} seconds and try again."
VISITOR_DAY_MESSAGE = (
    "You've reached today's limit of {limit} AI requests for this demo. "
    "It resets at 00:00 UTC ({hours})."
)
ACCOUNT_DAY_MESSAGE = (
    "This demo account has reached today's limit of {limit} AI requests. "
    "Try another demo account, or come back after 00:00 UTC ({hours})."
)
BUDGET_MESSAGE = (
    "The demo's AI budget for today is used up. It resets at 00:00 UTC ({hours}). "
    "Thanks for trying ShopMate!"
)


@dataclass(frozen=True)
class RateLimits:
    """The numbers. See config.py for what each one is for."""

    ai_per_visitor_per_minute: int
    ai_per_visitor_per_day: int
    ai_per_account_per_day: int
    model_calls_per_day: int
    light_per_visitor_per_minute: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "RateLimits":
        return cls(
            ai_per_visitor_per_minute=settings.ai_requests_per_minute,
            ai_per_visitor_per_day=settings.ai_requests_per_day,
            ai_per_account_per_day=settings.ai_requests_per_account_per_day,
            model_calls_per_day=settings.llm_daily_call_budget,
            light_per_visitor_per_minute=settings.light_requests_per_minute,
        )


class LimitReached(Exception):
    """A request over a limit. The message is for the user; `retry_after` is in seconds."""

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def utc_now() -> datetime:
    return datetime.now(UTC)


class RateLimiter:
    """Counts requests and Gemini calls, and refuses what would go over a limit.

    Thread-safe: FastAPI runs our endpoints in a thread pool, so two requests can arrive
    at the same moment. `now` is a parameter so tests can move the clock without waiting.
    """

    def __init__(self, limits: RateLimits, now: Callable[[], datetime] = utc_now) -> None:
        self.limits = limits
        self._now = now
        self._lock = threading.Lock()
        # When each allowed request of the last minute happened, per (kind, visitor).
        self._recent: dict[tuple[str, str], deque[datetime]] = {}
        # Today's counts. All of them (IP addresses included) are dropped at 00:00 UTC.
        self._today: date = now().date()
        self._ai_requests_per_visitor: Counter[str] = Counter()
        self._ai_requests_per_account: Counter[int] = Counter()
        self._model_calls_today = 0

    def allow_ai_request(self, visitor: str, account_id: int) -> None:
        """Count one AI request, or raise LimitReached if any AI limit is used up."""
        limits = self.limits
        with self._lock:
            now = self._now()
            self._start_new_day_if_needed(now)
            hours = time_until_midnight_text(now)

            # The budget first: when it's gone, that's the only thing worth saying.
            if self._model_calls_today >= limits.model_calls_per_day:
                raise LimitReached(BUDGET_MESSAGE.format(hours=hours), seconds_until_midnight(now))
            recent = self._recent_requests(("ai", visitor), now)
            if len(recent) >= limits.ai_per_visitor_per_minute:
                raise too_many_requests(recent, now)
            if self._ai_requests_per_visitor[visitor] >= limits.ai_per_visitor_per_day:
                message = VISITOR_DAY_MESSAGE.format(
                    limit=limits.ai_per_visitor_per_day, hours=hours
                )
                raise LimitReached(message, seconds_until_midnight(now))
            if self._ai_requests_per_account[account_id] >= limits.ai_per_account_per_day:
                message = ACCOUNT_DAY_MESSAGE.format(
                    limit=limits.ai_per_account_per_day, hours=hours
                )
                raise LimitReached(message, seconds_until_midnight(now))

            recent.append(now)
            self._ai_requests_per_visitor[visitor] += 1
            self._ai_requests_per_account[account_id] += 1

    def allow_light_request(self, visitor: str) -> None:
        """Count one light request (login, ticket), or raise LimitReached."""
        with self._lock:
            now = self._now()
            self._start_new_day_if_needed(now)
            recent = self._recent_requests(("light", visitor), now)
            if len(recent) >= self.limits.light_per_visitor_per_minute:
                raise too_many_requests(recent, now)
            recent.append(now)

    def add_model_calls(self, calls: int) -> None:
        """Add the Gemini calls a finished request made to today's budget."""
        with self._lock:
            self._start_new_day_if_needed(self._now())
            self._model_calls_today += calls

    def model_calls_today(self) -> int:
        with self._lock:
            self._start_new_day_if_needed(self._now())
            return self._model_calls_today

    def _recent_requests(self, key: tuple[str, str], now: datetime) -> deque[datetime]:
        """This visitor's requests of this kind in the last 60 seconds (older ones dropped)."""
        recent = self._recent.setdefault(key, deque())
        while recent and now - recent[0] >= MINUTE:
            recent.popleft()
        return recent

    def _start_new_day_if_needed(self, now: datetime) -> None:
        """At the first request after 00:00 UTC: forget yesterday's counts and addresses."""
        if now.date() == self._today:
            return
        self._today = now.date()
        self._ai_requests_per_visitor.clear()
        self._ai_requests_per_account.clear()
        self._model_calls_today = 0
        # Keep only the visitors seen in the last minute (their per-minute limit still
        # applies across midnight); forget everyone else.
        self._recent = {
            key: recent
            for key, recent in self._recent.items()
            if recent and now - recent[-1] < MINUTE
        }


def too_many_requests(recent: deque[datetime], now: datetime) -> LimitReached:
    """The per-minute refusal: wait until the oldest request of the minute drops out."""
    seconds = max(1, math.ceil((recent[0] + MINUTE - now).total_seconds()))
    return LimitReached(TOO_MANY_MESSAGE.format(seconds=seconds), seconds)


def seconds_until_midnight(now: datetime) -> int:
    """Whole seconds until the next 00:00 UTC (at least 1)."""
    midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=UTC)
    return max(1, math.ceil((midnight - now).total_seconds()))


def time_until_midnight_text(now: datetime) -> str:
    """'in about 5 hours' / 'in less than an hour', for the daily-limit messages."""
    hours = seconds_until_midnight(now) // 3600
    if hours < 1:
        return "in less than an hour"
    if hours == 1:
        return "in about 1 hour"
    return f"in about {hours} hours"
