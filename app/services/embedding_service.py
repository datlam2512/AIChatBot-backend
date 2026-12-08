import os

import httpx

from app.services.llm_provider import (
    EMBEDDING_DIMENSIONS,
    LLM_PROVIDER,
    OLLAMA_BASE_URL,
    cloudflare_base_url,
    model_name,
)

EMBEDDING_MODEL = model_name("EMBEDDING_MODEL")

# Cloudflare limits how many inputs one request may carry.
CLOUDFLARE_BATCH_SIZE = 50


def _ollama_embeddings(
    client: httpx.Client,
    texts: list[str],
) -> list[list[float]]:
    response = client.post(
        os.getenv("OLLAMA_EMBED_URL", f"{OLLAMA_BASE_URL}/api/embed").strip().strip('"'),
        json={
            "model": EMBEDDING_MODEL,
            "input": texts,
            "keep_alive": "30m",
        },
    )
    response.raise_for_status()
    return response.json()["embeddings"]


def _cloudflare_embeddings(
    client: httpx.Client,
    texts: list[str],
) -> list[list[float]]:
    vectors: list[list[float]] = []

    for start in range(0, len(texts), CLOUDFLARE_BATCH_SIZE):
        batch = texts[start:start + CLOUDFLARE_BATCH_SIZE]

        response = client.post(
            f"{cloudflare_base_url()}/embeddings",
            headers={
                "Authorization": f"Bearer {os.environ['CF_API_TOKEN'].strip()}"
            },
            json={"model": EMBEDDING_MODEL, "input": batch},
        )
        response.raise_for_status()

        # Stable sort: keeps response order when "index" is absent.
        data = sorted(
            response.json()["data"],
            key=lambda item: item.get("index", 0),
        )
        vectors.extend(item["embedding"] for item in data)

    return vectors


def generate_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    with httpx.Client(
        timeout=120.0,
        trust_env=False
    ) as client:

        if LLM_PROVIDER == "cloudflare":
            vectors = _cloudflare_embeddings(client, texts)
        else:
            vectors = _ollama_embeddings(client, texts)

    if len(vectors) != len(texts):
        raise ValueError("Embedding count does not match input count")

    if any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
        raise ValueError(
            f"Embedding model '{EMBEDDING_MODEL}' must return "
            f"{EMBEDDING_DIMENSIONS} dimensions"
        )

    return vectors


def generate_embedding(text: str) -> list[float]:
    if not text.strip():
        raise ValueError("Text must not be empty")

    embeddings = generate_embeddings([text])

    return embeddings[0]
