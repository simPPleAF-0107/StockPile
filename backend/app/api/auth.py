"""
StockPile — Auth API Router (Argon2id + HttpOnly Refresh Cookie + Bearer JWT)
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from backend.app.config import Environment, settings
from backend.app.core.dependencies import get_current_user
from backend.app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db

router = APIRouter(prefix="/auth", tags=["Authentication"])

REFRESH_COOKIE_NAME = "stockpile_refresh_token"
REFRESH_COOKIE_PATH = f"{settings.api_prefix}/auth"


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    """Store refresh token in an HttpOnly cookie scoped to auth endpoints."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == Environment.PRODUCTION),
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == Environment.PRODUCTION),
    )


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(
    body: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Email already registered")

    user = User(email=body.email, password_hash=hash_password(body.password))
    db.add(user)
    await db.flush()

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    if not user.is_active:
        raise HTTPException(403, "Account disabled")

    # Transparently upgrade legacy bcrypt or outdated Argon2 parameters on successful login
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
        await db.flush()

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


def _unauthorized_cleared_refresh(detail: str) -> JSONResponse:
    err_resp = JSONResponse(status_code=401, content={"detail": detail})
    _clear_refresh_cookie(err_resp)
    return err_resp


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    body: RefreshRequest | None = None,
    db: AsyncSession = Depends(get_db),
):
    raw_token = (
        body.refresh_token.strip()
        if body is not None and body.refresh_token
        else None
    ) or request.cookies.get(REFRESH_COOKIE_NAME)

    if not raw_token:
        return _unauthorized_cleared_refresh("Invalid refresh token")

    try:
        payload = decode_token(raw_token)
        if payload.get("type") != "refresh":
            return _unauthorized_cleared_refresh("Invalid token type")
        user_id = UUID(payload["sub"])
    except (JWTError, ValueError, KeyError):
        return _unauthorized_cleared_refresh("Invalid refresh token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        return _unauthorized_cleared_refresh("User not found")

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/logout")
async def logout(response: Response):
    """Clear the HttpOnly refresh cookie for the browser session."""
    _clear_refresh_cookie(response)
    return {"status": "logged_out"}


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(get_current_user)):
    return user
