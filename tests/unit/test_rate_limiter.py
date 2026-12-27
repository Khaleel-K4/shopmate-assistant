"""Unit tests for shopmate.rate_limiter (step 6.3), with a fake clock: nothing waits."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from shopmate.rate_limiter import (
    LimitReached,
    RateLimiter,
    RateLimits,
    seconds_until_midnight,
    time_until_midnight_text,
)

LIMITS = RateLimits(
    ai_per_visitor_per_minute=5,
    ai_per_visitor_per_day=40,
    ai_per_account_per_day=150,
    model_calls_per_day=300,
    light_per_visitor_per_minute=10,
)
NOON = datetime(2026, 11, 17, 12, 0, 0, tzinfo=UTC)
VISITOR = "203.0.113.7"
OTHER_VISITOR = "198.51.100.4"
HALA = 1  # account ids
IBRAHIM = 2


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def make_limiter(
    limits: RateLimits = LIMITS, start: datetime = NOON
) -> tuple[RateLimiter, FakeClock]:
    clock = FakeClock(start)
    return RateLimiter(limits, now=clock), clock


def allow_ai(limiter: RateLimiter, times: int, visitor: str = VISITOR, account: int = HALA) -> None:
    for _ in range(times):
        limiter.allow_ai_request(visitor, account)


# --- per visitor, per minute ------------------------------------------------------------


def test_the_sixth_ai_request_in_a_minute_is_refused() -> None:
    limiter, _ = make_limiter()
    allow_ai(limiter, 5)

    with pytest.raises(LimitReached, match="Too many requests. Please wait 60 seconds"):
        limiter.allow_ai_request(VISITOR, HALA)


def test_retry_after_is_when_the_oldest_request_leaves_the_minute() -> None:
    limiter, clock = make_limiter()
    allow_ai(limiter, 1)
    clock.advance(20)
    allow_ai(limiter, 4)

    with pytest.raises(LimitReached) as refusal:
        limiter.allow_ai_request(VISITOR, HALA)
    assert refusal.value.retry_after == 40  # the first request leaves the window at 60 s


def test_after_a_minute_the_visitor_may_send_again() -> None:
    limiter, clock = make_limiter()
    allow_ai(limiter, 5)
    clock.advance(60)

    limiter.allow_ai_request(VISITOR, HALA)  # no exception


def test_a_refused_request_is_not_counted() -> None:
    limiter, clock = make_limiter()
    allow_ai(limiter, 5)
    for _ in range(3):
        with pytest.raises(LimitReached):
            limiter.allow_ai_request(VISITOR, HALA)
    clock.advance(60)

    allow_ai(limiter, 5)  # the full five again, the refusals didn't use any


def test_visitors_are_counted_separately() -> None:
    limiter, _ = make_limiter()
    allow_ai(limiter, 5, visitor=VISITOR)

    limiter.allow_ai_request(OTHER_VISITOR, HALA)  # no exception


# --- per visitor and per account, per day -----------------------------------------------


def test_the_visitor_daily_limit_holds_until_midnight_utc() -> None:
    limiter, clock = make_limiter()
    for _ in range(40):
        limiter.allow_ai_request(VISITOR, HALA)
        clock.advance(60)  # never over the per-minute limit

    with pytest.raises(LimitReached, match="today's limit of 40 AI requests") as refusal:
        limiter.allow_ai_request(VISITOR, HALA)
    assert refusal.value.retry_after == seconds_until_midnight(clock.now)
    assert "00:00 UTC" in str(refusal.value)


def test_an_account_is_limited_whatever_visitor_uses_it() -> None:
    limits = RateLimits(
        1000,
        1000,
        ai_per_account_per_day=3,
        model_calls_per_day=1000,
        light_per_visitor_per_minute=1000,
    )
    limiter, _ = make_limiter(limits)
    for visitor in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
        limiter.allow_ai_request(visitor, HALA)

    with pytest.raises(LimitReached, match="Try another demo account"):
        limiter.allow_ai_request("10.0.0.4", HALA)
    limiter.allow_ai_request("10.0.0.4", IBRAHIM)  # another account still works


def test_daily_counts_start_again_after_midnight_utc() -> None:
    limiter, clock = make_limiter(start=datetime(2026, 11, 17, 23, 0, tzinfo=UTC))
    for _ in range(40):
        limiter.allow_ai_request(VISITOR, HALA)
        clock.advance(60)  # ends at 23:40
    clock.now = datetime(2026, 11, 18, 0, 0, 1, tzinfo=UTC)

    limiter.allow_ai_request(VISITOR, HALA)  # no exception: a new UTC day


def test_the_minute_limit_still_holds_across_midnight() -> None:
    limiter, clock = make_limiter(start=datetime(2026, 11, 17, 23, 59, 58, tzinfo=UTC))
    allow_ai(limiter, 5)
    clock.advance(3)  # 00:00:01, a new day, but only 3 seconds later

    with pytest.raises(LimitReached, match="Too many requests"):
        limiter.allow_ai_request(VISITOR, HALA)


# --- the daily budget of model calls ----------------------------------------------------


def test_the_budget_counts_model_calls_not_requests() -> None:
    limits = RateLimits(1000, 1000, 1000, model_calls_per_day=10, light_per_visitor_per_minute=1000)
    limiter, _ = make_limiter(limits)
    limiter.allow_ai_request(VISITOR, HALA)
    limiter.add_model_calls(4)  # one chat message that took 4 calls
    limiter.allow_ai_request(VISITOR, HALA)
    limiter.add_model_calls(6)

    assert limiter.model_calls_today() == 10
    with pytest.raises(LimitReached, match="AI budget for today is used up"):
        limiter.allow_ai_request(OTHER_VISITOR, IBRAHIM)  # it's for everyone


def test_the_budget_is_reported_before_any_other_limit() -> None:
    limits = RateLimits(1, 1000, 1000, model_calls_per_day=1, light_per_visitor_per_minute=1000)
    limiter, clock = make_limiter(limits)
    limiter.allow_ai_request(VISITOR, HALA)
    limiter.add_model_calls(1)

    with pytest.raises(LimitReached, match="AI budget") as refusal:
        limiter.allow_ai_request(VISITOR, HALA)  # also over the minute limit
    assert refusal.value.retry_after == seconds_until_midnight(clock.now)


def test_the_budget_resets_at_midnight_utc() -> None:
    limits = RateLimits(1000, 1000, 1000, model_calls_per_day=2, light_per_visitor_per_minute=1000)
    limiter, clock = make_limiter(limits)
    limiter.add_model_calls(2)
    clock.now = datetime(2026, 11, 18, 0, 0, 0, tzinfo=UTC)

    assert limiter.model_calls_today() == 0
    limiter.allow_ai_request(VISITOR, HALA)  # no exception


def test_a_used_up_budget_does_not_block_login_or_tickets() -> None:
    limits = RateLimits(1000, 1000, 1000, model_calls_per_day=1, light_per_visitor_per_minute=10)
    limiter, _ = make_limiter(limits)
    limiter.add_model_calls(1)

    limiter.allow_light_request(VISITOR)  # no exception


# --- light requests (login, tickets) ----------------------------------------------------


def test_the_eleventh_light_request_in_a_minute_is_refused() -> None:
    limiter, _ = make_limiter()
    for _ in range(10):
        limiter.allow_light_request(VISITOR)

    with pytest.raises(LimitReached, match="Too many requests"):
        limiter.allow_light_request(VISITOR)


def test_light_and_ai_requests_have_separate_minute_limits() -> None:
    limiter, _ = make_limiter()
    for _ in range(10):
        limiter.allow_light_request(VISITOR)

    allow_ai(limiter, 5)  # no exception: logins didn't use the AI allowance


# --- several requests at the same moment ------------------------------------------------


def test_requests_arriving_together_never_get_more_than_the_limit() -> None:
    limiter, _ = make_limiter()
    allowed: list[bool] = []
    start = threading.Barrier(50)

    def one_request() -> None:
        start.wait()  # all 50 threads ask at the same moment
        try:
            limiter.allow_ai_request(VISITOR, HALA)
            allowed.append(True)
        except LimitReached:
            allowed.append(False)

    threads = [threading.Thread(target=one_request) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert allowed.count(True) == 5


# --- the time helpers -------------------------------------------------------------------


def test_seconds_until_midnight_utc() -> None:
    assert seconds_until_midnight(datetime(2026, 11, 17, 23, 0, 0, tzinfo=UTC)) == 3600
    assert seconds_until_midnight(datetime(2026, 11, 17, 23, 59, 59, 500000, tzinfo=UTC)) == 1


@pytest.mark.parametrize(
    ("now", "text"),
    [
        (datetime(2026, 11, 17, 12, 0, tzinfo=UTC), "in about 12 hours"),
        (datetime(2026, 11, 17, 22, 30, tzinfo=UTC), "in about 1 hour"),
        (datetime(2026, 11, 17, 23, 30, tzinfo=UTC), "in less than an hour"),
    ],
)
def test_time_until_midnight_text(now: datetime, text: str) -> None:
    assert time_until_midnight_text(now) == text


def test_the_numbers_come_from_the_settings() -> None:
    from shopmate.config import Settings

    settings = Settings(
        gemini_api_key="k",
        database_url="postgresql://u:p@localhost:5432/db",
        jwt_secret_key="x" * 32,
        ai_requests_per_minute=2,
        ai_requests_per_day=3,
        ai_requests_per_account_per_day=4,
        llm_daily_call_budget=5,
        light_requests_per_minute=6,
        _env_file=None,
    )

    assert RateLimits.from_settings(settings) == RateLimits(2, 3, 4, 5, 6)
