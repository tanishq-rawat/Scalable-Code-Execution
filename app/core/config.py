from pydantic_settings import BaseSettings
from pydantic import Field
from functools import lru_cache


class Settings(BaseSettings):
    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "code_execution"
    POSTGRES_USER: str = "codeexec"
    POSTGRES_PASSWORD: str = "codeexec_secret"

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379

    # AWS / Floci
    AWS_ACCESS_KEY_ID: str = "test"
    AWS_SECRET_ACCESS_KEY: str = "test"
    AWS_REGION: str = "us-east-1"
    AWS_ENDPOINT_URL: str = "http://localhost:4566"

    # S3
    S3_BUCKET: str = "code-execution-bucket"

    # SQS
    SQS_QUEUE_NAME: str = "execution-queue"
    SQS_DLQ_NAME: str = "execution-dlq"
    SQS_MAX_RETRIES: int = 3
    SQS_VISIBILITY_TIMEOUT: int = 120

    # Execution
    EXECUTION_TIMEOUT: int = 30
    MAX_MEMORY_MB: int = 256
    MAX_CPU_CORES: int = 1
    DOCKER_NETWORK_DISABLED: bool = True
    MAX_OUTPUT_SIZE_BYTES: int = 65536

    # Application
    APP_NAME: str = "Code Execution Platform"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    API_V1_PREFIX: str = "/api/v1"

    # Worker
    WORKER_POLL_INTERVAL: int = 1
    WORKER_MAX_CONCURRENT: int = 4

    # Auth / JWT
    JWT_SECRET_KEY: str = "change-me-to-a-random-secret-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def sync_database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
    }


@lru_cache()
def get_settings() -> Settings:
    return Settings()
