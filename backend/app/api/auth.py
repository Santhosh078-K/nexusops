import time
from collections import defaultdict
from threading import Lock
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import create_access_token, verify_password
from app.models.models import AuditLog, User
from app.schemas.schemas import TokenResponse, UserOut

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300
_failed_attempts: Dict[str, List[float]] = defaultdict(list)
_lock = Lock()


def _check_rate_limit(key: str) -> None:
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failed_attempts[key] if now - t < LOCKOUT_SECONDS]
        _failed_attempts[key] = recent
        if len(recent) >= MAX_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please try again later.",
            )


def _record_failure(key: str) -> None:
    with _lock:
        _failed_attempts[key].append(time.monotonic())


def _clear_failures(key: str) -> None:
    with _lock:
        _failed_attempts.pop(key, None)


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{form_data.username}:{client_ip}"
    _check_rate_limit(rate_key)

    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        _record_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )

    _clear_failures(rate_key)
    token = create_access_token(subject=user.username, role=user.role)
    db.add(
        AuditLog(
            user_id=user.id,
            action="USER_LOGIN",
            target=user.username,
            details="User authenticated successfully",
        )
    )
    db.commit()
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserOut)
def read_current_user(current_user: User = Depends(get_current_user)):
    return current_user
