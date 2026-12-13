from functools import lru_cache

import numpy as np
from fastembed import TextEmbedding

from .config import settings


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(settings().embed_model)


def embed(texts: list[str]) -> list[np.ndarray]:
    if not texts:
        return []
    return list(_model().embed(texts, batch_size=32))


def embed_one(text: str) -> np.ndarray:
    return embed([text])[0]


def chunk_text(text: str, size: int = 450, overlap: int = 90) -> list[str]:
    """Split on paragraphs and pack them into chunks of at most `size` chars, with overlap.

    size stays near the embedding model's window: paraphrase-multilingual-MiniLM reads only
    the first 128 tokens (~450 chars of Vietnamese), the rest of a longer chunk is invisible to vector search.
    """
    pieces: list[str] = []
    for p in (p.strip() for p in text.split("\n\n")):
        while len(p) > size:  # very long paragraph: hard split with overlap
            pieces.append(p[:size])
            p = p[size - overlap:]
        if p:
            pieces.append(p)

    chunks: list[str] = []
    buf = ""
    for p in pieces:
        if buf and len(buf) + 2 + len(p) > size:
            chunks.append(buf)
            tail = buf[-overlap:]
            buf = f"{tail}\n\n{p}" if len(tail) + 2 + len(p) <= size else p
        else:
            buf = f"{buf}\n\n{p}" if buf else p
    if buf:
        chunks.append(buf)
    return chunks or [text[:size]]
