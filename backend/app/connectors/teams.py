"""Manually collected Teams incident sessions: markdown files with YAML front matter."""
from datetime import datetime, timezone
from typing import Iterator

import yaml

from ..config import ROOT, sources_config
from .base import RawDoc


def _split_front_matter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        return yaml.safe_load(fm) or {}, body.strip()
    return {}, text.strip()


class TeamsConnector:
    name = "teams"

    def fetch(self, since: datetime | None) -> Iterator[RawDoc]:
        folder = ROOT / sources_config().get("teams", {}).get("folder", "data/teams")
        # Always scan every file: there are few, and the content hash skips unchanged ones.
        for path in sorted(folder.glob("**/*.md")):
            if path.name.startswith("_"):
                continue
            meta, body = _split_front_matter(path.read_text(encoding="utf-8"))
            title = str(meta.get("title") or path.stem)
            header = [
                f"# {title}",
                "",
                f"Teams channel: {meta.get('channel', '')} | Date: {meta.get('date', '')}",
                f"Participants: {', '.join(map(str, meta.get('participants') or []))}",
                f"Related: {', '.join(map(str, meta.get('related') or []))}",
                f"Tags: {', '.join(map(str, meta.get('tags') or []))}",
                "",
            ]
            yield RawDoc(
                source="teams",
                external_id=str(path.relative_to(folder)),
                title=title,
                url=None,
                updated_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc),
                content="\n".join(header) + body,
                metadata={
                    "channel": str(meta.get("channel", "")),
                    "date": str(meta.get("date", "")),
                    **{k: [str(x) for x in meta.get(k) or []] for k in ("participants", "related", "tags")},
                },
            )
