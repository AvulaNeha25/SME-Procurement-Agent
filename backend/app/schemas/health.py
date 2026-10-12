from datetime import datetime
from typing import Optional
from pydantic import BaseModel

class HealthResponse(BaseModel):
    status: str
    timestamp: datetime
    version: str = "1.0.0"

class DatabaseStatus(BaseModel):
    connected: bool
    database_name: Optional[str] = None
    error: Optional[str] = None

class ReadinessResponse(BaseModel):
    status: str
    database: DatabaseStatus
    timestamp: datetime
