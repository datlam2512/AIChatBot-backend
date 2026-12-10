import hashlib
import os
import secrets

from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from sqlalchemy import delete, select, update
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


# Token hết hạn quá khoảng này thì bị xoá khỏi database
STALE_TOKEN_RETENTION = timedelta(days=1)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_usable(
    reset_token: PasswordResetToken | None,
    now: datetime,
) -> bool:
    return (
        reset_token is not None
        and reset_token.used_at is None
        and as_utc(reset_token.expires_at) > now
    )


def _delete_stale_tokens(db: Session, now: datetime) -> None:
    """Xoá token đã hết hạn quá 1 ngày (của mọi user).

    Token đã dùng cũng hết hạn sau tối đa 30 phút nên bị dọn theo.
    """
    db.execute(
        delete(PasswordResetToken).where(
            PasswordResetToken.expires_at < now - STALE_TOKEN_RETENTION
        )
    )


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

    _delete_stale_tokens(db, now)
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


def get_token_expiry(db: Session, token: str) -> datetime | None:
    """Kiểm tra link reset (không đổi gì trong database).

    Trả về thời điểm hết hạn nếu token còn dùng được, ngược lại None.
    """
    reset_token = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == _hash_token(token))
    )

    if not _is_usable(reset_token, datetime.now(timezone.utc)):
        return None

    return as_utc(reset_token.expires_at)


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

    if not _is_usable(reset_token, now):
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
