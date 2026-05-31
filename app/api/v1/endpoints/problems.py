import uuid
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.services.problem_service import ProblemService
from app.schemas.problem import (
    ProblemCreate,
    ProblemUpdate,
    ProblemDetailResponse,
    ProblemAdminDetailResponse,
    ProblemListResponse,
    TagResponse,
    TestCaseResponse,
    TestCaseAdd,
)
from app.api.dependencies import get_admin_user, get_optional_user
from app.models.models import User

router = APIRouter()


def _get_service(session: AsyncSession = Depends(get_db_session)) -> ProblemService:
    return ProblemService(session)


# ---- Public endpoints ----


@router.get("/problems", response_model=ProblemListResponse)
async def list_problems(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    difficulty: str | None = None,
    tag: str | None = None,
    service: ProblemService = Depends(_get_service),
    user: User | None = Depends(get_optional_user),
):
    return await service.list_problems(
        page=page, page_size=page_size, difficulty=difficulty, tag=tag,
        user_id=user.id if user else None,
    )


@router.get("/problems/tags", response_model=list[TagResponse])
async def list_tags(service: ProblemService = Depends(_get_service)):
    return await service.get_all_tags()


@router.get("/problems/{slug}", response_model=ProblemDetailResponse)
async def get_problem(
    slug: str,
    service: ProblemService = Depends(_get_service),
):
    return await service.get_problem(slug)


# ---- Admin endpoints ----


@router.post("/admin/problems", response_model=ProblemDetailResponse, status_code=201)
async def create_problem(
    request: ProblemCreate,
    admin: User = Depends(get_admin_user),
    service: ProblemService = Depends(_get_service),
):
    return await service.create_problem(request, admin_id=admin.id)


@router.put("/admin/problems/{problem_id}", response_model=ProblemDetailResponse)
async def update_problem(
    problem_id: uuid.UUID,
    request: ProblemUpdate,
    admin: User = Depends(get_admin_user),
    service: ProblemService = Depends(_get_service),
):
    return await service.update_problem(problem_id, request)


@router.get("/admin/problems/{problem_id}", response_model=ProblemAdminDetailResponse)
async def get_problem_admin(
    problem_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    service: ProblemService = Depends(_get_service),
):
    return await service.get_problem_admin(problem_id)


@router.post("/admin/problems/{problem_id}/testcases", response_model=list[TestCaseResponse])
async def add_test_cases(
    problem_id: uuid.UUID,
    request: TestCaseAdd,
    admin: User = Depends(get_admin_user),
    service: ProblemService = Depends(_get_service),
):
    return await service.add_test_cases(problem_id, request)


@router.get("/admin/problems", response_model=ProblemListResponse)
async def list_problems_admin(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    difficulty: str | None = None,
    tag: str | None = None,
    admin: User = Depends(get_admin_user),
    service: ProblemService = Depends(_get_service),
):
    return await service.list_problems(
        page=page, page_size=page_size, difficulty=difficulty, tag=tag, active_only=False
    )
