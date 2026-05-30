import asyncio
import json
import signal
from app.core.config import get_settings
from app.core.logging import setup_logging, get_logger
from app.database.session import async_session_factory
from app.storage.s3 import S3Storage
from app.queue.sqs import SQSQueue
from app.cache.redis import RedisCache
from app.executors.sandbox import DockerSandbox
from app.services.execution_service import ExecutionService
from app.schemas.schemas import ExecutionMessage

setup_logging()
logger = get_logger(__name__)
settings = get_settings()


class Worker:
    """
    Worker process that polls SQS for execution jobs.

    Designed for horizontal scaling:
    - Multiple workers can run concurrently
    - Redis locks prevent duplicate processing
    - Each worker independently polls and processes jobs

    Failure handling:
    - Worker crash: SQS visibility timeout expires, message becomes visible again
    - Docker failure: Caught and logged, submission marked FAILED
    - S3 download failure: Caught, retry incremented, re-queued via SQS retry
    - Compilation failure: Caught, submission marked COMPILATION_ERROR
    - Runtime exception: Caught, submission marked RUNTIME_ERROR
    - Timeout: Docker container killed, submission marked TIMEOUT
    - Queue visibility timeout expiry: Message re-delivered to another worker
    """

    def __init__(self):
        self._s3 = S3Storage()
        self._queue = SQSQueue()
        self._cache = RedisCache()
        self._sandbox = DockerSandbox()
        self._running = False

    async def start(self):
        logger.info("worker_starting")

        # Connect to Redis
        await self._cache.connect()

        # Register signal handlers for graceful shutdown
        self._running = True
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._shutdown)

        logger.info("worker_started", poll_interval=settings.WORKER_POLL_INTERVAL)

        while self._running:
            try:
                messages = await self._queue.receive(
                    max_messages=1,
                    wait_time=settings.WORKER_POLL_INTERVAL,
                )

                for msg in messages:
                    await self._process_message(msg)

            except Exception as e:
                logger.error("worker_poll_error", error=str(e))
                await asyncio.sleep(settings.WORKER_POLL_INTERVAL)

        await self._cleanup()

    async def _process_message(self, raw_message: dict):
        receipt_handle = raw_message["ReceiptHandle"]
        body = raw_message["Body"]

        try:
            message = ExecutionMessage.model_validate_json(body)
            logger.info(
                "processing_submission",
                submission_id=message.submission_id,
                language=message.language,
                retry_count=message.retry_count,
            )

            async with async_session_factory() as session:
                service = ExecutionService(
                    session=session,
                    s3=self._s3,
                    cache=self._cache,
                    sandbox=self._sandbox,
                )
                await service.execute_submission(message)

            # Delete message from queue after successful processing
            await self._queue.delete_message(receipt_handle)
            logger.info(
                "submission_processed",
                submission_id=message.submission_id,
            )

        except json.JSONDecodeError as e:
            logger.error("invalid_message_format", error=str(e), body=body[:200])
            # Delete malformed messages to prevent infinite retry
            await self._queue.delete_message(receipt_handle)

        except Exception as e:
            logger.error(
                "message_processing_failed",
                error=str(e),
                receipt_handle=receipt_handle[:20],
            )
            # Don't delete - let SQS retry via visibility timeout

    def _shutdown(self):
        logger.info("worker_shutdown_requested")
        self._running = False

    async def _cleanup(self):
        await self._cache.disconnect()
        logger.info("worker_stopped")


async def main():
    worker = Worker()
    await worker.start()


if __name__ == "__main__":
    asyncio.run(main())
