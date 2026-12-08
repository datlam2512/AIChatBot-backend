"""One place to choose the AI provider and models.

LLM_PROVIDER=ollama      local development (default)
LLM_PROVIDER=cloudflare  Cloudflare Workers AI (production on Render)

Model names come from CHAT_MODEL, ROUTER_MODEL and EMBEDDING_MODEL.
A name that does not fit the provider (an Ollama name such as "qwen3:4b"
while using Cloudflare, or a "@cf/..." name with Ollama) is ignored and
the provider's default is used instead.
"""
import os

from dotenv import load_dotenv

load_dotenv()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").strip().lower()

if LLM_PROVIDER not in ("ollama", "cloudflare"):
    raise RuntimeError(
        f"LLM_PROVIDER must be 'ollama' or 'cloudflare', got '{LLM_PROVIDER}'"
    )

DEFAULTS = {
    "ollama": {
        "CHAT_MODEL": "qwen3:4b",
        "ROUTER_MODEL": "qwen3:4b",
        "EMBEDDING_MODEL": "bge-m3",
    },
    "cloudflare": {
        "CHAT_MODEL": "@cf/google/gemma-4-26b-a4b-it",
        "ROUTER_MODEL": "@cf/meta/llama-4-scout-17b-16e-instruct",
        "EMBEDDING_MODEL": "@cf/baai/bge-m3",
    },
}

# Must match the VECTOR size of document_chunks.embedding.
EMBEDDING_DIMENSIONS = 1024

OLLAMA_BASE_URL = os.getenv(
    "OLLAMA_BASE_URL", "http://127.0.0.1:11434"
).rstrip("/")


def model_name(key: str) -> str:
    value = (os.getenv(key) or "").strip().strip('"').strip("'")
    is_cloudflare_name = value.startswith("@")

    if value and is_cloudflare_name == (LLM_PROVIDER == "cloudflare"):
        return value

    return DEFAULTS[LLM_PROVIDER][key]


def cloudflare_base_url() -> str:
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()

    if not account_id or not os.getenv("CF_API_TOKEN", "").strip():
        raise RuntimeError(
            "CF_ACCOUNT_ID and CF_API_TOKEN are required "
            "when LLM_PROVIDER=cloudflare"
        )

    return (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
    )


def _chat_model(key: str, max_tokens: int):
    model = model_name(key)

    if LLM_PROVIDER == "cloudflare":
        from langchain_openai import ChatOpenAI

        # Gemma 4 "thinks" before answering: 5x the output tokens and
        # slower replies for no visible gain in chat. LLM_THINKING=true
        # turns it back on. Models without thinking ignore the flag.
        thinking = os.getenv("LLM_THINKING", "false").strip().lower() == "true"

        return ChatOpenAI(
            extra_body={"chat_template_kwargs": {"enable_thinking": thinking}},
            model=model,
            base_url=cloudflare_base_url(),
            api_key=os.environ["CF_API_TOKEN"].strip(),
            temperature=0,
            # Reasoning models spend tokens thinking before they answer:
            # too small a cap leaves the answer empty.
            max_tokens=max_tokens,
            timeout=120,
            max_retries=2,
        )

    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=model,
        base_url=OLLAMA_BASE_URL,
        temperature=0,
    )


def get_chat_llm():
    """Model that writes answers for the user and calls tools."""
    return _chat_model("CHAT_MODEL", max_tokens=4096)


def get_router_llm():
    """Fast model for classification and question rewriting."""
    return _chat_model("ROUTER_MODEL", max_tokens=512)
