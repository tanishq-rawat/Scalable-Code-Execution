import json
from typing import Any
import redis.asyncio as redis
from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()

# TTL constants (seconds)
SUBMISSION_STATUS_TTL = 300  # 5 minutes
EXECUTION_RESULT_TTL = 3600  # 1 hour
WORKER_LOCK_TTL = 120  # 2 minutes

# Key prefixes
KEY_SUBMISSION_STATUS = "submission:status:{submission_id}"
KEY_EXECUTION_RESULT = "submission:result:{submission_id}"
KEY_WORKER_LOCK = "worker:lock:{submission_id}"


class RedisCache:
    def __init__(self):
        self._redis: redis.Redis | None = None

    async def connect(self) -> None:
        self._redis = redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        logger.info("redis_connected", url=settings.redis_url)

    async def disconnect(self) -> None:
        if self._redis:
            await self._redis.close()
            logger.info("redis_disconnected")

    @property
    def client(self) -> redis.Redis:
        if not self._redis:
            raise RuntimeError("Redis not connected. Call connect() first.")
        return self._redis

    # ---- Submission Status ----

    async def set_submission_status(
        self, submission_id: str, status: str
    ) -> None:
        key = KEY_SUBMISSION_STATUS.format(submission_id=submission_id)
        await self.client.set(key, status, ex=SUBMISSION_STATUS_TTL)

    async def get_submission_status(self, submission_id: str) -> str | None:
        key = KEY_SUBMISSION_STATUS.format(submission_id=submission_id)
        return await self.client.get(key)

    # ---- Execution Result ----

    async def set_execution_result(
        self, submission_id: str, result: dict[str, Any]
    ) -> None:
        key = KEY_EXECUTION_RESULT.format(submission_id=submission_id)
        await self.client.set(key, json.dumps(result), ex=EXECUTION_RESULT_TTL)

    async def get_execution_result(
        self, submission_id: str
    ) -> dict[str, Any] | None:
        key = KEY_EXECUTION_RESULT.format(submission_id=submission_id)
        data = await self.client.get(key)
        if data:
            return json.loads(data)
        return None

    # ---- Worker Lock ----

    async def acquire_worker_lock(self, submission_id: str) -> bool:
        key = KEY_WORKER_LOCK.format(submission_id=submission_id)
        acquired = await self.client.set(
            key, "locked", nx=True, ex=WORKER_LOCK_TTL
        )
        return bool(acquired)

    async def release_worker_lock(self, submission_id: str) -> None:
        key = KEY_WORKER_LOCK.format(submission_id=submission_id)
        await self.client.delete(key)

    # ---- Invalidation ----

    async def invalidate_submission(self, submission_id: str) -> None:
        keys = [
            KEY_SUBMISSION_STATUS.format(submission_id=submission_id),
            KEY_EXECUTION_RESULT.format(submission_id=submission_id),
        ]
        await self.client.delete(*keys)

    # ---- Health Check ----

    async def health_check(self) -> bool:
        try:
            await self.client.ping()
            return True
        except Exception:
            return False
