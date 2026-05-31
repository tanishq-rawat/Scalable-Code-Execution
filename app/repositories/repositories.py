import uuid
from datetime import datetime, timezone
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.models import (
    Submission,
    ExecutionResult,
    SubmissionEvent,
    Language,
    DeadLetterEvent,
    TestCaseResult,
)
from app.common.enums import SubmissionStatus


class SubmissionRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create(
        self,
        language_id: uuid.UUID,
        language_name: str,
        s3_source_key: str,
        source_code_size: int,
        max_retries: int = 3,
        user_id: uuid.UUID | None = None,
        problem_id: uuid.UUID | None = None,
        mode: str = "run",
    ) -> Submission:
        submission = Submission(
            language_id=language_id,
            language_name=language_name,
            s3_source_key=s3_source_key,
            source_code_size=source_code_size,
            status=SubmissionStatus.PENDING.value,
            max_retries=max_retries,
            user_id=user_id,
            problem_id=problem_id,
            mode=mode,
        )
        self._session.add(submission)
        await self._session.flush()
        return submission

    async def get_by_id(self, submission_id: uuid.UUID) -> Submission | None:
        stmt = (
            select(Submission)
            .options(
                selectinload(Submission.execution_result),
                selectinload(Submission.test_case_results),
            )
            .where(Submission.id == submission_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_submissions(
        self,
        page: int = 1,
        page_size: int = 20,
        status: SubmissionStatus | None = None,
        language: str | None = None,
    ) -> tuple[list[Submission], int]:
        stmt = select(Submission).order_by(Submission.created_at.desc())
        count_stmt = select(func.count()).select_from(Submission)

        if status:
            stmt = stmt.where(Submission.status == status.value)
            count_stmt = count_stmt.where(Submission.status == status.value)
        if language:
            stmt = stmt.where(Submission.language_name == language)
            count_stmt = count_stmt.where(Submission.language_name == language)

        # Count
        total_result = await self._session.execute(count_stmt)
        total = total_result.scalar_one()

        # Paginate
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await self._session.execute(stmt)
        submissions = list(result.scalars().all())

        return submissions, total

    async def update_status(
        self,
        submission_id: uuid.UUID,
        new_status: SubmissionStatus,
        message: str | None = None,
    ) -> Submission | None:
        submission = await self.get_by_id(submission_id)
        if not submission:
            return None

        old_status = submission.status
        submission.status = new_status.value
        submission.updated_at = datetime.now(timezone.utc)

        # Create event
        event = SubmissionEvent(
            submission_id=submission_id,
            from_status=old_status,
            to_status=new_status.value,
            message=message,
        )
        self._session.add(event)
        await self._session.flush()
        return submission

    async def increment_retry(self, submission_id: uuid.UUID) -> Submission | None:
        submission = await self.get_by_id(submission_id)
        if not submission:
            return None
        submission.retry_count += 1
        submission.updated_at = datetime.now(timezone.utc)
        await self._session.flush()
        return submission

    async def get_processing_count(self) -> int:
        stmt = (
            select(func.count())
            .select_from(Submission)
            .where(Submission.status == SubmissionStatus.PROCESSING.value)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one()


class ExecutionResultRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create(
        self,
        submission_id: uuid.UUID,
        stdout: str | None = None,
        stderr: str | None = None,
        exit_code: int | None = None,
        execution_time_ms: float | None = None,
        memory_used_mb: float | None = None,
        error_message: str | None = None,
    ) -> ExecutionResult:
        result = ExecutionResult(
            submission_id=submission_id,
            stdout=stdout,
            stderr=stderr,
            exit_code=exit_code,
            execution_time_ms=execution_time_ms,
            memory_used_mb=memory_used_mb,
            error_message=error_message,
        )
        self._session.add(result)
        await self._session.flush()
        return result

    async def get_by_submission_id(
        self, submission_id: uuid.UUID
    ) -> ExecutionResult | None:
        stmt = select(ExecutionResult).where(
            ExecutionResult.submission_id == submission_id
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()


class LanguageRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_by_name(self, name: str) -> Language | None:
        stmt = select(Language).where(Language.name == name, Language.is_active == True)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_all_active(self) -> list[Language]:
        stmt = select(Language).where(Language.is_active == True)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def upsert(
        self,
        name: str,
        display_name: str,
        extension: str,
        docker_image: str,
        run_command: str,
        compile_command: str | None = None,
    ) -> Language:
        existing = await self.get_by_name(name)
        if existing:
            existing.display_name = display_name
            existing.extension = extension
            existing.docker_image = docker_image
            existing.run_command = run_command
            existing.compile_command = compile_command
            await self._session.flush()
            return existing

        language = Language(
            name=name,
            display_name=display_name,
            extension=extension,
            docker_image=docker_image,
            run_command=run_command,
            compile_command=compile_command,
        )
        self._session.add(language)
        await self._session.flush()
        return language


class DeadLetterRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create(
        self,
        message_body: str,
        error_reason: str,
        submission_id: uuid.UUID | None = None,
        queue_message_id: str | None = None,
        retry_count: int = 0,
    ) -> DeadLetterEvent:
        event = DeadLetterEvent(
            submission_id=submission_id,
            queue_message_id=queue_message_id,
            message_body=message_body,
            error_reason=error_reason,
            retry_count=retry_count,
        )
        self._session.add(event)
        await self._session.flush()
        return event
