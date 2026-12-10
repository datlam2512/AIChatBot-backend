import logging
import os
import smtplib
import ssl

from email.message import EmailMessage

from dotenv import load_dotenv


load_dotenv()

logger = logging.getLogger(__name__)

SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587").strip())
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.getenv("SMTP_FROM", "").strip() or SMTP_USERNAME
# true: SMTP over SSL (thường port 465), false: STARTTLS (port 587)
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").lower() == "true"


class EmailSendError(Exception):
    """Không gửi được email (sai cấu hình SMTP, sai mật khẩu, mất mạng...)."""


def send_email(to: str, subject: str, body: str) -> None:
    """Gửi email qua SMTP, lỗi thì raise EmailSendError.

    Chưa cấu hình SMTP_HOST (môi trường dev) thì chỉ ghi nội dung
    ra log để có thể test luồng mà không cần mail server.
    """
    if not SMTP_HOST:
        logger.warning(
            "SMTP_HOST is not set, email not sent.\n"
            "To: %s\nSubject: %s\n\n%s",
            to,
            subject,
            body,
        )
        return

    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    context = ssl.create_default_context()

    try:
        if SMTP_USE_SSL:
            with smtplib.SMTP_SSL(
                SMTP_HOST, SMTP_PORT, context=context, timeout=10
            ) as server:
                if SMTP_USERNAME:
                    server.login(SMTP_USERNAME, SMTP_PASSWORD)
                server.send_message(message)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
                server.starttls(context=context)
                if SMTP_USERNAME:
                    server.login(SMTP_USERNAME, SMTP_PASSWORD)
                server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        # Chi tiết lỗi chỉ ghi vào log, không trả về client
        logger.exception("Failed to send email to %s", to)
        raise EmailSendError("Could not send email") from exc
