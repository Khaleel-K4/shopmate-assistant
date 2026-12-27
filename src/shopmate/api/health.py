"""GET /health tells the container startup script that the API is responding."""

from fastapi import APIRouter

from shopmate.api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> HealthResponse:
    """Answer instantly without touching the DB or LLM, so it only says "process alive"."""
    return HealthResponse(status="ok")
