import uuid
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.problem_repository import ProblemRepository
from app.models.models import Submission
from app.schemas.problem import (
    ProblemCreate,
    ProblemUpdate,
    ProblemDetailResponse,
    ProblemAdminDetailResponse,
    ProblemListResponse,
    ProblemListItem,
    TagResponse,
    TestCaseResponse,
    TestCaseAdd,
)
from app.common.enums import Difficulty, SubmissionStatus
from app.common.exceptions import AppException
from app.core.logging import get_logger

logger = get_logger(__name__)


class ProblemService:
    def __init__(self, session: AsyncSession):
        self._session = session
        self._repo = ProblemRepository(session)

    async def create_problem(
        self, request: ProblemCreate, admin_id: uuid.UUID
    ) -> ProblemDetailResponse:
        problem = await self._repo.create(
            title=request.title,
            description_md=request.description_md,
            difficulty=request.difficulty.value,
            constraints=request.constraints,
            image_url=request.image_url,
            created_by=admin_id,
        )

        # Set tags
        if request.tags:
            await self._repo.set_tags(problem, request.tags)

        # Add test cases
        await self._repo.add_test_cases(
            problem.id,
            [tc.model_dump() for tc in request.test_cases],
        )

        await self._session.commit()

        # Reload to get relationships
        problem = await self._repo.get_by_id(problem.id)
        logger.info("problem_created", problem_id=str(problem.id), title=problem.title)
        return self._to_detail_response(problem)

    async def get_problem(self, slug: str) -> ProblemDetailResponse:
        problem = await self._repo.get_by_slug(slug)
        if not problem or not problem.is_active:
            raise AppException("Problem not found", status_code=404)
        return self._to_detail_response(problem)

    async def get_problem_admin(self, problem_id: uuid.UUID) -> ProblemAdminDetailResponse:
        problem = await self._repo.get_by_id(problem_id)
        if not problem:
            raise AppException("Problem not found", status_code=404)
        return self._to_admin_detail_response(problem)

    async def list_problems(
        self,
        page: int = 1,
        page_size: int = 20,
        difficulty: str | None = None,
        tag: str | None = None,
        active_only: bool = True,
        user_id: uuid.UUID | None = None,
    ) -> ProblemListResponse:
        problems, total = await self._repo.list_problems(
            page=page, page_size=min(page_size, 100),
            difficulty=difficulty, tag=tag, active_only=active_only,
        )

        # Compute user status per problem if user is logged in
        user_statuses: dict[uuid.UUID, str] = {}
        if user_id and problems:
            problem_ids = [p.id for p in problems]
            # Find all submit-mode submissions by this user for these problems
            stmt = (
                select(Submission.problem_id, Submission.status)
                .where(
                    Submission.user_id == user_id,
                    Submission.problem_id.in_(problem_ids),
                    Submission.mode == "submit",
                )
            )
            result = await self._session.execute(stmt)
            for pid, sub_status in result.all():
                if sub_status == SubmissionStatus.ACCEPTED.value:
                    user_statuses[pid] = "solved"
                elif pid not in user_statuses or user_statuses[pid] != "solved":
                    user_statuses[pid] = "attempted"

        return ProblemListResponse(
            problems=[
                ProblemListItem(
                    id=p.id,
                    title=p.title,
                    slug=p.slug,
                    difficulty=Difficulty(p.difficulty),
                    tags=[TagResponse.model_validate(t) for t in p.tags],
                    is_active=p.is_active,
                    created_at=p.created_at,
                    user_status=user_statuses.get(p.id),
                )
                for p in problems
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def update_problem(
        self, problem_id: uuid.UUID, request: ProblemUpdate
    ) -> ProblemDetailResponse:
        problem = await self._repo.get_by_id(problem_id)
        if not problem:
            raise AppException("Problem not found", status_code=404)

        update_data = request.model_dump(exclude_none=True, exclude={"tags"})
        if "difficulty" in update_data:
            update_data["difficulty"] = update_data["difficulty"].value

        if update_data:
            await self._repo.update(problem, **update_data)

        if request.tags is not None:
            await self._repo.set_tags(problem, request.tags)

        await self._session.commit()
        problem = await self._repo.get_by_id(problem_id)
        return self._to_detail_response(problem)

    async def add_test_cases(
        self, problem_id: uuid.UUID, request: TestCaseAdd
    ) -> list[TestCaseResponse]:
        problem = await self._repo.get_by_id(problem_id)
        if not problem:
            raise AppException("Problem not found", status_code=404)

        created = await self._repo.add_test_cases(
            problem_id, [tc.model_dump() for tc in request.test_cases]
        )
        await self._session.commit()
        return [TestCaseResponse.model_validate(tc) for tc in created]

    async def get_all_tags(self) -> list[TagResponse]:
        tags = await self._repo.get_all_tags()
        return [TagResponse.model_validate(t) for t in tags]

    def _to_detail_response(self, problem) -> ProblemDetailResponse:
        return ProblemDetailResponse(
            id=problem.id,
            title=problem.title,
            slug=problem.slug,
            description_md=problem.description_md,
            constraints=problem.constraints,
            difficulty=Difficulty(problem.difficulty),
            image_url=problem.image_url,
            tags=[TagResponse.model_validate(t) for t in problem.tags],
            sample_test_cases=[
                TestCaseResponse.model_validate(tc)
                for tc in problem.test_cases if tc.is_sample
            ],
            is_active=problem.is_active,
            created_at=problem.created_at,
            updated_at=problem.updated_at,
        )

    def _to_admin_detail_response(self, problem) -> ProblemAdminDetailResponse:
        return ProblemAdminDetailResponse(
            id=problem.id,
            title=problem.title,
            slug=problem.slug,
            description_md=problem.description_md,
            constraints=problem.constraints,
            difficulty=Difficulty(problem.difficulty),
            image_url=problem.image_url,
            tags=[TagResponse.model_validate(t) for t in problem.tags],
            sample_test_cases=[
                TestCaseResponse.model_validate(tc)
                for tc in problem.test_cases if tc.is_sample
            ],
            all_test_cases=[
                TestCaseResponse.model_validate(tc)
                for tc in problem.test_cases
            ],
            is_active=problem.is_active,
            created_at=problem.created_at,
            updated_at=problem.updated_at,
        )
