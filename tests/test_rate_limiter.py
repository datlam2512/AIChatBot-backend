import os

from dotenv import load_dotenv

# Ưu tiên .env thật; chỉ dùng giá trị giả khi không có (CI).
load_dotenv()
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://user:pass@localhost:1/unused",
)
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests-only")

import pytest

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.services import rate_limiter
from app.services.rate_limiter import Limit, RateLimiter, limit_by_ip


def test_allows_up_to_limit_then_blocks(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rate_limiter.time, "monotonic", lambda: clock[0])

    limiter = RateLimiter()
    limit = Limit(3, 60)

    assert [limiter.hit("k", limit) for _ in range(3)] == [None] * 3

    retry_after = limiter.hit("k", limit)
    assert retry_after == 60

    # Key khác không bị ảnh hưởng
    assert limiter.hit("other", limit) is None


def test_window_slides(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rate_limiter.time, "monotonic", lambda: clock[0])

    limiter = RateLimiter()
    limit = Limit(2, 60)

    limiter.hit("k", limit)
    clock[0] += 30
    limiter.hit("k", limit)

    clock[0] += 20
    assert limiter.hit("k", limit) == 10

    # Request đầu tiên đã ra khỏi cửa sổ
    clock[0] += 10
    assert limiter.hit("k", limit) is None


def test_blocked_requests_are_not_counted(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rate_limiter.time, "monotonic", lambda: clock[0])

    limiter = RateLimiter()
    limit = Limit(1, 60)

    limiter.hit("k", limit)
    for _ in range(10):
        limiter.hit("k", limit)

    clock[0] += 60
    assert limiter.hit("k", limit) is None


def test_cleanup_removes_idle_keys(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rate_limiter.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(RateLimiter, "_CLEANUP_EVERY", 2)

    limiter = RateLimiter()
    limiter.hit("idle", Limit(5, 60))

    clock[0] += 61
    limiter.hit("active", Limit(5, 60))

    assert "idle" not in limiter._hits
    assert "active" in limiter._hits


@pytest.fixture
def ip_limited_client(monkeypatch):
    monkeypatch.setitem(rate_limiter.LIMITS, "test", Limit(2, 60))
    rate_limiter.limiter.reset()

    app = FastAPI()

    @app.post("/limited", dependencies=[Depends(limit_by_ip("test"))])
    def limited():
        return {"ok": True}

    yield TestClient(app)

    rate_limiter.limiter.reset()


def test_dependency_returns_429_with_retry_after(ip_limited_client):
    assert ip_limited_client.post("/limited").status_code == 200
    assert ip_limited_client.post("/limited").status_code == 200

    response = ip_limited_client.post("/limited")

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


def test_can_be_disabled(ip_limited_client, monkeypatch):
    monkeypatch.setattr(rate_limiter, "RATE_LIMIT_ENABLED", False)

    for _ in range(5):
        assert ip_limited_client.post("/limited").status_code == 200


def test_global_middleware_returns_429_with_cors_headers(monkeypatch):
    from app.main import app

    monkeypatch.setitem(rate_limiter.LIMITS, "global", Limit(2, 60))
    rate_limiter.limiter.reset()

    # Không dùng `with` để lifespan (kết nối DB) không chạy
    client = TestClient(app)
    headers = {"Origin": "http://localhost:3000"}

    assert client.get("/openapi.json", headers=headers).status_code == 200
    assert client.get("/openapi.json", headers=headers).status_code == 200

    blocked = client.get("/openapi.json", headers=headers)
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    # Frontend vẫn đọc được lỗi 429
    assert blocked.headers["access-control-allow-origin"] == (
        "http://localhost:3000"
    )

    # Health check không bị giới hạn
    assert client.get("/").status_code == 200

    rate_limiter.limiter.reset()
