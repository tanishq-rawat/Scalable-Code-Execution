import uuid
import json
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

            # Execute in sandbox
            logger.info(
                "executing_code",
                submission_id=message.submission_id,
                language=message.language,
            )
            output = self._sandbox.execute(
                source_code=source_code,
                executor=executor,
            )

            # Determine final status
            if output.timed_out:
                final_status = SubmissionStatus.TIMEOUT
            elif output.compilation_error:
                final_status = SubmissionStatus.COMPILATION_ERROR
            elif output.exit_code != 0:
                final_status = SubmissionStatus.RUNTIME_ERROR
            else:
                final_status = SubmissionStatus.COMPLETED

            # Store execution result
            exec_result = await self._result_repo.create(
                submission_id=submission_id,
                stdout=output.stdout,
                stderr=output.stderr,
                exit_code=output.exit_code,
                execution_time_ms=output.execution_time_ms,
                memory_used_mb=output.memory_used_mb,
                error_message=output.stderr if final_status != SubmissionStatus.COMPLETED else None,
            )

            # Update submission status
            await self._submission_repo.update_status(
                submission_id,
                final_status,
                f"Execution completed with status {final_status.value}",
            )

            # Update cache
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
                    "error_message": output.stderr
                    if final_status != SubmissionStatus.COMPLETED
                    else None,
                },
            )

            await self._session.commit()

            logger.info(
                "execution_completed",
                submission_id=message.submission_id,
                status=final_status.value,
                exit_code=output.exit_code,
                execution_time_ms=output.execution_time_ms,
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
