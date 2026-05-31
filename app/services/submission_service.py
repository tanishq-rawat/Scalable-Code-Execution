import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.repositories.repositories import (
    SubmissionRepository,
    ExecutionResultRepository,
    LanguageRepository,
)
from app.models.models import TestCase, TestCaseResult
from app.storage.s3 import S3Storage
from app.queue.sqs import SQSQueue
from app.cache.redis import RedisCache
from app.schemas.schemas import (
    SubmissionCreate,
    SubmissionDetailResponse,
    SubmissionListResponse,
    SubmissionResponse,
    ExecutionResultResponse,
    ExecutionMessage,
    TestCaseResultResponse,
)
from app.common.enums import SubmissionStatus
from app.common.exceptions import SubmissionNotFoundError, UnsupportedLanguageError
from app.executors.factory import ExecutorFactory
from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()


class SubmissionService:
    def __init__(
        self,
        session: AsyncSession,
        s3: S3Storage,
        queue: SQSQueue,
        cache: RedisCache,
    ):
        self._session = session
        self._submission_repo = SubmissionRepository(session)
        self._language_repo = LanguageRepository(session)
        self._result_repo = ExecutionResultRepository(session)
        self._s3 = s3
        self._queue = queue
        self._cache = cache

    async def create_submission(
        self, request: SubmissionCreate, user_id: uuid.UUID | None = None
    ) -> SubmissionResponse:
        # Validate language support
        language_name = request.language.value
        if language_name not in ExecutorFactory.supported_languages():
            raise UnsupportedLanguageError(language_name)

        # Get language record
        language = await self._language_repo.get_by_name(language_name)
        if not language:
            raise UnsupportedLanguageError(language_name)

        # Get executor for file extension
        executor = ExecutorFactory.create(language_name)
        extension = executor.get_file_extension()

        # Generate submission ID early for S3 path
        submission_id = uuid.uuid4()

        # Upload source code to S3
        s3_key = await self._s3.upload_source_code(
            submission_id=str(submission_id),
            source_code=request.source_code,
            extension=extension,
        )

        # Create submission record
        submission = await self._submission_repo.create(
            language_id=language.id,
            language_name=language_name,
            s3_source_key=s3_key,
            source_code_size=len(request.source_code.encode("utf-8")),
            max_retries=settings.SQS_MAX_RETRIES,
            user_id=user_id,
            problem_id=request.problem_id,
            mode=request.mode.value,
        )
        # Override the auto-generated ID with our pre-generated one
        submission.id = submission_id
        await self._session.commit()

        # Publish to SQS
        message = ExecutionMessage(
            submission_id=str(submission.id),
            language=language_name,
            s3_source_key=s3_key,
            problem_id=str(request.problem_id) if request.problem_id else None,
            mode=request.mode.value,
            retry_count=0,
            max_retries=settings.SQS_MAX_RETRIES,
        )
        await self._queue.publish(message)

        # Update status to QUEUED
        await self._submission_repo.update_status(
            submission.id, SubmissionStatus.QUEUED, "Published to execution queue"
        )

        # Cache status
        await self._cache.set_submission_status(
            str(submission.id), SubmissionStatus.QUEUED.value
        )

        logger.info(
            "submission_created",
            submission_id=str(submission.id),
            language=language_name,
        )

        return SubmissionResponse(
            id=submission.id,
            language=language_name,
            status=SubmissionStatus.QUEUED,
            mode=request.mode.value,
            created_at=submission.created_at,
            updated_at=submission.updated_at,
        )

    async def get_submission(
        self, submission_id: uuid.UUID
    ) -> SubmissionDetailResponse:
        # Check cache for result first
        cached_result = await self._cache.get_execution_result(str(submission_id))
        cached_status = await self._cache.get_submission_status(str(submission_id))

        # Get from DB
        submission = await self._submission_repo.get_by_id(submission_id)
        if not submission:
            raise SubmissionNotFoundError(str(submission_id))

        # Build execution result response
        exec_result = None
        if cached_result:
            exec_result = ExecutionResultResponse(**cached_result)
        elif submission.execution_result:
            exec_result = ExecutionResultResponse(
                stdout=submission.execution_result.stdout,
                stderr=submission.execution_result.stderr,
                exit_code=submission.execution_result.exit_code,
                execution_time_ms=submission.execution_result.execution_time_ms,
                memory_used_mb=submission.execution_result.memory_used_mb,
                error_message=submission.execution_result.error_message,
            )
            # Cache the result for future requests
            await self._cache.set_execution_result(
                str(submission_id), exec_result.model_dump()
            )

        status = cached_status or submission.status

        # Build test case results
        tc_results = []
        for tcr in submission.test_case_results:
            # For run mode, include input_data; for submit mode, hide it
            input_data = None
            if submission.mode == "run":
                # Fetch the test case to get input_data
                tc = await self._session.get(TestCase, tcr.test_case_id)
                input_data = tc.input_data if tc else None

            tc_results.append(TestCaseResultResponse(
                test_case_id=tcr.test_case_id,
                passed=tcr.passed,
                actual_output=tcr.actual_output,
                expected_output=tcr.expected_output if submission.mode == "run" else ("" if tcr.passed else "Hidden"),
                input_data=input_data,
                execution_time_ms=tcr.execution_time_ms,
                stderr=tcr.stderr,
                order=tcr.order,
            ))

        total_tests = len(tc_results)
        passed_tests = sum(1 for t in tc_results if t.passed)

        return SubmissionDetailResponse(
            id=submission.id,
            language=submission.language_name,
            status=SubmissionStatus(status),
            mode=submission.mode,
            retry_count=submission.retry_count,
            created_at=submission.created_at,
            updated_at=submission.updated_at,
            execution_result=exec_result,
            test_case_results=tc_results,
            total_tests=total_tests,
            passed_tests=passed_tests,
        )

    async def list_submissions(
        self,
        page: int = 1,
        page_size: int = 20,
        status: SubmissionStatus | None = None,
        language: str | None = None,
    ) -> SubmissionListResponse:
        page_size = min(page_size, 100)  # Cap page size
        submissions, total = await self._submission_repo.list_submissions(
            page=page,
            page_size=page_size,
            status=status,
            language=language,
        )

        return SubmissionListResponse(
            submissions=[
                SubmissionResponse(
                    id=s.id,
                    language=s.language_name,
                    status=SubmissionStatus(s.status),
                    created_at=s.created_at,
                    updated_at=s.updated_at,
                )
                for s in submissions
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
