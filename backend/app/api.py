from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import settings
from .db import connect
from .maintenance import lint
from .qa import ask
from .search import search_chunks, search_pages

app = FastAPI(title="Local LLM Wiki")


class AskRequest(BaseModel):
    question: str


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Liveness + DB readiness for container health checks."""
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except Exception as exc:
        return JSONResponse({"status": "error", "db": str(exc)[:200]}, status_code=503)
    return {"status": "ok"}


@app.get("/api/stats")
def stats():
    with connect() as conn:
        docs = conn.execute(
            """SELECT source, count(*) AS total, count(compiled_at) AS compiled,
                      count(compile_error) AS failed FROM raw_documents GROUP BY source ORDER BY source"""
        ).fetchall()
        pages = conn.execute(
            "SELECT page_type, count(*) AS n FROM wiki_pages GROUP BY page_type ORDER BY page_type"
        ).fetchall()
        syncs = conn.execute("SELECT source, cursor, updated_at FROM sync_state ORDER BY source").fetchall()
    return {"documents": docs, "pages": pages, "sync": syncs}


@app.get("/api/pages")
def list_pages(q: str | None = None, page_type: str | None = None, limit: int = 200):
    if q:
        rows = search_pages(q, k=min(limit, 50))
        return [{k: r[k] for k in ("slug", "title", "page_type", "summary", "updated_at")} for r in rows
                if not page_type or r["page_type"] == page_type]
    with connect() as conn:
        return conn.execute(
            """SELECT slug, title, page_type, summary, updated_at FROM wiki_pages
               WHERE %(t)s::text IS NULL OR page_type = %(t)s ORDER BY updated_at DESC LIMIT %(n)s""",
            {"t": page_type, "n": limit},
        ).fetchall()


@app.get("/api/pages/{slug}")
def get_page(slug: str):
    with connect() as conn:
        page = conn.execute(
            "SELECT id, slug, title, page_type, summary, content, created_at, updated_at FROM wiki_pages WHERE slug = %s",
            (slug,),
        ).fetchone()
        if not page:
            raise HTTPException(404, "Page not found")
        sources = conn.execute(
            """SELECT d.id, d.source, d.external_id, d.title, d.url FROM wiki_page_sources s
               JOIN raw_documents d ON d.id = s.document_id WHERE s.page_id = %s ORDER BY d.source""",
            (page["id"],),
        ).fetchall()
        backlinks = conn.execute(
            """SELECT p.slug, p.title FROM wiki_links l JOIN wiki_pages p ON p.id = l.from_page_id
               WHERE l.to_slug = %s ORDER BY p.title""",
            (slug,),
        ).fetchall()
        revisions = conn.execute(
            "SELECT id, reason, created_at FROM wiki_revisions WHERE page_id = %s ORDER BY created_at DESC",
            (page["id"],),
        ).fetchall()
        existing = {r["slug"] for r in conn.execute("SELECT slug FROM wiki_pages").fetchall()}
    page.pop("id")
    return {**page, "sources": sources, "backlinks": backlinks, "revisions": revisions,
            "existing_slugs": sorted(existing)}


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: int):
    with connect() as conn:
        doc = conn.execute(
            """SELECT id, source, external_id, title, url, content, metadata, source_updated_at,
                      ingested_at, compiled_at, compile_error FROM raw_documents WHERE id = %s""",
            (doc_id,),
        ).fetchone()
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


@app.get("/api/search")
def search(q: str, k: int = 10):
    return {
        "pages": [{k_: r[k_] for k_ in ("slug", "title", "page_type", "summary")} for r in search_pages(q, k)],
        "chunks": [{k_: r[k_] for k_ in ("document_id", "source", "external_id", "title", "url", "content")}
                   for r in search_chunks(q, k)],
    }


@app.post("/api/ask")
async def ask_endpoint(req: AskRequest):
    if not req.question.strip():
        raise HTTPException(400, "Empty question")
    return await run_in_threadpool(ask, req.question)


@app.get("/api/log")
def get_log(limit: int = 100):
    with connect() as conn:
        return conn.execute("SELECT at, kind, title, detail FROM wiki_log ORDER BY at DESC LIMIT %s", (limit,)).fetchall()


@app.get("/api/lint")
def get_lint():
    return lint()


# Built React UI (frontend/dist), served from the same origin. Mounted last so /api wins.
if settings().static_path.is_dir():
    app.mount("/", StaticFiles(directory=settings().static_path, html=True), name="ui")
