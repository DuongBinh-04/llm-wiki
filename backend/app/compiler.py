"""Compile raw documents into wiki pages (layer 2) with Claude."""
import re
from typing import Literal

from pydantic import BaseModel, Field

from .db import connect, log
from .embeddings import embed, embed_one
from .llm import cached_system, check_stop, client, common_params
from .search import search_pages

PageType = Literal["system", "service", "incident", "runbook", "concept", "team", "tool"]
LINK_RE = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)\]\]")
SLUG_RE = re.compile(r"[^a-z0-9-]+")
MAX_SOURCE_CHARS = 60_000
INDEX_LIMIT = 800


class PageEdit(BaseModel):
    slug: str = Field(description="kebab-case slug; reuse an existing slug to update that page")
    title: str
    page_type: PageType
    summary: str = Field(description="one-sentence summary for the index")
    content: str = Field(description="complete markdown of the page after this edit")
    reason: str = Field(description="what changed and why, one sentence")


class CompileResult(BaseModel):
    pages: list[PageEdit]
    notes: str = Field(description="contradictions found, skipped content, or why nothing changed")


def _slugify(s: str) -> str:
    return SLUG_RE.sub("-", s.lower()).strip("-")[:80] or "untitled"


def _context(conn, doc: dict) -> tuple[str, list[dict]]:
    """Index of all pages + full text of the most relevant ones."""
    index = conn.execute(
        "SELECT slug, title, page_type, summary FROM wiki_pages ORDER BY updated_at DESC LIMIT %s",
        (INDEX_LIMIT,),
    ).fetchall()
    probe = f"{doc['title']}\n{doc['content'][:3000]}"
    related = search_pages(probe, k=6, conn=conn, embedding=embed_one(probe))
    already = conn.execute(
        """SELECT p.slug, p.title, p.page_type, p.summary, p.content FROM wiki_pages p
           JOIN wiki_page_sources s ON s.page_id = p.id WHERE s.document_id = %s""",
        (doc["id"],),
    ).fetchall()
    seen, pages = set(), []
    for p in already + related:
        if p["slug"] not in seen:
            seen.add(p["slug"])
            pages.append(p)
    index_md = "\n".join(f"- [[{p['slug']}]] ({p['page_type']}) {p['title']} — {p['summary']}" for p in index)
    return index_md or "(wiki is empty)", pages[:8]


def _prompt(doc: dict, index_md: str, pages: list[dict]) -> str:
    content = doc["content"]
    if len(content) > MAX_SOURCE_CHARS:
        content = content[:MAX_SOURCE_CHARS] + "\n\n[... source truncated for length ...]"
    rel = "\n\n".join(
        f'<page slug="{p["slug"]}" type="{p["page_type"]}" title="{p["title"]}">\n{p["content"]}\n</page>'
        for p in pages
    ) or "(none)"
    return f"""<wiki_index>
{index_md}
</wiki_index>

<relevant_existing_pages>
{rel}
</relevant_existing_pages>

<new_source source="{doc['source']}" id="{doc['external_id']}" url="{doc['url'] or ''}">
{content}
</new_source>

Integrate this source into the wiki following the schema. Return every page you create or change,
each with its complete new content. Cite this source as (src: {doc['source']} {doc['external_id']})."""


def _apply(conn, doc: dict, result: CompileResult) -> list[str]:
    slugs = []
    edits = [e for e in result.pages if e.content.strip()]
    vectors = embed([f"{e.title}\n{e.summary}\n{e.content[:4000]}" for e in edits])
    for e, vec in zip(edits, vectors):
        slug = _slugify(e.slug)
        old = conn.execute("SELECT id, content FROM wiki_pages WHERE slug = %s", (slug,)).fetchone()
        if old:
            conn.execute(
                "INSERT INTO wiki_revisions (page_id, content, reason, source_document_id) VALUES (%s, %s, %s, %s)",
                (old["id"], old["content"], "before: " + e.reason, doc["id"]),
            )
        page_id = conn.execute(
            """INSERT INTO wiki_pages (slug, title, page_type, summary, content, embedding)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (slug) DO UPDATE SET title = EXCLUDED.title, page_type = EXCLUDED.page_type,
                   summary = EXCLUDED.summary, content = EXCLUDED.content,
                   embedding = EXCLUDED.embedding, updated_at = now()
               RETURNING id""",
            (slug, e.title, e.page_type, e.summary, e.content, vec),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO wiki_page_sources (page_id, document_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (page_id, doc["id"]),
        )
        conn.execute("DELETE FROM wiki_links WHERE from_page_id = %s", (page_id,))
        links = {l for l in LINK_RE.findall(e.content) if l != slug}
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO wiki_links (from_page_id, to_slug) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                [(page_id, l) for l in links],
            )
        slugs.append(slug)
    return slugs


def compile_document(conn, doc: dict) -> dict:
    index_md, pages = _context(conn, doc)
    with client().beta.messages.stream(
        **common_params(),
        max_tokens=64000,
        system=cached_system(),
        messages=[{"role": "user", "content": _prompt(doc, index_md, pages)}],
        output_format=CompileResult,
    ) as stream:
        message = stream.get_final_message()
    check_stop(message)
    result: CompileResult = message.parsed_output
    slugs = _apply(conn, doc, result)
    conn.execute(
        "UPDATE raw_documents SET compiled_at = now(), compile_error = NULL WHERE id = %s", (doc["id"],)
    )
    log(conn, "compile", doc["title"], {
        "document_id": doc["id"], "pages": slugs, "notes": result.notes,
        "usage": {"input": message.usage.input_tokens, "output": message.usage.output_tokens,
                  "cache_read": message.usage.cache_read_input_tokens},
    })
    return {"pages": slugs, "notes": result.notes}


def compile_pending(limit: int = 20, source: str | None = None, retry_failed: bool = False,
                    echo=print) -> int:
    """Compile documents one at a time, oldest first. Each document is its own transaction.

    Failed documents are skipped unless retry_failed: a document that always fails (refusal,
    max_tokens) would otherwise cost a full model call on every scheduler run.
    """
    done = 0
    with connect() as conn:
        docs = conn.execute(
            """SELECT id, source, external_id, title, url, content FROM raw_documents
               WHERE compiled_at IS NULL AND (%(src)s::text IS NULL OR source = %(src)s)
                 AND (%(retry)s OR compile_error IS NULL)
               ORDER BY source_updated_at NULLS LAST, id LIMIT %(n)s""",
            {"src": source, "n": limit, "retry": retry_failed},
        ).fetchall()
        for doc in docs:
            echo(f"compiling {doc['source']} {doc['title'][:80]} ...")
            try:
                out = compile_document(conn, doc)
                conn.commit()
                echo(f"  -> {', '.join(out['pages']) or '(no page changes)'}")
                if out["notes"]:
                    echo(f"     notes: {out['notes'][:300]}")
                done += 1
            except Exception as exc:  # keep going; record the error on the document
                conn.rollback()
                conn.execute("UPDATE raw_documents SET compile_error = %s WHERE id = %s", (str(exc)[:2000], doc["id"]))
                conn.commit()
                echo(f"  !! failed: {exc}")
    return done
