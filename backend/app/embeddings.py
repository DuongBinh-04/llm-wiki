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


def chunk_text(text: str, size: int = 1500, overlap: int = 200) -> list[str]:
    """Split on paragraphs, pack up to ~size chars, carry a small overlap between chunks."""
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paras:
        while len(p) > size:  # very long paragraph: hard split
            chunks.append((buf + "\n\n" + p[:size]).strip() if buf else p[:size])
            buf = ""
            p = p[size - overlap:]
        if len(buf) + len(p) + 2 > size and buf:
            chunks.append(buf)
            buf = buf[-overlap:] + "\n\n" + p
        else:
            buf = f"{buf}\n\n{p}" if buf else p
    if buf:
        chunks.append(buf)
    return chunks or [text[:size]]
