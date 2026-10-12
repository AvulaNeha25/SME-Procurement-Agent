from fastapi import APIRouter
from app.api.v1 import health, suppliers, conversations

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
api_router.include_router(suppliers.router, tags=["inventory"])
api_router.include_router(conversations.router, tags=["procurement"])

