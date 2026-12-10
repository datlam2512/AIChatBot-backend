import os

from dotenv import load_dotenv

# Ưu tiên .env thật; chỉ dùng giá trị giả khi không có (CI).
# Engine Postgres chỉ được tạo, không kết nối.
load_dotenv()
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://user:pass@localhost:1/unused",
)
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests-only")

from datetime import datetime, timedelta, timezone

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import PasswordResetToken, User
from app.routes import auth
from app.services.rate_limiter import limiter


EMAIL = "reset.user@example.com"
OLD_PASSWORD = "old-password-123"
NEW_PASSWORD = "new-password-456"


@pytest.fixture
def setup(monkeypatch):
    limiter.reset()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # Chỉ tạo các bảng cần cho auth (bảng có pgvector không chạy trên SQLite)
    Base.metadata.create_all(
        bind=engine,
        tables=[
            User.__table__,
            PasswordResetToken.__table__,
        ],
    )

    TestSession = sessionmaker(bind=engine)

    def override_get_db():
        with TestSession() as db:
            yield db

    sent_emails = []

    monkeypatch.setattr(
        auth,
        "send_email",
        lambda to, subject, body: sent_emails.append(
            {"to": to, "subject": subject, "body": body}
        ),
    )

    app = FastAPI()
    app.include_router(auth.router)
    app.dependency_overrides[get_db] = override_get_db

    client = TestClient(app)

    response = client.post(
        "/auth/register",
        json={"email": EMAIL, "password": OLD_PASSWORD},
    )
    assert response.status_code == 201

    yield client, TestSession, sent_emails

    engine.dispose()


def extract_token(email_body: str) -> str:
    return email_body.split("?token=")[1].split()[0]


def login(client, password):
    return client.post(
        "/auth/login",
        json={"email": EMAIL, "password": password},
    )


def test_forgot_password_unregistered_email_returns_404(setup):
    client, TestSession, sent_emails = setup

    response = client.post(
        "/auth/forgot-password", json={"email": "nobody@example.com"}
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Email is not registered"
    assert sent_emails == []

    with TestSession() as db:
        assert db.scalar(select(PasswordResetToken)) is None


def test_forgot_password_registered_email_sends_mail(setup):
    client, _, sent_emails = setup

    response = client.post(
        "/auth/forgot-password", json={"email": EMAIL}
    )

    assert response.status_code == 200
    assert [mail["to"] for mail in sent_emails] == [EMAIL]


def test_forgot_password_reports_send_failure(setup, monkeypatch):
    client, _, _ = setup

    def failing_send(to, subject, body):
        raise auth.EmailSendError("resend down")

    monkeypatch.setattr(auth, "send_email", failing_send)

    response = client.post(
        "/auth/forgot-password", json={"email": EMAIL}
    )

    assert response.status_code == 503


def test_reset_password_full_flow(setup):
    client, TestSession, sent_emails = setup

    client.post("/auth/forgot-password", json={"email": EMAIL.upper()})
    token = extract_token(sent_emails[0]["body"])

    # Token gốc không được lưu trong DB
    with TestSession() as db:
        stored = db.scalar(select(PasswordResetToken))
        assert stored.token_hash != token

    response = client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 200

    assert login(client, OLD_PASSWORD).status_code == 401
    assert login(client, NEW_PASSWORD).status_code == 200

    # Token chỉ dùng được một lần
    reuse = client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": "another-password-789"},
    )
    assert reuse.status_code == 400


