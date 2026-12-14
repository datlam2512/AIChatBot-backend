
import re
import unicodedata
from typing import Literal


ApprovalAction = Literal[
    "approve",
    "reject",
    "clarify",
]

Language = Literal["vi", "en"]

# Từ tiếng Việt hay gặp khi gõ không dấu
_VI_WORDS = {
    "xoa", "toi", "tui", "minh", "muon", "tai", "lieu",
    "giup", "cho", "khong", "dong", "y", "xac", "nhan",
    "huy", "bo", "nay", "voi", "nha", "di", "cai", "so",
    "la", "gi", "cua", "duoc", "nao", "sao", "ban", "trong",
    "nhung", "va", "mot", "cac", "nhu", "lam", "gium", "roi",
    "chua", "hay", "thi", "ve", "den", "khi", "neu", "vay",
}


# Sau NFD: đ, dấu trăng (ă), dấu móc (ơ, ư), dấu hỏi, dấu nặng
_VI_ONLY_CHARS = {"đ", "̆", "̛", "̉", "̣"}


def detect_language(text: str) -> Language:
    decomposed = unicodedata.normalize("NFD", text.casefold())

    if any(c in _VI_ONLY_CHARS for c in decomposed):
        return "vi"

    # Không dấu (hoặc dấu chung với ngôn ngữ khác):
    # đếm số từ tiếng Việt phổ biến
    words = re.findall(r"[a-z]+", normalize_message(text))
    vi_hits = sum(w in _VI_WORDS for w in words)
    has_marks = any(unicodedata.category(c) == "Mn" for c in decomposed)

    if words and (vi_hits * 2 >= len(words) or (has_marks and vi_hits)):
        return "vi"

    return "en"


def payload_language(payload: dict, fallback_text: str = "") -> Language:
    # Checkpoint cũ không có "lang" -> đoán từ câu của user
    lang = payload.get("lang")
    if lang in ("vi", "en"):
        return lang
    return detect_language(fallback_text)


_MESSAGES = {
    "vi": {
        "pending_notice": "Mình cần bạn xác nhận thao tác ở bên dưới.",
        "question": "Bạn có chắc muốn xóa '{filename}'?",
        "confirm_prompt": (
            "Bạn có chắc muốn xóa '{filename}' (ID {document_id})?\n\n"
            "Nhập 'Xác nhận xóa' hoặc 'Hủy'."
        ),
        "clarify": (
            "Bạn đang xác nhận xóa '{filename}' (ID {document_id}) "
            "đúng không?\n\n"
            "Nếu đồng ý, hãy nhập 'Xác nhận xóa {document_id}'. "
            "Nếu không, hãy nhập 'Hủy'."
        ),
        "another_pending": (
            "Agent đang chờ một xác nhận khác. "
            "Vui lòng kiểm tra yêu cầu tiếp theo."
        ),
        "still_pending": "Agent đang chờ xác nhận tiếp.",
        "no_answer": (
            "Agent đã xử lý quyết định, "
            "nhưng chưa tạo được câu trả lời cuối."
        ),
        "interrupted": "(Câu trả lời bị gián đoạn)",
    },
    "en": {
        "pending_notice": "I need you to confirm the action below.",
        "question": "Are you sure you want to delete '{filename}'?",
        "confirm_prompt": (
            "Are you sure you want to delete "
            "'{filename}' (ID {document_id})?\n\n"
            "Type 'Confirm delete' or 'Cancel'."
        ),
        "clarify": (
            "Do you want to delete '{filename}' (ID {document_id})?\n\n"
            "If yes, type 'Confirm delete {document_id}'. "
            "If not, type 'Cancel'."
        ),
        "another_pending": (
            "The agent is waiting for another confirmation. "
            "Please check the next request."
        ),
        "still_pending": "The agent is waiting for another confirmation.",
        "no_answer": (
            "The agent processed your decision "
            "but did not produce a final answer."
        ),
        "interrupted": "(The answer was interrupted)",
    },
}


def approval_text(key: str, lang: Language, **kwargs) -> str:
    template = _MESSAGES.get(lang, _MESSAGES["en"])[key]
    return template.format(**kwargs)


def normalize_message(text: str) -> str:
    # Chuyển về chữ thường và bỏ dấu tiếng Việt
    text = unicodedata.normalize(
        "NFD", text.casefold().strip()
    )

    text = "".join(
        char for char in text
        if unicodedata.category(char) != "Mn"
    )

    text = text.replace("đ", "d")

    # Bỏ dấu câu đơn giản và khoảng trắng thừa
    text = re.sub(r"[.!?,]+", " ", text)
    text = " ".join(text.split())

    return text


def interpret_approval(
    message: str,
    document_id: int,
) -> ApprovalAction:

    text = normalize_message(message)

    # Người dùng muốn hủy
    if text in {
        "huy",
        "huy bo",
        "khong",
        "khong xoa",
        "dung xoa",
        "thoi",
        "cancel",
        "no",
        "stop",
        "dont delete",
        "don't delete",
        "do not delete",
    }:
        return "reject"

    # Chỉ chấp nhận câu xác nhận rõ hành động và ID
    confirmations = {
        f"xac nhan xoa",
        f"xac nhan xoa tai lieu {document_id}",
        f"xac nhan xoa file {document_id}",
        f"dong y xoa tai lieu {document_id}",
        "confirm delete",
        f"confirm delete {document_id}",
        f"confirm delete file {document_id}",
        f"confirm delete document {document_id}",
    }

    if text in confirmations:
        return "approve"

    # "Ok", "ừ", "đồng ý", hoặc câu chưa rõ
    # đều cần xác nhận cụ thể hơn
    return "clarify"
