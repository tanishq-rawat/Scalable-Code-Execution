from fastapi import APIRouter
from app.api.v1.endpoints import submissions, auth

router = APIRouter()
router.include_router(auth.router, tags=["auth"])
router.include_router(submissions.router, tags=["submissions"])
