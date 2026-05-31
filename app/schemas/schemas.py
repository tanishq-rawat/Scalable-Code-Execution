import uuid
from datetime import datetime
from pydantic import BaseModel, Field, field_validator
from app.common.enums import SubmissionStatus, SupportedLanguage, SubmissionMode


# ---- Request Schemas ----


class SubmissionCreate(BaseModel):
    language: SupportedLanguage
    source_code: str = Field(
        ...,
        min_length=1,
        max_length=65536,
        description="Source code to execute",
    )
    problem_id: uuid.UUID | None = None
    mode: SubmissionMode = SubmissionMode.RUN

    @field_validator("source_code")
    @classmethod
    def source_code_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Source code cannot be empty or whitespace only")
        return v


# ---- Response Schemas ----


class SubmissionResponse(BaseModel):
    id: uuid.UUID
    language: str
    status: SubmissionStatus
    mode: str = "run"
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ExecutionResultResponse(BaseModel):
    stdout: str | None = None
    stderr: str | None = None
    exit_code: int | None = None
    execution_time_ms: float | None = None
    memory_used_mb: float | None = None
    error_message: str | None = None

    model_config = {"from_attributes": True}


class TestCaseResultResponse(BaseModel):
    test_case_id: uuid.UUID
    passed: bool
    actual_output: str | None = None
    expected_output: str
    input_data: str | None = None  # only shown for public test cases
    execution_time_ms: float | None = None
    stderr: str | None = None
    order: int = 0

    model_config = {"from_attributes": True}


class SubmissionDetailResponse(BaseModel):
    id: uuid.UUID
    language: str
    status: SubmissionStatus
    mode: str = "run"
    retry_count: int
    created_at: datetime
    updated_at: datetime
    execution_result: ExecutionResultResponse | None = None
    test_case_results: list[TestCaseResultResponse] = []
    total_tests: int = 0
    passed_tests: int = 0

    model_config = {"from_attributes": True}


class SubmissionListResponse(BaseModel):
    submissions: list[SubmissionResponse]
    total: int
    page: int
    page_size: int


class HealthResponse(BaseModel):
    status: str
    version: str
    database: str
    redis: str
    s3: str
    sqs: str


class WorkerStatsResponse(BaseModel):
    active_workers: int
    queue_depth: int
    dlq_depth: int
    processing_count: int


class ErrorResponse(BaseModel):
    detail: str
    error_code: str | None = None


# ---- Queue Message Schema ----


class ExecutionMessage(BaseModel):
    submission_id: str
    language: str
    s3_source_key: str
    problem_id: str | None = None
    mode: str = "run"
    retry_count: int = 0
    max_retries: int = 3
