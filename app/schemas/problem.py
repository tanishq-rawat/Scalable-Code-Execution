import uuid
from datetime import datetime
from pydantic import BaseModel, Field
from app.common.enums import Difficulty


# ---- Request Schemas ----


class TestCaseCreate(BaseModel):
    input_data: str
    expected_output: str
    is_sample: bool = False
    order: int = 0


class ProblemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    description_md: str = Field(..., min_length=1)
    constraints: str | None = None
    difficulty: Difficulty = Difficulty.MEDIUM
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    test_cases: list[TestCaseCreate] = Field(..., min_length=1)


class ProblemUpdate(BaseModel):
    title: str | None = None
    description_md: str | None = None
    constraints: str | None = None
    difficulty: Difficulty | None = None
    image_url: str | None = None
    tags: list[str] | None = None
    is_active: bool | None = None


class TestCaseAdd(BaseModel):
    test_cases: list[TestCaseCreate] = Field(..., min_length=1)


# ---- Response Schemas ----


class TagResponse(BaseModel):
    id: uuid.UUID
    name: str

    model_config = {"from_attributes": True}


class TestCaseResponse(BaseModel):
    id: uuid.UUID
    input_data: str
    expected_output: str
    is_sample: bool
    order: int

    model_config = {"from_attributes": True}


class ProblemListItem(BaseModel):
    id: uuid.UUID
    title: str
    slug: str
    difficulty: Difficulty
    tags: list[TagResponse]
    is_active: bool
    created_at: datetime
    user_status: str | None = None  # "solved", "attempted", or None

    model_config = {"from_attributes": True}


class ProblemDetailResponse(BaseModel):
    id: uuid.UUID
    title: str
    slug: str
    description_md: str
    constraints: str | None
    difficulty: Difficulty
    image_url: str | None
    tags: list[TagResponse]
    sample_test_cases: list[TestCaseResponse]
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProblemAdminDetailResponse(ProblemDetailResponse):
    """Admin view includes all test cases."""
    all_test_cases: list[TestCaseResponse]


class ProblemListResponse(BaseModel):
    problems: list[ProblemListItem]
    total: int
    page: int
    page_size: int


# ---- User Profile Schemas ----


class SubmissionHeatmapEntry(BaseModel):
    date: str  # YYYY-MM-DD
    count: int


class UserProfileResponse(BaseModel):
    id: uuid.UUID
    display_name: str
    picture_url: str | None
    created_at: datetime
    total_submissions: int
    accepted_count: int
    easy_solved: int
    medium_solved: int
    hard_solved: int
    recent_submissions: list  # simplified submission list
    heatmap: list[SubmissionHeatmapEntry]

    model_config = {"from_attributes": True}
