from fastapi import APIRouter
from app.api.v1.endpoints import submissions, auth, problems, profile

router = APIRouter()
router.include_router(auth.router, tags=["auth"])
router.include_router(problems.router, tags=["problems"])
router.include_router(profile.router, tags=["profile"])
router.include_router(submissions.router, tags=["submissions"])
