import uuid
import json
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.repositories import (
    SubmissionRepository,
    ExecutionResultRepository,
    DeadLetterRepository,
)
from app.storage.s3 import S3Storage
from app.cache.redis import RedisCache
from app.executors.factory import ExecutorFactory
from app.executors.sandbox import DockerSandbox
from app.schemas.schemas import ExecutionMessage
from app.models.models import TestCase, TestCaseResult
from app.common.enums import SubmissionStatus
from app.core.logging import get_logger

logger = get_logger(__name__)


class ExecutionService:
    """
    Handles the actual execution of code submissions.
    Used by the worker process.
    """

    def __init__(
        self,
        session: AsyncSession,
        s3: S3Storage,
        cache: RedisCache,
        sandbox: DockerSandbox,
    ):
        self._session = session
        self._submission_repo = SubmissionRepository(session)
        self._result_repo = ExecutionResultRepository(session)
        self._dlq_repo = DeadLetterRepository(session)
        self._s3 = s3
        self._cache = cache
        self._sandbox = sandbox

    async def execute_submission(self, message: ExecutionMessage) -> None:
        submission_id = uuid.UUID(message.submission_id)

        # Acquire worker lock to prevent duplicate processing
        lock_acquired = await self._cache.acquire_worker_lock(message.submission_id)
        if not lock_acquired:
            logger.warning(
                "submission_already_locked",
                submission_id=message.submission_id,
            )
            return

        try:
            # Update status to PROCESSING
            await self._submission_repo.update_status(
                submission_id,
                SubmissionStatus.PROCESSING,
                "Worker picked up submission",
            )
            await self._cache.set_submission_status(
                message.submission_id, SubmissionStatus.PROCESSING.value
            )
            await self._session.commit()

            # Download source code from S3
            logger.info(
                "downloading_source",
                submission_id=message.submission_id,
                s3_key=message.s3_source_key,
            )
            source_code = await self._s3.download_source_code(message.s3_source_key)

            # Get executor for the language
            executor = ExecutorFactory.create(message.language)

            # If problem_id is set, run against test cases
            if message.problem_id:
                await self._execute_with_test_cases(
                    message, submission_id, source_code, executor
                )
            else:
                # No problem — plain execution (original flow)
                await self._execute_plain(
                    message, submission_id, source_code, executor
                )

        except Exception as e:
            await self._session.rollback()
            logger.error(
                "execution_failed",
                submission_id=message.submission_id,
                error=str(e),
                retry_count=message.retry_count,
            )

            # Update status to FAILED
            try:
                await self._submission_repo.update_status(
                    submission_id,
                    SubmissionStatus.FAILED,
                    f"Execution failed: {str(e)}",
                )
                await self._submission_repo.increment_retry(submission_id)
                await self._cache.set_submission_status(
                    message.submission_id, SubmissionStatus.FAILED.value
                )
                await self._session.commit()
            except Exception as inner_e:
                logger.error(
                    "status_update_failed",
                    submission_id=message.submission_id,
                    error=str(inner_e),
                )

            # If max retries exceeded, push to DLQ
            if message.retry_count >= message.max_retries:
                try:
                    await self._dlq_repo.create(
                        message_body=message.model_dump_json(),
                        error_reason=str(e),
                        submission_id=submission_id,
                        retry_count=message.retry_count,
                    )
                    await self._session.commit()
                    logger.warning(
                        "submission_sent_to_dlq",
                        submission_id=message.submission_id,
                    )
                except Exception as dlq_e:
                    logger.error("dlq_write_failed", error=str(dlq_e))

            raise

        finally:
            await self._cache.release_worker_lock(message.submission_id)

    async def _execute_plain(self, message, submission_id, source_code, executor):
        """Original plain execution without test case validation."""
        output = self._sandbox.execute(
            source_code=source_code,
            executor=executor,
        )

        if output.timed_out:
            final_status = SubmissionStatus.TIMEOUT
        elif output.compilation_error:
            final_status = SubmissionStatus.COMPILATION_ERROR
        elif output.exit_code != 0:
            final_status = SubmissionStatus.RUNTIME_ERROR
        else:
            final_status = SubmissionStatus.COMPLETED

        await self._result_repo.create(
            submission_id=submission_id,
            stdout=output.stdout,
            stderr=output.stderr,
            exit_code=output.exit_code,
            execution_time_ms=output.execution_time_ms,
            memory_used_mb=output.memory_used_mb,
            error_message=output.stderr if final_status != SubmissionStatus.COMPLETED else None,
        )

        await self._submission_repo.update_status(
            submission_id, final_status,
            f"Execution completed with status {final_status.value}",
        )
        await self._cache.set_submission_status(
            message.submission_id, final_status.value
        )
        await self._cache.set_execution_result(
            message.submission_id,
            {
                "stdout": output.stdout,
                "stderr": output.stderr,
                "exit_code": output.exit_code,
                "execution_time_ms": output.execution_time_ms,
                "memory_used_mb": output.memory_used_mb,
                "error_message": output.stderr if final_status != SubmissionStatus.COMPLETED else None,
            },
        )
        await self._session.commit()

        logger.info(
            "execution_completed",
            submission_id=message.submission_id,
            status=final_status.value,
        )

    async def _execute_with_test_cases(self, message, submission_id, source_code, executor):
        """Run code against test cases and validate output."""
        problem_id = uuid.UUID(message.problem_id)

        # Fetch test cases based on mode
        if message.mode == "submit":
            # Submit: run against private (non-sample) test cases
            stmt = (
                select(TestCase)
                .where(TestCase.problem_id == problem_id, TestCase.is_sample == False)
                .order_by(TestCase.order)
            )
        else:
            # Run: run against public (sample) test cases
            stmt = (
                select(TestCase)
                .where(TestCase.problem_id == problem_id, TestCase.is_sample == True)
                .order_by(TestCase.order)
            )

        result = await self._session.execute(stmt)
        test_cases = list(result.scalars().all())

        if not test_cases:
            # Fallback: if no test cases for the mode, run against all
            stmt = (
                select(TestCase)
                .where(TestCase.problem_id == problem_id)
                .order_by(TestCase.order)
            )
            result = await self._session.execute(stmt)
            test_cases = list(result.scalars().all())

        all_passed = True
        total_time_ms = 0.0
        max_memory_mb = 0.0
        first_error = None

        for i, tc in enumerate(test_cases):
            logger.info(
                "executing_test_case",
                submission_id=message.submission_id,
                test_case=i + 1,
                total=len(test_cases),
            )

            output = self._sandbox.execute(
                source_code=source_code,
                executor=executor,
                stdin=tc.input_data,
            )

            total_time_ms += output.execution_time_ms or 0
            max_memory_mb = max(max_memory_mb, output.memory_used_mb or 0)

            # Determine if test case passed
            if output.timed_out or output.compilation_error or output.exit_code != 0:
                passed = False
                actual_output = output.stdout.rstrip() if output.stdout else ""
                stderr = output.stderr
                if not first_error:
                    if output.timed_out:
                        first_error = "TIMEOUT"
                    elif output.compilation_error:
                        first_error = "COMPILATION_ERROR"
                    else:
                        first_error = "RUNTIME_ERROR"
            else:
                actual_output = output.stdout.rstrip() if output.stdout else ""
                expected = tc.expected_output.rstrip()
                passed = actual_output == expected
                stderr = output.stderr

            if not passed:
                all_passed = False

            # Store test case result
            tcr = TestCaseResult(
                submission_id=submission_id,
                test_case_id=tc.id,
                passed=passed,
                actual_output=actual_output,
                expected_output=tc.expected_output,
                execution_time_ms=output.execution_time_ms,
                stderr=stderr,
                order=i,
            )
            self._session.add(tcr)

            # For compilation errors, no need to run further
            if output.compilation_error:
                break

        # Determine final status
        if first_error == "COMPILATION_ERROR":
            final_status = SubmissionStatus.COMPILATION_ERROR
        elif first_error == "TIMEOUT":
            final_status = SubmissionStatus.TIMEOUT
        elif all_passed:
            final_status = SubmissionStatus.ACCEPTED
        else:
            final_status = SubmissionStatus.WRONG_ANSWER

        # Store aggregate execution result
        await self._result_repo.create(
            submission_id=submission_id,
            stdout=f"{sum(1 for tc in test_cases if True)}/{len(test_cases)} test cases",
            stderr=None,
            exit_code=0 if all_passed else 1,
            execution_time_ms=round(total_time_ms, 2),
            memory_used_mb=round(max_memory_mb, 2),
            error_message=first_error,
        )

        await self._submission_repo.update_status(
            submission_id, final_status,
            f"Execution completed: {final_status.value}",
        )
        await self._cache.set_submission_status(
            message.submission_id, final_status.value
        )
        await self._session.commit()

        logger.info(
            "test_case_execution_completed",
            submission_id=message.submission_id,
            status=final_status.value,
            passed=sum(1 for _ in []),  # will be overridden below
            total=len(test_cases),
        )
