import json
import aioboto3
from app.core.config import get_settings
from app.core.logging import get_logger
from app.common.exceptions import QueueError
from app.schemas.schemas import ExecutionMessage

logger = get_logger(__name__)
settings = get_settings()


class SQSQueue:
    def __init__(self):
        self._session = aioboto3.Session(
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION,
        )
        self._endpoint_url = settings.AWS_ENDPOINT_URL
        self._queue_url: str | None = None
        self._dlq_url: str | None = None

    async def ensure_queues_exist(self) -> None:
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                # Create DLQ first
                dlq_response = await sqs.create_queue(
                    QueueName=settings.SQS_DLQ_NAME,
                )
                self._dlq_url = dlq_response["QueueUrl"]

                # Get DLQ ARN
                dlq_attrs = await sqs.get_queue_attributes(
                    QueueUrl=self._dlq_url,
                    AttributeNames=["QueueArn"],
                )
                dlq_arn = dlq_attrs["Attributes"]["QueueArn"]

                # Create main queue with redrive policy
                redrive_policy = json.dumps(
                    {
                        "deadLetterTargetArn": dlq_arn,
                        "maxReceiveCount": str(settings.SQS_MAX_RETRIES),
                    }
                )
                queue_response = await sqs.create_queue(
                    QueueName=settings.SQS_QUEUE_NAME,
                    Attributes={
                        "VisibilityTimeout": str(settings.SQS_VISIBILITY_TIMEOUT),
                        "RedrivePolicy": redrive_policy,
                    },
                )
                self._queue_url = queue_response["QueueUrl"]
                logger.info(
                    "sqs_queues_created",
                    queue_url=self._queue_url,
                    dlq_url=self._dlq_url,
                )
        except Exception as e:
            logger.error("sqs_queue_creation_failed", error=str(e))
            raise QueueError(f"Failed to create queues: {e}")

    async def _get_queue_url(self) -> str:
        if self._queue_url:
            return self._queue_url
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.get_queue_url(
                    QueueName=settings.SQS_QUEUE_NAME
                )
                self._queue_url = response["QueueUrl"]
                return self._queue_url
        except Exception as e:
            raise QueueError(f"Failed to get queue URL: {e}")

    async def _get_dlq_url(self) -> str:
        if self._dlq_url:
            return self._dlq_url
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.get_queue_url(QueueName=settings.SQS_DLQ_NAME)
                self._dlq_url = response["QueueUrl"]
                return self._dlq_url
        except Exception as e:
            raise QueueError(f"Failed to get DLQ URL: {e}")

    async def publish(self, message: ExecutionMessage) -> str:
        queue_url = await self._get_queue_url()
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.send_message(
                    QueueUrl=queue_url,
                    MessageBody=message.model_dump_json(),
                    MessageAttributes={
                        "language": {
                            "DataType": "String",
                            "StringValue": message.language,
                        },
                        "submission_id": {
                            "DataType": "String",
                            "StringValue": message.submission_id,
                        },
                    },
                )
                message_id = response["MessageId"]
                logger.info(
                    "sqs_message_published",
                    message_id=message_id,
                    submission_id=message.submission_id,
                )
                return message_id
        except Exception as e:
            logger.error("sqs_publish_failed", error=str(e))
            raise QueueError(f"Failed to publish message: {e}")

    async def receive(
        self,
        max_messages: int = 1,
        wait_time: int = 10,
    ) -> list[dict]:
        queue_url = await self._get_queue_url()
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.receive_message(
                    QueueUrl=queue_url,
                    MaxNumberOfMessages=max_messages,
                    WaitTimeSeconds=wait_time,
                    AttributeNames=["All"],
                    MessageAttributeNames=["All"],
                )
                return response.get("Messages", [])
        except Exception as e:
            logger.error("sqs_receive_failed", error=str(e))
            raise QueueError(f"Failed to receive messages: {e}")

    async def delete_message(self, receipt_handle: str) -> None:
        queue_url = await self._get_queue_url()
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                await sqs.delete_message(
                    QueueUrl=queue_url,
                    ReceiptHandle=receipt_handle,
                )
        except Exception as e:
            logger.error("sqs_delete_failed", error=str(e))
            raise QueueError(f"Failed to delete message: {e}")

    async def get_queue_depth(self) -> int:
        queue_url = await self._get_queue_url()
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.get_queue_attributes(
                    QueueUrl=queue_url,
                    AttributeNames=[
                        "ApproximateNumberOfMessages",
                    ],
                )
                return int(
                    response["Attributes"].get("ApproximateNumberOfMessages", 0)
                )
        except Exception:
            return 0

    async def get_dlq_depth(self) -> int:
        dlq_url = await self._get_dlq_url()
        try:
            async with self._session.client(
                "sqs", endpoint_url=self._endpoint_url
            ) as sqs:
                response = await sqs.get_queue_attributes(
                    QueueUrl=dlq_url,
                    AttributeNames=[
                        "ApproximateNumberOfMessages",
                    ],
                )
                return int(
                    response["Attributes"].get("ApproximateNumberOfMessages", 0)
                )
        except Exception:
            return 0

    async def health_check(self) -> bool:
        try:
            await self._get_queue_url()
            return True
        except Exception:
            return False
