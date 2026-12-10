"""Rate limiting trong bộ nhớ (sliding window).

Bộ đếm nằm trong RAM của process: đủ cho 1 process uvicorn như Dockerfile
hiện tại. Nếu chạy nhiều worker/instance thì mỗi process đếm riêng, khi đó
nên chuyển sang Redis.

Địa chỉ IP lấy từ request.client.host. Khi chạy sau reverse proxy
(Nginx, Render, Railway...), đặt biến môi trường FORWARDED_ALLOW_IPS cho
uvicorn để IP thật của client được lấy từ X-Forwarded-For; nếu không,
mọi người dùng sẽ chung một IP của proxy.
"""

import math
import os
import threading
import time

from collections import deque
from dataclasses import dataclass

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request


load_dotenv()

RATE_LIMIT_ENABLED = (
    os.getenv("RATE_LIMIT_ENABLED", "true").lower() != "false"
)


@dataclass(frozen=True)
class Limit:
    max_requests: int
    window_seconds: int


# =====================================
# CẤU HÌNH GIỚI HẠN
# =====================================

MINUTE = 60
HOUR = 60 * MINUTE

LIMITS = {
    # Toàn bộ API, theo IP
    "global": Limit(120, MINUTE),

    # Auth, theo IP
    "login": Limit(10, MINUTE),
    "register": Limit(5, HOUR),
    "forgot_password": Limit(10, HOUR),
    "reset_password": Limit(10, 15 * MINUTE),
    "reset_password_verify": Limit(30, 15 * MINUTE),

    # Auth, theo email (chống dò mật khẩu / spam hộp thư một người)
    "login_email": Limit(10, 15 * MINUTE),
    "forgot_password_email": Limit(3, HOUR),

    # Tốn LLM / embedding, theo user
    "chat": Limit(20, MINUTE),
    "chat_approval": Limit(30, MINUTE),
    "document_upload": Limit(20, HOUR),

    # Ghi dữ liệu, theo user
    "write": Limit(30, MINUTE),
}


# =====================================
# BỘ ĐẾM
# =====================================

class RateLimiter:
    # Dọn các key không còn request trong cửa sổ sau mỗi N lần gọi
    _CLEANUP_EVERY = 1000

    def __init__(self) -> None:
        self._hits: dict[str, tuple[deque[float], int]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def hit(self, key: str, limit: Limit) -> int | None:
        """Ghi nhận một request.

        Trả về None nếu còn trong giới hạn, ngược lại trả về số giây
        cần chờ (Retry-After). Request bị chặn không được tính.
        """
        now = time.monotonic()
        window_start = now - limit.window_seconds

        with self._lock:
            self._calls += 1
            if self._calls % self._CLEANUP_EVERY == 0:
                self._cleanup(now)

            hits, _ = self._hits.setdefault(
                key, (deque(), limit.window_seconds)
            )

            while hits and hits[0] <= window_start:
                hits.popleft()

            if len(hits) >= limit.max_requests:
                retry_after = hits[0] + limit.window_seconds - now
                return max(1, math.ceil(retry_after))

            hits.append(now)
            return None

    def _cleanup(self, now: float) -> None:
        expired = [
            key
            for key, (hits, window) in self._hits.items()
            if not hits or hits[-1] <= now - window
        ]
        for key in expired:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._calls = 0


limiter = RateLimiter()


# =====================================
# HELPERS
# =====================================

def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def too_many_requests(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many requests, please try again later",
        headers={"Retry-After": str(retry_after)},
    )


def enforce(name: str, identifier: str) -> None:
    """Kiểm tra giới hạn `name` cho `identifier`, vượt quá thì trả 429."""
    if not RATE_LIMIT_ENABLED:
        return

    retry_after = limiter.hit(f"{name}:{identifier}", LIMITS[name])

    if retry_after is not None:
        raise too_many_requests(retry_after)


def limit_by_ip(name: str):
    """Dependency giới hạn theo IP, dùng cho endpoint chưa đăng nhập."""

    def dependency(request: Request) -> None:
        enforce(name, client_ip(request))

    return dependency


def limit_by_user(name: str):
    """Dependency giới hạn theo user đang đăng nhập.

    FastAPI cache dependency trong một request nên get_current_user
    không bị gọi lại khi endpoint cũng dùng nó.
    """
    # Import trễ để tránh vòng lặp: app.routes.auth cũng import module này
    from app.routes.auth import get_current_user

    def dependency(current_user=Depends(get_current_user)) -> None:
        enforce(name, str(current_user.id))

    return dependency
