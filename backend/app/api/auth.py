from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from pydantic import BaseModel, Field

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.models import AuditLog, LoginAttempt, User
from app.schemas.schemas import TokenResponse, UserOut

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300


def _check_rate_limit(db: Session, key: str) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=LOCKOUT_SECONDS)
    # Bounded cleanup of expired attempts
    db.query(LoginAttempt).filter(LoginAttempt.attempted_at < cutoff).delete()
    db.commit()
    recent_count = (
        db.query(LoginAttempt)
        .filter(LoginAttempt.rate_key == key, LoginAttempt.attempted_at >= cutoff)
        .count()
    )
    if recent_count >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
        )


def _record_failure(db: Session, key: str) -> None:
    db.add(LoginAttempt(rate_key=key))
    db.commit()


def _clear_failures(db: Session, key: str) -> None:
    db.query(LoginAttempt).filter(LoginAttempt.rate_key == key).delete()
    db.commit()


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{form_data.username}:{client_ip}"
    _check_rate_limit(db, rate_key)

    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        _record_failure(db, rate_key)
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

    _clear_failures(db, rate_key)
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


@router.get("/setup-status")
def setup_status(db: Session = Depends(get_db)):
    return {"initialized": db.query(User).count() > 0}


class SetupAdminRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=12, max_length=128)


@router.post("/setup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def first_run_setup(payload: SetupAdminRequest, db: Session = Depends(get_db)):
    if db.query(User).count() > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Setup already completed.",
        )
    admin = User(
        username=payload.username.strip(),
        email=payload.email.strip(),
        password_hash=get_password_hash(payload.password),
        role="administrator",
        is_active=True,
    )
    db.add(admin)
    db.flush()
    db.add(AuditLog(user_id=admin.id, action="ADMIN_SETUP", target=admin.username, details="One-time administrator setup completed"))
    db.commit()
    db.refresh(admin)
    return admin
