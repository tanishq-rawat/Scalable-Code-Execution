from datetime import datetime, timezone
import aioboto3
from app.core.config import get_settings
from app.core.logging import get_logger
from app.common.exceptions import StorageError

logger = get_logger(__name__)
settings = get_settings()


class S3Storage:
    def __init__(self):
        self._session = aioboto3.Session(
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION,
        )
        self._bucket = settings.S3_BUCKET
        self._endpoint_url = settings.AWS_ENDPOINT_URL

    def _generate_key(self, submission_id: str, extension: str) -> str:
        now = datetime.now(timezone.utc)
        return (
            f"submissions/{now.year}/{now.month:02d}/"
            f"{submission_id}/source_code{extension}"
        )

    async def upload_source_code(
        self, submission_id: str, source_code: str, extension: str
    ) -> str:
        key = self._generate_key(submission_id, extension)
        try:
            async with self._session.client(
                "s3", endpoint_url=self._endpoint_url
            ) as s3:
                await s3.put_object(
                    Bucket=self._bucket,
                    Key=key,
                    Body=source_code.encode("utf-8"),
                    ContentType="text/plain",
                )
            logger.info("uploaded_source_code", key=key, submission_id=submission_id)
            return key
        except Exception as e:
            logger.error("s3_upload_failed", error=str(e), key=key)
            raise StorageError(f"Failed to upload source code: {e}")

    async def download_source_code(self, key: str) -> str:
        try:
            async with self._session.client(
                "s3", endpoint_url=self._endpoint_url
            ) as s3:
                response = await s3.get_object(Bucket=self._bucket, Key=key)
                body = await response["Body"].read()
                return body.decode("utf-8")
        except Exception as e:
            logger.error("s3_download_failed", error=str(e), key=key)
            raise StorageError(f"Failed to download source code: {e}")

    async def ensure_bucket_exists(self) -> None:
        try:
            async with self._session.client(
                "s3", endpoint_url=self._endpoint_url
            ) as s3:
                try:
                    await s3.head_bucket(Bucket=self._bucket)
                except Exception:
                    await s3.create_bucket(Bucket=self._bucket)
                    logger.info("s3_bucket_created", bucket=self._bucket)
        except Exception as e:
            logger.error("s3_bucket_check_failed", error=str(e))
            raise StorageError(f"Failed to ensure bucket exists: {e}")

    async def health_check(self) -> bool:
        try:
            async with self._session.client(
                "s3", endpoint_url=self._endpoint_url
            ) as s3:
                await s3.head_bucket(Bucket=self._bucket)
                return True
        except Exception:
            return False
