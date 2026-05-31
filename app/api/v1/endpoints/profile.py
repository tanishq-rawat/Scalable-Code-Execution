import uuid
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends
from sqlalchemy import select, func, cast, Date
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.models.models import User, Submission, Problem
from app.common.enums import SubmissionStatus, Difficulty
from app.common.exceptions import AppException
from app.api.dependencies import get_current_user
from app.schemas.problem import UserProfileResponse, SubmissionHeatmapEntry

router = APIRouter()


@router.get("/profile/{user_id}", response_model=UserProfileResponse)
async def get_user_profile(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
):
    # Get user
    user = (await session.execute(
        select(User).where(User.id == user_id)
    )).scalar_one_or_none()
    if not user:
        raise AppException("User not found", status_code=404)

    # Total submissions
    total = (await session.execute(
        select(func.count()).select_from(Submission).where(Submission.user_id == user_id)
    )).scalar_one()

    # Accepted (COMPLETED) count - distinct problems
    accepted_q = (
        select(func.count(func.distinct(Submission.problem_id)))
        .where(
            Submission.user_id == user_id,
            Submission.status == SubmissionStatus.COMPLETED.value,
            Submission.problem_id.isnot(None),
        )
    )
    accepted_count = (await session.execute(accepted_q)).scalar_one()

    # Difficulty breakdown - distinct problems solved per difficulty
    difficulty_stats = {"EASY": 0, "MEDIUM": 0, "HARD": 0}
    diff_q = (
        select(Problem.difficulty, func.count(func.distinct(Submission.problem_id)))
        .join(Submission, Submission.problem_id == Problem.id)
        .where(
            Submission.user_id == user_id,
            Submission.status == SubmissionStatus.COMPLETED.value,
        )
        .group_by(Problem.difficulty)
    )
    diff_result = await session.execute(diff_q)
    for row in diff_result.all():
        difficulty_stats[row[0]] = row[1]

    # Recent submissions (last 20)
    recent_q = (
        select(Submission)
        .where(Submission.user_id == user_id)
        .order_by(Submission.created_at.desc())
        .limit(20)
    )
    recent_result = await session.execute(recent_q)
    recent_submissions = [
        {
            "id": str(s.id),
            "language": s.language_name,
            "status": s.status,
            "problem_id": str(s.problem_id) if s.problem_id else None,
            "created_at": s.created_at.isoformat(),
        }
        for s in recent_result.scalars().all()
    ]

    # Heatmap: submissions per day for the last 365 days
    one_year_ago = datetime.now(timezone.utc) - timedelta(days=365)
    heatmap_q = (
        select(
            cast(Submission.created_at, Date).label("day"),
            func.count().label("cnt"),
        )
        .where(
            Submission.user_id == user_id,
            Submission.created_at >= one_year_ago,
        )
        .group_by("day")
        .order_by("day")
    )
    heatmap_result = await session.execute(heatmap_q)
    heatmap = [
        SubmissionHeatmapEntry(date=str(row.day), count=row.cnt)
        for row in heatmap_result.all()
    ]

    return UserProfileResponse(
        id=user.id,
        display_name=user.display_name,
        picture_url=user.picture_url,
        created_at=user.created_at,
        total_submissions=total,
        accepted_count=accepted_count,
        easy_solved=difficulty_stats["EASY"],
        medium_solved=difficulty_stats["MEDIUM"],
        hard_solved=difficulty_stats["HARD"],
        recent_submissions=recent_submissions,
        heatmap=heatmap,
    )


@router.get("/profile", response_model=UserProfileResponse)
async def get_my_profile(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    """Shortcut: get the current user's profile."""
    from app.api.v1.endpoints.profile import get_user_profile
    return await get_user_profile(user.id, session)
