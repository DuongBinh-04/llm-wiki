"""Jira Data Center via REST API v2 + Personal Access Token."""
from datetime import datetime
from typing import Iterator

from ..config import settings, sources_config
from .base import RawDoc, http_client, start_from

FIELDS = (
    "summary,description,status,priority,issuetype,components,labels,resolution,"
    "created,updated,resolutiondate,assignee,reporter,comment,issuelinks"
)


def _ts(value: str | None) -> datetime | None:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z") if value else None


def _name(obj: dict | None) -> str:
    return (obj or {}).get("displayName") or (obj or {}).get("name") or ""


class JiraConnector:
    name = "jira"

    def fetch(self, since: datetime | None) -> Iterator[RawDoc]:
        cfg = sources_config().get("jira", {})
        s = settings()
        if not cfg.get("projects"):
            raise ValueError("jira.projects is empty in config/sources.yaml")
        if not s.jira_pat:
            raise ValueError("JIRA_PAT is not set in .env")

        jql = "project in ({})".format(",".join(f'"{p}"' for p in cfg["projects"]))
        start = start_from(since, cfg.get("since"))
        if start:
            jql += f' AND updated >= "{start:%Y/%m/%d %H:%M}"'
        if cfg.get("extra_jql"):
            jql += f" AND ({cfg['extra_jql']})"
        # Creation order is stable: an issue edited mid-sync would otherwise move to the end and
        # shift the offsets, silently skipping one issue per edit.
        jql += " ORDER BY created ASC, key ASC"

        base = s.jira_url.rstrip("/")
        max_comments = int(cfg.get("max_comments", 20))
        limit = 50
        with http_client(headers={"Authorization": f"Bearer {s.jira_pat}"}) as client:
            offset = 0
            while True:
                r = client.get(
                    f"{base}/rest/api/2/search",
                    params={"jql": jql, "startAt": offset, "maxResults": limit, "fields": FIELDS},
                )
                r.raise_for_status()
                data = r.json()
                issues = data.get("issues", [])
                for issue in issues:
                    yield self._to_doc(base, issue, max_comments)
                offset += len(issues)
                if not issues or offset >= data.get("total", 0):
                    break

    @staticmethod
    def _to_doc(base: str, issue: dict, max_comments: int) -> RawDoc:
        f = issue["fields"]
        key = issue["key"]
        comments = (f.get("comment") or {}).get("comments", [])[-max_comments:]
        links = []
        for link in f.get("issuelinks") or []:
            other = link.get("outwardIssue") or link.get("inwardIssue") or {}
            rel = link.get("type", {}).get("outward" if "outwardIssue" in link else "inward", "")
            if other:
                links.append(f"{rel} {other.get('key')}")
        lines = [
            f"# {key}: {f.get('summary', '')}",
            "",
            f"Type: {(f.get('issuetype') or {}).get('name', '')} | "
            f"Status: {(f.get('status') or {}).get('name', '')} | "
            f"Priority: {(f.get('priority') or {}).get('name', '')} | "
            f"Resolution: {(f.get('resolution') or {}).get('name', 'Unresolved')}",
            f"Components: {', '.join(c['name'] for c in f.get('components') or [])}",
            f"Labels: {', '.join(f.get('labels') or [])}",
            f"Reporter: {_name(f.get('reporter'))} | Assignee: {_name(f.get('assignee'))}",
            f"Created: {f.get('created')} | Resolved: {f.get('resolutiondate') or '-'}",
        ]
        if links:
            lines.append(f"Links: {'; '.join(links)}")
        lines += ["", "## Description", f.get("description") or "(empty)"]
        if comments:
            lines += ["", "## Comments"]
            for c in comments:
                lines.append(f"- **{_name(c.get('author'))}** ({c.get('created', '')[:16]}): {c.get('body', '')}")
        return RawDoc(
            source="jira",
            external_id=key,
            title=f"{key}: {f.get('summary', '')}",
            url=f"{base}/browse/{key}",
            updated_at=_ts(f.get("updated")),
            content="\n".join(lines),
            metadata={
                "project": key.split("-")[0],
                "type": (f.get("issuetype") or {}).get("name"),
                "status": (f.get("status") or {}).get("name"),
                "priority": (f.get("priority") or {}).get("name"),
                "components": [c["name"] for c in f.get("components") or []],
                "labels": f.get("labels") or [],
            },
        )
