"""ServiceNow Table API + basic auth."""
from datetime import datetime, timezone
from typing import Iterator

from ..config import settings, sources_config
from .base import RawDoc, http_client, start_from

FIELDS = (
    "sys_id,number,short_description,description,state,priority,impact,urgency,category,"
    "subcategory,cmdb_ci,business_service,assignment_group,assigned_to,opened_at,resolved_at,"
    "closed_at,close_code,close_notes,work_notes,comments,sys_updated_on"
)


def _v(rec: dict, field: str, display: bool = True) -> str:
    """With sysparm_display_value=all every field is {display_value, value}."""
    val = rec.get(field)
    if isinstance(val, dict):
        return (val.get("display_value") if display else val.get("value")) or ""
    return val or ""


class ServiceNowConnector:
    name = "servicenow"

    def fetch(self, since: datetime | None) -> Iterator[RawDoc]:
        cfg = sources_config().get("servicenow", {})
        s = settings()
        if not (s.servicenow_url and s.servicenow_user and s.servicenow_password):
            raise ValueError("SERVICENOW_URL / SERVICENOW_USER / SERVICENOW_PASSWORD not set in .env")

        table = cfg.get("table", "incident")
        parts = [cfg["query"]] if cfg.get("query") else []
        start = start_from(since, cfg.get("since"))
        if start:
            parts.append(
                f"sys_updated_on>=javascript:gs.dateGenerate('{start:%Y-%m-%d}','{start:%H:%M:%S}')"
            )
        query = "^".join(parts) + "^ORDERBYsys_created_on"  # stable under edits (offset paging)

        base = s.servicenow_url.rstrip("/")
        limit = 100
        with http_client(auth=(s.servicenow_user, s.servicenow_password),
                         headers={"Accept": "application/json"}) as client:
            offset = 0
            while True:
                r = client.get(
                    f"{base}/api/now/table/{table}",
                    params={
                        "sysparm_query": query,
                        "sysparm_fields": FIELDS,
                        "sysparm_display_value": "all",
                        "sysparm_exclude_reference_link": "true",
                        "sysparm_limit": limit,
                        "sysparm_offset": offset,
                    },
                )
                r.raise_for_status()
                rows = r.json().get("result", [])
                for rec in rows:
                    yield self._to_doc(base, table, rec)
                if len(rows) < limit:
                    break
                offset += limit

    @staticmethod
    def _to_doc(base: str, table: str, rec: dict) -> RawDoc:
        number = _v(rec, "number")
        updated_raw = _v(rec, "sys_updated_on", display=False)  # UTC "YYYY-MM-DD HH:MM:SS"
        updated = (
            datetime.strptime(updated_raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            if updated_raw else None
        )
        lines = [
            f"# {number}: {_v(rec, 'short_description')}",
            "",
            f"State: {_v(rec, 'state')} | Priority: {_v(rec, 'priority')} | "
            f"Impact: {_v(rec, 'impact')} | Urgency: {_v(rec, 'urgency')}",
            f"Category: {_v(rec, 'category')} / {_v(rec, 'subcategory')}",
            f"CI: {_v(rec, 'cmdb_ci')} | Service: {_v(rec, 'business_service')}",
            f"Assignment group: {_v(rec, 'assignment_group')} | Assigned to: {_v(rec, 'assigned_to')}",
            f"Opened: {_v(rec, 'opened_at')} | Resolved: {_v(rec, 'resolved_at') or '-'} | "
            f"Closed: {_v(rec, 'closed_at') or '-'}",
            "",
            "## Description",
            _v(rec, "description") or "(empty)",
            "",
            "## Resolution",
            f"Close code: {_v(rec, 'close_code') or '-'}",
            _v(rec, "close_notes") or "(none)",
        ]
        if _v(rec, "work_notes"):
            lines += ["", "## Work notes", _v(rec, "work_notes")]
        if _v(rec, "comments"):
            lines += ["", "## Comments", _v(rec, "comments")]
        sys_id = _v(rec, "sys_id", display=False)
        return RawDoc(
            source="servicenow",
            external_id=number,
            title=f"{number}: {_v(rec, 'short_description')}",
            url=f"{base}/nav_to.do?uri={table}.do?sys_id={sys_id}",
            updated_at=updated,
            content="\n".join(lines),
            metadata={
                "state": _v(rec, "state"),
                "priority": _v(rec, "priority"),
                "ci": _v(rec, "cmdb_ci"),
                "assignment_group": _v(rec, "assignment_group"),
            },
        )