def test_invalid_token_rejected(setup):
    client, _, _ = setup

    response = client.post(
        "/auth/reset-password",
        json={"token": "not-a-real-token", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400


def test_expired_token_rejected(setup):
    client, TestSession, sent_emails = setup

    client.post("/auth/forgot-password", json={"email": EMAIL})
    token = extract_token(sent_emails[0]["body"])

    with TestSession() as db:
        stored = db.scalar(select(PasswordResetToken))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    response = client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert login(client, OLD_PASSWORD).status_code == 200


def test_new_request_invalidates_previous_token(setup):
    client, _, sent_emails = setup

    client.post("/auth/forgot-password", json={"email": EMAIL})
    client.post("/auth/forgot-password", json={"email": EMAIL})

    first_token = extract_token(sent_emails[0]["body"])
    second_token = extract_token(sent_emails[1]["body"])

    first = client.post(
        "/auth/reset-password",
        json={"token": first_token, "new_password": NEW_PASSWORD},
    )
    assert first.status_code == 400

    second = client.post(
        "/auth/reset-password",
        json={"token": second_token, "new_password": NEW_PASSWORD},
    )
    assert second.status_code == 200


def test_reset_revokes_existing_access_tokens(setup):
    client, TestSession, sent_emails = setup

    old_jwt = login(client, OLD_PASSWORD).json()["access_token"]

    client.post("/auth/forgot-password", json={"email": EMAIL})
    token = extract_token(sent_emails[0]["body"])
    client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": NEW_PASSWORD},
    )

    # Đẩy mốc đổi mật khẩu về sau để không phụ thuộc việc cùng một giây
    with TestSession() as db:
        user = db.scalar(select(User))
        user.password_changed_at = datetime.now(timezone.utc) + timedelta(
            seconds=5
        )
        db.commit()

        def current_user(jwt_token):
            from fastapi.security import HTTPAuthorizationCredentials

            return auth.get_current_user(
                HTTPAuthorizationCredentials(
                    scheme="Bearer", credentials=jwt_token
                ),
                db,
            )

        with pytest.raises(auth.HTTPException) as error:
            current_user(old_jwt)
        assert error.value.status_code == 401


def test_forgot_password_rate_limited_per_email(setup):
    client, _, sent_emails = setup

    for _ in range(3):
        response = client.post(
            "/auth/forgot-password", json={"email": EMAIL}
        )
        assert response.status_code == 200

    blocked = client.post("/auth/forgot-password", json={"email": EMAIL})

    assert blocked.status_code == 429
    assert len(sent_emails) == 3


def verify(client, token):
    return client.post(
        "/auth/reset-password/verify", json={"token": token}
    )


def test_verify_valid_token(setup):
    client, _, sent_emails = setup

    client.post("/auth/forgot-password", json={"email": EMAIL})
    token = extract_token(sent_emails[0]["body"])

    response = verify(client, token)

    assert response.status_code == 200
    assert response.json()["valid"] is True
    assert "expires_at" in response.json()

    # Kiểm tra không làm token bị dùng: vẫn reset được
    reset = client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": NEW_PASSWORD},
    )
    assert reset.status_code == 200


def test_verify_rejects_expired_used_and_unknown_tokens(setup):
    client, TestSession, sent_emails = setup

    assert verify(client, "not-a-real-token").status_code == 400

    client.post("/auth/forgot-password", json={"email": EMAIL})
    token = extract_token(sent_emails[0]["body"])

    with TestSession() as db:
        stored = db.scalar(select(PasswordResetToken))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(days=7)
        db.commit()

    # Link bấm sau 1 tuần
    expired = verify(client, token)
    assert expired.status_code == 400
    assert expired.json()["detail"] == "Invalid or expired reset token"

    client.post("/auth/forgot-password", json={"email": EMAIL})
    new_token = extract_token(sent_emails[1]["body"])
    client.post(
        "/auth/reset-password",
        json={"token": new_token, "new_password": NEW_PASSWORD},
    )

    # Link đã dùng
    assert verify(client, new_token).status_code == 400


def test_stale_tokens_are_deleted(setup):
    client, TestSession, sent_emails = setup

    client.post("/auth/forgot-password", json={"email": EMAIL})

    with TestSession() as db:
        stored = db.scalar(select(PasswordResetToken))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(days=2)
        db.commit()
        stale_hash = stored.token_hash

    # Tạo token mới sẽ dọn token đã hết hạn quá 1 ngày
    client.post("/auth/forgot-password", json={"email": EMAIL})

    with TestSession() as db:
        hashes = db.scalars(select(PasswordResetToken.token_hash)).all()

    assert stale_hash not in hashes
    assert len(hashes) == 1


def test_recently_expired_tokens_are_kept(setup):
    client, TestSession, _ = setup

    client.post("/auth/forgot-password", json={"email": EMAIL})

    with TestSession() as db:
        stored = db.scalar(select(PasswordResetToken))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()

    client.post("/auth/forgot-password", json={"email": EMAIL})

    with TestSession() as db:
        assert len(db.scalars(select(PasswordResetToken.id)).all()) == 2
