from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.services.auth_service import AuthService
from app.schemas.auth import (
    SignupRequest,
    LoginRequest,
    GoogleAuthRequest,
    RefreshTokenRequest,
    AuthResponse,
    TokenResponse,
    UserResponse,
)
from app.api.dependencies import get_current_user
from app.models.models import User

router = APIRouter()


def _get_auth_service(session: AsyncSession = Depends(get_db_session)) -> AuthService:
    return AuthService(session)


@router.post("/auth/signup", response_model=AuthResponse, status_code=201)
async def signup(
    request: SignupRequest,
    service: AuthService = Depends(_get_auth_service),
):
    """Register a new user with email and password."""
    return await service.signup(request)


@router.post("/auth/login", response_model=AuthResponse)
async def login(
    request: LoginRequest,
    service: AuthService = Depends(_get_auth_service),
):
    """Login with email and password."""
    return await service.login(request)


@router.post("/auth/google", response_model=AuthResponse)
async def google_auth(
    request: GoogleAuthRequest,
    service: AuthService = Depends(_get_auth_service),
):
    """Login or register with Google OAuth."""
    return await service.google_auth(request)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh_token(
    request: RefreshTokenRequest,
    service: AuthService = Depends(_get_auth_service),
):
    """Get new access token using refresh token."""
    return await service.refresh(request)


@router.get("/auth/me", response_model=UserResponse)
async def get_me(
    user: User = Depends(get_current_user),
):
    """Get current authenticated user profile."""
    return UserResponse.model_validate(user)
