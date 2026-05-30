from fastapi import APIRouter
from app.api.v1.endpoints import submissions

router = APIRouter()
router.include_router(submissions.router, tags=["submissions"])
