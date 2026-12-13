"""Connectivity / credential checks for every dependency. Never prints secrets."""
from typing import Callable

import httpx

from .config import settings
from .connectors.base import http_client


def _http_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        r = exc.response
        hint = {
            401: "authentication failed (wrong/expired token or password)",
            403: "authenticated but not allowed (missing permission/role)",
            404: "endpoint not found (check the base URL)",
        }.get(r.status_code, "")
        return f"HTTP {r.status_code} {hint}".strip()
    if isinstance(exc, httpx.ConnectError) and "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return "TLS certificate not trusted: set CA_BUNDLE to the corporate root CA (PEM)"
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def _confluence() -> str:
    s = settings()
    if not (s.confluence_url and s.confluence_pat):
        raise ValueError("CONFLUENCE_URL / CONFLUENCE_PAT not set")
    with http_client(headers={"Authorization": f"Bearer {s.confluence_pat}"}) as c:
        r = c.get(f"{s.confluence_url.rstrip('/')}/rest/api/user/current")
        r.raise_for_status()
        u = r.json()
        if u.get("type") == "anonymous":
            raise ValueError("token not accepted (server treats the request as anonymous)")
        spaces = c.get(f"{s.confluence_url.rstrip('/')}/rest/api/space", params={"limit": 1}).json()
    return f"logged in as {u.get('displayName') or u.get('username')}; spaces visible: {spaces.get('size', '?')}+"


def _jira() -> str:
    s = settings()
    if not (s.jira_url and s.jira_pat):
        raise ValueError("JIRA_URL / JIRA_PAT not set")
    with http_client(headers={"Authorization": f"Bearer {s.jira_pat}"}) as c:
        r = c.get(f"{s.jira_url.rstrip('/')}/rest/api/2/myself")
        r.raise_for_status()
        u = r.json()
        projects = c.get(f"{s.jira_url.rstrip('/')}/rest/api/2/project").json()
    return f"logged in as {u.get('displayName') or u.get('name')}; projects visible: {len(projects)}"


def _servicenow() -> str:
    s = settings()
    if not (s.servicenow_url and s.servicenow_user and s.servicenow_password):
        raise ValueError("SERVICENOW_URL / SERVICENOW_USER / SERVICENOW_PASSWORD not set")
    with http_client(auth=(s.servicenow_user, s.servicenow_password),
                     headers={"Accept": "application/json"}) as c:
        r = c.get(f"{s.servicenow_url.rstrip('/')}/api/now/table/incident",
                  params={"sysparm_limit": 1, "sysparm_fields": "number"})
        if "json" not in r.headers.get("content-type", ""):
            raise ValueError("got an HTML page instead of JSON (SSO redirect?); the account needs "
                             "API/basic-auth access or an OAuth client")
        r.raise_for_status()
        rows = r.json().get("result", [])
    return f"incident table readable; sample: {rows[0]['number'] if rows else '(no rows visible)'}"


def _claude() -> str:
    from .llm import client
    m = client().models.retrieve(settings().wiki_model)
    return f"model {m.id} available"


def _database() -> str:
    from .db import connect
    with connect() as conn:
        n = conn.execute("SELECT count(*) AS n FROM raw_documents").fetchone()["n"]
    return f"connected; raw_documents: {n}"


CHECKS: dict[str, Callable[[], str]] = {
    "database": _database,
    "confluence": _confluence,
    "jira": _jira,
    "servicenow": _servicenow,
    "claude": _claude,
}


def run_checks() -> list[tuple[str, bool, str]]:
    results = []
    for name, fn in CHECKS.items():
        try:
            results.append((name, True, fn()))
        except Exception as exc:
            results.append((name, False, _http_error(exc)))
    return results
