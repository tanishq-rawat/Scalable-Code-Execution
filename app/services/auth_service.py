import uuid
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.common.exceptions import AppException
from app.models.models import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    AuthResponse,
    TokenResponse,
    UserResponse,
    SignupRequest,
    LoginRequest,
    GoogleAuthRequest,
    RefreshTokenRequest,
)

logger = get_logger(__name__)
settings = get_settings()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

GOOGLE_TOKEN_INFO_URL = "https://oauth2.googleapis.com/tokeninfo"


def _hash_password(password: str) -> str:
    return pwd_context.hash(password)


def _verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def _create_token(user_id: str, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_tokens(user_id: str) -> TokenResponse:
    access_exp = timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    refresh_exp = timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)

    return TokenResponse(
        access_token=_create_token(user_id, "access", access_exp),
        refresh_token=_create_token(user_id, "refresh", refresh_exp),
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        if payload.get("type") != "access":
            raise AppException("Invalid token type", status_code=401)
        return payload
    except jwt.ExpiredSignatureError:
        raise AppException("Token has expired", status_code=401)
    except jwt.InvalidTokenError:
        raise AppException("Invalid token", status_code=401)


def decode_refresh_token(token: str) -> dict:
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        if payload.get("type") != "refresh":
            raise AppException("Invalid token type", status_code=401)
        return payload
    except jwt.ExpiredSignatureError:
        raise AppException("Refresh token has expired", status_code=401)
    except jwt.InvalidTokenError:
        raise AppException("Invalid refresh token", status_code=401)


class AuthService:
    def __init__(self, session: AsyncSession):
        self._session = session
        self._user_repo = UserRepository(session)

    async def signup(self, request: SignupRequest) -> AuthResponse:
        existing = await self._user_repo.get_by_email(request.email)
        if existing:
            raise AppException("Email already registered", status_code=409)

        hashed = _hash_password(request.password)
        user = await self._user_repo.create(
            email=request.email,
            display_name=request.display_name,
            hashed_password=hashed,
        )
        await self._session.commit()

        tokens = create_tokens(str(user.id))
        logger.info("user_signup", user_id=str(user.id), method="email")

        return AuthResponse(
            user=UserResponse.model_validate(user),
            tokens=tokens,
        )

    async def login(self, request: LoginRequest) -> AuthResponse:
        user = await self._user_repo.get_by_email(request.email)
        if not user or not user.hashed_password:
            raise AppException("Invalid email or password", status_code=401)

        if not _verify_password(request.password, user.hashed_password):
            raise AppException("Invalid email or password", status_code=401)

        if not user.is_active:
            raise AppException("Account is disabled", status_code=403)

        tokens = create_tokens(str(user.id))
        logger.info("user_login", user_id=str(user.id), method="email")

        return AuthResponse(
            user=UserResponse.model_validate(user),
            tokens=tokens,
        )

    async def google_auth(self, request: GoogleAuthRequest) -> AuthResponse:
        """Verify Google ID token and create/login user."""
        google_data = await self._verify_google_token(request.credential)

        google_id = google_data["sub"]
        email = google_data["email"]
        name = google_data.get("name", email.split("@")[0])
        picture = google_data.get("picture")

        # Check if user exists by google_id
        user = await self._user_repo.get_by_google_id(google_id)

        if not user:
            # Check if email exists (link accounts)
            user = await self._user_repo.get_by_email(email)
            if user:
                await self._user_repo.update_google_id(user, google_id, picture)
            else:
                user = await self._user_repo.create(
                    email=email,
                    display_name=name,
                    google_id=google_id,
                    picture_url=picture,
                )

        await self._session.commit()

        tokens = create_tokens(str(user.id))
        logger.info("user_google_auth", user_id=str(user.id))

        return AuthResponse(
            user=UserResponse.model_validate(user),
            tokens=tokens,
        )

    async def refresh(self, request: RefreshTokenRequest) -> TokenResponse:
        payload = decode_refresh_token(request.refresh_token)
        user_id = payload["sub"]

        user = await self._user_repo.get_by_id(uuid.UUID(user_id))
        if not user or not user.is_active:
            raise AppException("User not found or disabled", status_code=401)

        return create_tokens(str(user.id))

    async def get_current_user(self, user_id: uuid.UUID) -> User:
        user = await self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise AppException("User not found or disabled", status_code=401)
        return user

    async def _verify_google_token(self, id_token: str) -> dict:
        """Verify Google ID token via Google's tokeninfo endpoint."""
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    GOOGLE_TOKEN_INFO_URL,
                    params={"id_token": id_token},
                    timeout=10.0,
                )

            if resp.status_code != 200:
                raise AppException("Invalid Google token", status_code=401)

            data = resp.json()

            # Verify the token is for our app
            if data.get("aud") != settings.GOOGLE_CLIENT_ID:
                raise AppException("Google token audience mismatch", status_code=401)

            if data.get("email_verified") != "true":
                raise AppException("Google email not verified", status_code=401)

            return data

        except httpx.RequestError as e:
            logger.error("google_token_verify_failed", error=str(e))
            raise AppException("Failed to verify Google token", status_code=502)
