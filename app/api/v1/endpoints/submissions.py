import uuid
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db_session
from app.storage.s3 import S3Storage
from app.queue.sqs import SQSQueue
from app.cache.redis import RedisCache
from app.services.submission_service import SubmissionService
from app.schemas.schemas import (
    SubmissionCreate,
    SubmissionResponse,
    SubmissionDetailResponse,
    SubmissionListResponse,
    HealthResponse,
    WorkerStatsResponse,
)
from app.common.enums import SubmissionStatus
from app.api.dependencies import get_optional_user
from app.models.models import User

router = APIRouter()

# Singletons - initialized at startup
_s3: S3Storage | None = None
_queue: SQSQueue | None = None
_cache: RedisCache | None = None


def init_dependencies(s3: S3Storage, queue: SQSQueue, cache: RedisCache):
    global _s3, _queue, _cache
    _s3 = s3
    _queue = queue
    _cache = cache


def get_submission_service(
    session: AsyncSession = Depends(get_db_session),
) -> SubmissionService:
    return SubmissionService(session=session, s3=_s3, queue=_queue, cache=_cache)


@router.post("/submissions", response_model=SubmissionResponse, status_code=201)
async def create_submission(
    request: SubmissionCreate,
    service: SubmissionService = Depends(get_submission_service),
    user: User | None = Depends(get_optional_user),
):
    """Submit source code for execution."""
    return await service.create_submission(request, user_id=user.id if user else None)


@router.get("/submissions/{submission_id}", response_model=SubmissionDetailResponse)
async def get_submission(
    submission_id: uuid.UUID,
    service: SubmissionService = Depends(get_submission_service),
):
    """Get submission details and execution result."""
    return await service.get_submission(submission_id)


@router.get("/submissions", response_model=SubmissionListResponse)
async def list_submissions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: SubmissionStatus | None = None,
    language: str | None = None,
    service: SubmissionService = Depends(get_submission_service),
):
    """List submissions with pagination and optional filters."""
    return await service.list_submissions(
        page=page, page_size=page_size, status=status, language=language
    )


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """Comprehensive health check for all services."""
    db_ok = True  # If we get here, DB is reachable
    redis_ok = await _cache.health_check() if _cache else False
    s3_ok = await _s3.health_check() if _s3 else False
    sqs_ok = await _queue.health_check() if _queue else False

    return HealthResponse(
        status="healthy" if all([db_ok, redis_ok, s3_ok, sqs_ok]) else "degraded",
        version="1.0.0",
        database="connected" if db_ok else "disconnected",
        redis="connected" if redis_ok else "disconnected",
        s3="connected" if s3_ok else "disconnected",
        sqs="connected" if sqs_ok else "disconnected",
    )


@router.get("/workers/stats", response_model=WorkerStatsResponse)
async def worker_stats(
    session: AsyncSession = Depends(get_db_session),
):
    """Get worker and queue statistics."""
    from app.repositories.repositories import SubmissionRepository

    sub_repo = SubmissionRepository(session)
    processing_count = await sub_repo.get_processing_count()

    queue_depth = await _queue.get_queue_depth() if _queue else 0
    dlq_depth = await _queue.get_dlq_depth() if _queue else 0

    return WorkerStatsResponse(
        active_workers=0,  # Updated by worker heartbeat in production
        queue_depth=queue_depth,
        dlq_depth=dlq_depth,
        processing_count=processing_count,
    )
