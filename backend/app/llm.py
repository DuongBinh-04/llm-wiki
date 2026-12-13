from functools import lru_cache

import anthropic

from .config import ROOT, settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache
def client() -> anthropic.Anthropic:
    s = settings()
    # Empty key -> let the SDK resolve credentials itself (env var or `ant auth login` profile).
    return anthropic.Anthropic(api_key=s.anthropic_api_key) if s.anthropic_api_key else anthropic.Anthropic()


@lru_cache
def wiki_schema() -> str:
    return (ROOT / "config" / "wiki_schema.md").read_text(encoding="utf-8")


def cached_system(extra: str = "") -> list[dict]:
    """Stable schema prompt first, marked for prompt caching."""
    text = wiki_schema() + (f"\n\n{extra}" if extra else "")
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def common_params() -> dict:
    s = settings()
    return {
        "model": s.wiki_model,
        "output_config": {"effort": s.wiki_effort},
        # On a safety-classifier decline, the API re-runs the request on a fallback model.
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }


def check_stop(message) -> None:
    if message.stop_reason == "refusal":
        raise RuntimeError(f"Model refused: {getattr(message, 'stop_details', None)}")
    if message.stop_reason == "max_tokens":
        raise RuntimeError("Response hit max_tokens before finishing")
