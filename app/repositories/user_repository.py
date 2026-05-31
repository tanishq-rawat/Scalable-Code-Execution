import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.models import User


class UserRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create(
        self,
        email: str,
        display_name: str,
        hashed_password: str | None = None,
        google_id: str | None = None,
        picture_url: str | None = None,
    ) -> User:
        user = User(
            email=email,
            display_name=display_name,
            hashed_password=hashed_password,
            google_id=google_id,
            picture_url=picture_url,
        )
        self._session.add(user)
        await self._session.flush()
        return user

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        stmt = select(User).where(User.id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_google_id(self, google_id: str) -> User | None:
        stmt = select(User).where(User.google_id == google_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_google_id(self, user: User, google_id: str, picture_url: str | None = None) -> User:
        user.google_id = google_id
        if picture_url:
            user.picture_url = picture_url
        await self._session.flush()
        return user
