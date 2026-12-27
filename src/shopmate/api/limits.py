"""The rate limits inside the API (step 6.3): who the visitor is, and 429 responses.

The counting itself is in rate_limiter.py. Here:
* visitor_key(): which visitor a request counts for. Inside the container every request
  comes from our own Streamlit UI (127.0.0.1), which passes the visitor's address in the
  X-Visitor-IP header (visitor_ip.py). That header is believed ONLY from 127.0.0.1: from
  anywhere else, the sender could simply write someone else's address in it.
* RequestLimits: what an endpoint calls. A refusal becomes HTTP 429 with a Retry-After
  header and a message written for the visitor.

The limiter lives on the app (app.state.rate_limiter, made by create_app), so every app,
and every test's app, has its own counts.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, Request, status

from shopmate.observability import record_usage
from shopmate.rate_limiter import LimitReached, RateLimiter
from shopmate.visitor_ip import VISITOR_IP_HEADER, parse_ip, rate_limit_key

# The UI runs in the same container, so its requests come from the loopback address.
LOCAL_ADDRESSES = frozenset({"127.0.0.1", "::1"})


def visitor_key(request: Request) -> str:
    """The key this request's visitor is counted under (an IPv4 address or IPv6 /64)."""
    connection_ip = request.client.host if request.client else "unknown"
    claimed_ip = parse_ip(request.headers.get(VISITOR_IP_HEADER))
    if connection_ip in LOCAL_ADDRESSES and claimed_ip is not None:
        return rate_limit_key(str(claimed_ip))
    return rate_limit_key(connection_ip)


def too_many_requests(limit: LimitReached) -> HTTPException:
    """HTTP 429, with Retry-After (seconds) for programs and the message for people."""
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        str(limit),
        headers={"Retry-After": str(limit.retry_after)},
    )


class RequestLimits:
    """The limits for ONE request: the app's limiter plus who the visitor is."""

    def __init__(self, limiter: RateLimiter, visitor: str) -> None:
        self._limiter = limiter
        self._visitor = visitor

    @contextmanager
    def ai_request(self, account_id: int) -> Iterator[None]:
        """Use around the work of an AI endpoint.

        On entry: raise 429 if a limit is used up (nothing inside then runs). On exit:
        add the Gemini calls made inside the block to today's budget, also when the
        block failed, because failed calls still count against Google's quota.
        """
        try:
            self._limiter.allow_ai_request(self._visitor, account_id)
        except LimitReached as limit:
            raise too_many_requests(limit) from None

        with record_usage() as usage:
            try:
                yield
            finally:
                self._limiter.add_model_calls(usage.usage().model_calls)

    def light_request(self) -> None:
        """Raise 429 if this visitor sent too many light requests (login, tickets, the
        saved-invoice list)."""
        try:
            self._limiter.allow_light_request(self._visitor)
        except LimitReached as limit:
            raise too_many_requests(limit) from None


def get_request_limits(request: Request) -> RequestLimits:
    """FastAPI dependency: the limits for this request."""
    return RequestLimits(request.app.state.rate_limiter, visitor_key(request))
