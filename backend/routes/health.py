from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Return a lightweight readiness check without handling conversation data."""
    return {"status": "healthy", "service": "Together Backend"}
