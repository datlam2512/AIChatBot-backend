import httpx
import pytest

from app.services import email_service
from app.services.email_service import EmailSendError, send_email


class FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


@pytest.fixture
def resend(monkeypatch):
    monkeypatch.setattr(email_service, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(
        email_service, "EMAIL_FROM", "AI Chatbot <onboarding@resend.dev>"
    )
    calls = []

    def fake_post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return calls_response[0]

    calls_response = [FakeResponse(200, '{"id": "abc"}')]
    monkeypatch.setattr(email_service.httpx, "post", fake_post)

    return calls, calls_response


def test_resend_sends_expected_request(resend):
    calls, _ = resend

    send_email("user@example.com", "Subject", "Body")

    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://api.resend.com/emails"
    assert call["headers"]["Authorization"] == "Bearer re_test_key"
    assert call["json"] == {
        "from": "AI Chatbot <onboarding@resend.dev>",
        "to": ["user@example.com"],
        "subject": "Subject",
        "text": "Body",
    }


def test_resend_error_status_raises(resend):
    _, response = resend
    response[0] = FakeResponse(403, '{"message": "domain not verified"}')

    with pytest.raises(EmailSendError):
        send_email("user@example.com", "Subject", "Body")


def test_resend_network_error_raises(monkeypatch):
    monkeypatch.setattr(email_service, "RESEND_API_KEY", "re_test_key")

    def broken_post(url, **kwargs):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(email_service.httpx, "post", broken_post)

    with pytest.raises(EmailSendError):
        send_email("user@example.com", "Subject", "Body")


def test_no_api_key_only_logs(monkeypatch, caplog):
    monkeypatch.setattr(email_service, "RESEND_API_KEY", "")

    def no_request(*args, **kwargs):
        raise AssertionError("Must not call Resend without an API key")

    monkeypatch.setattr(email_service.httpx, "post", no_request)

    send_email("user@example.com", "Subject", "Body with link")

    assert "Body with link" in caplog.text
