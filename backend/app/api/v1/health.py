import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.schemas.health import HealthResponse, ReadinessResponse, DatabaseStatus

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
def get_health():
    """Process liveness check. Does not access PostgreSQL."""
    return HealthResponse(
        status="healthy",
        timestamp=datetime.now(timezone.utc),
        version="1.0.0"
    )

@router.get("/ready", response_model=ReadinessResponse)
def get_readiness(response: Response, db: Session = Depends(get_db)):
    """Database readiness check. Executes SELECT 1 and returns sanitized status."""
    try:
        db.execute(text("SELECT 1"))
        response.status_code = status.HTTP_200_OK
        return ReadinessResponse(
            status="ready",
            database=DatabaseStatus(
                connected=True,
                database_name=settings.DB_NAME
            ),
            timestamp=datetime.now(timezone.utc)
        )
    except Exception as e:
        # Log details internally only; never expose credentials or raw exceptions to clients
        logger.error("Database readiness check failed: %s", e.__class__.__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="not_ready",
            database=DatabaseStatus(
                connected=False,
                error="Database service unavailable"
            ),
            timestamp=datetime.now(timezone.utc)
        )
