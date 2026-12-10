"""Gửi email qua Resend (HTTP API, cổng 443).

Chưa đặt RESEND_API_KEY (môi trường dev/test) thì chỉ ghi nội dung
email ra log để vẫn test được luồng mà không cần gửi thật.
"""

import logging
import os

import httpx

from dotenv import load_dotenv


load_dotenv()

logger = logging.getLogger(__name__)

RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
RESEND_API_URL = "https://api.resend.com/emails"

# Chưa xác minh tên miền thì Resend chỉ cho gửi từ onboarding@resend.dev
# và chỉ tới email của chính chủ tài khoản Resend
EMAIL_FROM = (
    os.getenv("EMAIL_FROM", "").strip()
    or "AI Chatbot <onboarding@resend.dev>"
)


class EmailSendError(Exception):
    """Không gửi được email (sai API key, người nhận không hợp lệ, mất mạng...)."""


def send_email(to: str, subject: str, body: str) -> None:
    """Gửi email qua Resend, lỗi thì raise EmailSendError."""
    if not RESEND_API_KEY:
        logger.warning(
            "RESEND_API_KEY is not set, email not sent.\n"
            "To: %s\nSubject: %s\n\n%s",
            to,
            subject,
            body,
        )
        return

    try:
        response = httpx.post(
            RESEND_API_URL,
            headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
            json={
                "from": EMAIL_FROM,
                "to": [to],
                "subject": subject,
                "text": body,
            },
            timeout=10,
        )
    except httpx.HTTPError as exc:
        logger.exception("Failed to reach Resend when sending to %s", to)
        raise EmailSendError("Could not send email") from exc

    if response.status_code >= 400:
        # Ví dụ: 401 sai API key, 403 gửi tới email khác khi chưa xác minh
        # tên miền, 422 địa chỉ "from" không hợp lệ
        logger.error(
            "Resend rejected email to %s: %s %s",
            to,
            response.status_code,
            response.text[:500],
        )
        raise EmailSendError("Could not send email")
