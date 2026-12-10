import hashlib
import os
import secrets

from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import PasswordResetToken, User
from app.services.security import as_utc, hash_password


load_dotenv()

PASSWORD_RESET_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", "30")
)

# Trang reset password của frontend, token được gắn vào query string
PASSWORD_RESET_URL = os.getenv(
    "PASSWORD_RESET_URL",
    "http://localhost:3000/reset-password",
)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _invalidate_active_tokens(
    db: Session,
    user_id: int,
    now: datetime,
) -> None:
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )


def create_reset_token(db: Session, user: User) -> str:
    """Tạo token reset mới cho user và trả về token gốc (chưa hash).

    Các token cũ chưa dùng bị vô hiệu hoá: chỉ link mới nhất còn hiệu lực.
    """
    now = datetime.now(timezone.utc)

    _invalidate_active_tokens(db, user.id, now)

    token = secrets.token_urlsafe(32)

    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=_hash_token(token),
            expires_at=now + timedelta(
                minutes=PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
            ),
            created_at=now,
        )
    )
    db.commit()

    return token


def build_reset_email(token: str) -> tuple[str, str]:
    link = f"{PASSWORD_RESET_URL}?token={token}"

    subject = "Đặt lại mật khẩu"
    body = (
        "Bạn (hoặc ai đó) vừa yêu cầu đặt lại mật khẩu cho tài khoản này.\n\n"
        f"Mở link sau để đặt mật khẩu mới:\n{link}\n\n"
        f"Link có hiệu lực trong {PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} phút "
        "và chỉ dùng được một lần.\n"
        "Nếu bạn không yêu cầu, hãy bỏ qua email này."
    )

    return subject, body


def reset_password(
    db: Session,
    token: str,
    new_password: str,
) -> bool:
    """Đổi mật khẩu bằng token. Trả về False nếu token sai/hết hạn/đã dùng."""
    now = datetime.now(timezone.utc)

    # Khoá dòng token để hai request cùng token không cùng dùng được
    reset_token = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == _hash_token(token))
        .with_for_update()
    )

    if (
        reset_token is None
        or reset_token.used_at is not None
        or as_utc(reset_token.expires_at) <= now
    ):
        db.rollback()
        return False

    user = db.get(User, reset_token.user_id)

    if user is None:
        db.rollback()
        return False

    user.password_hash = hash_password(new_password)
    user.password_changed_at = now

    _invalidate_active_tokens(db, user.id, now)

    db.commit()

    return True
