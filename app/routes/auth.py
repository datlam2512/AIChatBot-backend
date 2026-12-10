
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import jwt
from jwt.exceptions import InvalidTokenError
from app.services.security import SECRET_KEY, ALGORITHM
from app.database import get_db
from app.models import User
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserResponse,
    VerifyResetTokenRequest,
    VerifyResetTokenResponse,
)
from app.services.email_service import EmailSendError, send_email
from app.services.rate_limiter import enforce, limit_by_ip
from app.services.password_reset_service import (
    build_reset_email,
    create_reset_token,
    get_token_expiry,
    reset_password as reset_password_with_token,
)
from app.services.security import (
    as_utc,
    create_access_token,
    hash_password,
    verify_password,
)
from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials,
)
bearer_scheme = HTTPBearer(
    scheme_name="JWT Authentication",
    bearerFormat="JWT",
)



def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    ),
    db: Session = Depends(get_db),
) -> User:

    token = credentials.credentials

    credentials_exception = HTTPException(
        status_code=401,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )

        user_id = int(payload["sub"])

        if user_id <= 0:
            raise ValueError("Invalid user ID")

    except (InvalidTokenError, ValueError, TypeError):
        raise credentials_exception

    user = db.get(User, user_id)

    if user is None:
        raise credentials_exception

    # Token phát hành trước lần đổi mật khẩu gần nhất không còn hợp lệ
    if user.password_changed_at is not None:
        issued_at = payload.get("iat")
        changed_at = int(
            as_utc(user.password_changed_at).timestamp()
        )

        if not isinstance(issued_at, int) or issued_at < changed_at:
            raise credentials_exception

    return user




router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


# =====================================
# REGISTER
# =====================================

@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_ip("register"))],
)
def register(
    request: RegisterRequest,
    db: Session = Depends(get_db),
):
    email = str(request.email).strip().lower()

    # Kiểm tra email đã tồn tại chưa
    existing_user = db.scalar(
        select(User).where(User.email == email)
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=409,
            detail="Email already registered",
        )

    # Tạo tài khoản với password đã hash
    user = User(
        email=email,
        password_hash=hash_password(
            request.password
        ),
    )

    db.add(user)

    try:
        db.commit()
        db.refresh(user)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Email already registered",
        )

    return {
        "id": user.id,
        "email": user.email,
    }


# =====================================
# LOGIN
# =====================================


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(limit_by_ip("login"))],
)
def login(
    request: LoginRequest,
    db: Session = Depends(get_db),
):
    email = str(request.email).strip().lower()

    # Chống dò mật khẩu một tài khoản từ nhiều IP
    enforce("login_email", email)

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if user is None or not verify_password(
        request.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(user.id)

    return {
        "access_token": token,
        "token_type": "bearer",
    }


# =====================================
# FORGOT PASSWORD
# =====================================

@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(limit_by_ip("forgot_password"))],
)
def forgot_password(
    request: ForgotPasswordRequest,
    db: Session = Depends(get_db),
):
    email = str(request.email).strip().lower()

    # Chống spam hộp thư của một người và dò email hàng loạt
    enforce("forgot_password_email", email)

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Email is not registered",
        )

    token = create_reset_token(db, user)
    subject, body = build_reset_email(token)

    # Gửi ngay trong request để báo lỗi cho người dùng nếu gửi thất bại
    try:
        send_email(user.email, subject, body)
    except EmailSendError:
        raise HTTPException(
            status_code=503,
            detail="Could not send reset email, please try again later",
        )

    return {"message": "Password reset link has been sent to your email"}


# =====================================
# VERIFY RESET LINK
# =====================================
# Frontend gọi khi vừa mở trang reset: link hết hạn thì báo ngay,
# người dùng không phải nhập mật khẩu mới rồi mới biết.
# Dùng POST để token không nằm trong URL (tránh bị ghi vào access log).

INVALID_RESET_TOKEN = "Invalid or expired reset token"


@router.post(
    "/reset-password/verify",
    response_model=VerifyResetTokenResponse,
    dependencies=[Depends(limit_by_ip("reset_password_verify"))],
)
def verify_reset_token(
    request: VerifyResetTokenRequest,
    db: Session = Depends(get_db),
):
    expires_at = get_token_expiry(db, request.token)

    if expires_at is None:
        raise HTTPException(
            status_code=400,
            detail=INVALID_RESET_TOKEN,
        )

    return {"valid": True, "expires_at": expires_at}


# =====================================
# RESET PASSWORD
# =====================================

@router.post(
    "/reset-password",
    response_model=MessageResponse,
    dependencies=[Depends(limit_by_ip("reset_password"))],
)
def reset_password(
    request: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    success = reset_password_with_token(
        db,
        request.token,
        request.new_password,
    )

    if not success:
        raise HTTPException(
            status_code=400,
            detail=INVALID_RESET_TOKEN,
        )

    return {"message": "Password has been reset successfully"}
