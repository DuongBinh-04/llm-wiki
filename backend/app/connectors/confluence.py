"""Confluence Data Center via REST API + Personal Access Token."""
from datetime import datetime
from typing import Iterator

from markdownify import markdownify

from ..config import settings, sources_config
from .base import RawDoc, http_client, start_from


class ConfluenceConnector:
    name = "confluence"

    def fetch(self, since: datetime | None) -> Iterator[RawDoc]:
        cfg = sources_config().get("confluence", {})
        s = settings()
        if not cfg.get("spaces"):
            raise ValueError("confluence.spaces is empty in config/sources.yaml")
        if not s.confluence_pat:
            raise ValueError("CONFLUENCE_PAT is not set in .env")

        cql = "type = page AND space in ({})".format(",".join(f'"{k}"' for k in cfg["spaces"]))
        start = start_from(since, cfg.get("since"))
        if start:
            cql += f' AND lastmodified >= "{start:%Y/%m/%d %H:%M}"'
        if cfg.get("extra_cql"):
            cql += f" AND ({cfg['extra_cql']})"
        cql += " ORDER BY created ASC"  # stable under edits during the sync (offset paging)

        base = s.confluence_url.rstrip("/")
        limit = 25
        with http_client(headers={"Authorization": f"Bearer {s.confluence_pat}"}) as client:
            offset = 0
            while True:
                r = client.get(
                    f"{base}/rest/api/content/search",
                    params={
                        "cql": cql,
                        "start": offset,
                        "limit": limit,
                        "expand": "body.storage,version,space,ancestors",
                    },
                )
                r.raise_for_status()
                data = r.json()
                for page in data.get("results", []):
                    yield self._to_doc(base, page)
                if data.get("size", 0) < limit:
                    break
                offset += limit

    @staticmethod
    def _to_doc(base: str, page: dict) -> RawDoc:
        html = page.get("body", {}).get("storage", {}).get("value", "")
        body = markdownify(html, heading_style="ATX").strip()
        ancestors = " > ".join(a.get("title", "") for a in page.get("ancestors", []))
        space = page.get("space", {})
        content = f"# {page['title']}\n\nSpace: {space.get('name', '')}\nPath: {ancestors}\n\n{body}"
        return RawDoc(
            source="confluence",
            external_id=str(page["id"]),
            title=page["title"],
            url=base + page.get("_links", {}).get("webui", ""),
            updated_at=datetime.fromisoformat(page["version"]["when"]),
            content=content,
            metadata={
                "space": space.get("key"),
                "version": page["version"].get("number"),
                "author": page["version"].get("by", {}).get("displayName"),
                "ancestors": ancestors,
            },
        )
