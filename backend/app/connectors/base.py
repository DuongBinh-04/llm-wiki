from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterator, Protocol

import httpx

from ..config import settings

# Source servers interpret query dates in the user's timezone; re-read a day back on each
# incremental sync. Unchanged docs are skipped by content hash, so the overlap is cheap.
OVERLAP = timedelta(days=1)


@dataclass
class RawDoc:
    source: str
    external_id: str
    title: str
    content: str
    url: str | None = None
    updated_at: datetime | None = None
    metadata: dict = field(default_factory=dict)


class Connector(Protocol):
    name: str

    def fetch(self, since: datetime | None) -> Iterator[RawDoc]: ...


def http_client(**kwargs) -> httpx.Client:
    return httpx.Client(verify=settings().ssl_verify, timeout=60, follow_redirects=True, **kwargs)


def start_from(since: datetime | None, default: str | None) -> datetime | None:
    if since:
        return since - OVERLAP
    if default:
        return datetime.fromisoformat(str(default)).replace(tzinfo=timezone.utc)
    return None
