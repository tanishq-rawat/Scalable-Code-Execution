import uuid
import re
from datetime import datetime, timezone
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.models import Problem, Tag, TestCase, ProblemTag, Submission
from app.common.enums import SubmissionStatus


def _slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    return re.sub(r"-+", "-", text).strip("-")


class ProblemRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create(
        self,
        title: str,
        description_md: str,
        difficulty: str,
        constraints: str | None = None,
        image_url: str | None = None,
        created_by: uuid.UUID | None = None,
    ) -> Problem:
        slug = _slugify(title)
        # Ensure unique slug
        existing = await self.get_by_slug(slug)
        if existing:
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"

        problem = Problem(
            title=title,
            slug=slug,
            description_md=description_md,
            difficulty=difficulty,
            constraints=constraints,
            image_url=image_url,
            created_by=created_by,
        )
        self._session.add(problem)
        await self._session.flush()
        return problem

    async def get_by_id(self, problem_id: uuid.UUID) -> Problem | None:
        stmt = (
            select(Problem)
            .options(selectinload(Problem.tags), selectinload(Problem.test_cases))
            .where(Problem.id == problem_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Problem | None:
        stmt = (
            select(Problem)
            .options(selectinload(Problem.tags), selectinload(Problem.test_cases))
            .where(Problem.slug == slug)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_problems(
        self,
        page: int = 1,
        page_size: int = 20,
        difficulty: str | None = None,
        tag: str | None = None,
        active_only: bool = True,
    ) -> tuple[list[Problem], int]:
        stmt = select(Problem).options(selectinload(Problem.tags))
        count_stmt = select(func.count()).select_from(Problem)

        if active_only:
            stmt = stmt.where(Problem.is_active == True)
            count_stmt = count_stmt.where(Problem.is_active == True)
        if difficulty:
            stmt = stmt.where(Problem.difficulty == difficulty)
            count_stmt = count_stmt.where(Problem.difficulty == difficulty)
        if tag:
            stmt = stmt.join(Problem.tags).where(Tag.name == tag)
            count_stmt = count_stmt.join(Problem.tags).where(Tag.name == tag)

        total_result = await self._session.execute(count_stmt)
        total = total_result.scalar_one()

        stmt = stmt.order_by(Problem.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        result = await self._session.execute(stmt)
        problems = list(result.scalars().unique().all())

        return problems, total

    async def update(self, problem: Problem, **kwargs) -> Problem:
        for key, value in kwargs.items():
            if value is not None and hasattr(problem, key):
                setattr(problem, key, value)
        problem.updated_at = datetime.now(timezone.utc)
        await self._session.flush()
        return problem

    async def set_tags(self, problem: Problem, tag_names: list[str]) -> None:
        # Remove existing tags
        await self._session.execute(
            delete(ProblemTag).where(ProblemTag.problem_id == problem.id)
        )
        # Add new tags
        for name in tag_names:
            tag = await self._get_or_create_tag(name.strip().lower())
            self._session.add(ProblemTag(problem_id=problem.id, tag_id=tag.id))
        await self._session.flush()

    async def _get_or_create_tag(self, name: str) -> Tag:
        stmt = select(Tag).where(Tag.name == name)
        result = await self._session.execute(stmt)
        tag = result.scalar_one_or_none()
        if not tag:
            tag = Tag(name=name)
            self._session.add(tag)
            await self._session.flush()
        return tag

    async def add_test_cases(self, problem_id: uuid.UUID, test_cases: list[dict]) -> list[TestCase]:
        created = []
        for tc in test_cases:
            test_case = TestCase(
                problem_id=problem_id,
                input_data=tc["input_data"],
                expected_output=tc["expected_output"],
                is_sample=tc.get("is_sample", False),
                order=tc.get("order", 0),
            )
            self._session.add(test_case)
            created.append(test_case)
        await self._session.flush()
        return created

    async def get_all_tags(self) -> list[Tag]:
        stmt = select(Tag).order_by(Tag.name)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_submission_stats_for_problem(
        self, problem_id: uuid.UUID, user_id: uuid.UUID
    ) -> dict:
        stmt = (
            select(Submission.status, func.count())
            .where(Submission.problem_id == problem_id, Submission.user_id == user_id)
            .group_by(Submission.status)
        )
        result = await self._session.execute(stmt)
        return {row[0]: row[1] for row in result.all()}
