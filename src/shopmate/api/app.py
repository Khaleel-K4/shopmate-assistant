"""The FastAPI application.

Run locally (from the repository root):
    uv run uvicorn shopmate.api.app:app --reload
Then open http://localhost:8000/docs for the Swagger UI.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from shopmate.api import auth, chat, health, orders, staff, staff_ask, tickets
from shopmate.config import get_settings
from shopmate.observability import flush_traces
from shopmate.rag.embeddings import get_embeddings
from shopmate.rate_limiter import RateLimiter, RateLimits


def create_app(
    load_models_on_startup: bool = True,
    rate_limits: RateLimits | None = None,
    *,
    public_dir: str | None = None,
) -> FastAPI:
    """Build the app.

    Tests pass load_models_on_startup=False to skip the model load, and may pass their
    own rate_limits; otherwise the limits come from the settings.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if load_models_on_startup:
            # Load the embedding model before the first request arrives; otherwise
            # the first customer waits several seconds for it.
            get_embeddings()
        yield
        # Langfuse sends traces in the background in batches: send the last batch
        # before the process stops (does nothing when tracing is off).
        flush_traces()

    app = FastAPI(
        title="ShopMate AI",
        description="Retail support and analytics in Arabic and English for a fictional store.",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=None if public_dir else "/openapi.json",
    )
    # One limiter per app, so its counts are shared by all requests (api/limits.py).
    if rate_limits is None:
        rate_limits = RateLimits.from_settings(get_settings())
    app.state.rate_limiter = RateLimiter(rate_limits)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI includes the rejected input, sometimes the entire login body.
        # Preserve useful field errors without reflecting passwords or messages.
        detail = [{key: error[key] for key in ("loc", "type", "msg")} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    for module in (health, auth, chat, orders, tickets, staff, staff_ask):
        app.include_router(module.router, prefix="/api" if public_dir else "")
    if public_dir:
        app.mount("/", StaticFiles(directory=public_dir, html=True), name="react")
    return app


def production() -> FastAPI:
    """Serve the built frontend and its same-origin API behind Caddy."""
    return create_app(public_dir="/app/public")


app = create_app()
