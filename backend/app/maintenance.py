"""Lint (health check) and markdown export of the wiki."""
import re
from collections import defaultdict

from .config import ROOT
from .db import connect


def lint() -> dict:
    with connect() as conn:
        q = lambda sql: conn.execute(sql).fetchall()  # noqa: E731
        return {
            "orphan_pages": q("""SELECT slug, title FROM wiki_pages p WHERE NOT EXISTS
                                 (SELECT 1 FROM wiki_links l WHERE l.to_slug = p.slug) ORDER BY slug"""),
            "missing_pages": q("""SELECT to_slug AS slug, count(*) AS referenced_by FROM wiki_links l
                                  WHERE NOT EXISTS (SELECT 1 FROM wiki_pages p WHERE p.slug = l.to_slug)
                                  GROUP BY to_slug ORDER BY referenced_by DESC"""),
            "pages_without_sources": q("""SELECT slug, title FROM wiki_pages p WHERE NOT EXISTS
                                          (SELECT 1 FROM wiki_page_sources s WHERE s.page_id = p.id)"""),
            "pending_documents": q("""SELECT source, count(*) AS n FROM raw_documents
                                      WHERE compiled_at IS NULL AND compile_error IS NULL GROUP BY source"""),
            "failed_documents": q("""SELECT id, source, external_id, left(compile_error, 200) AS error
                                     FROM raw_documents WHERE compile_error IS NOT NULL"""),
        }


def export_markdown() -> int:
    """Write wiki/<type>/<slug>.md + index.md + log.md (Obsidian-compatible [[links]])."""
    out = ROOT / "wiki"
    with connect() as conn:
        pages = conn.execute("SELECT id, slug, title, page_type, summary, content, updated_at FROM wiki_pages").fetchall()
        sources = defaultdict(list)
        for r in conn.execute("""SELECT s.page_id, d.source, d.external_id, d.url FROM wiki_page_sources s
                                 JOIN raw_documents d ON d.id = s.document_id""").fetchall():
            sources[r["page_id"]].append(r)
        logs = conn.execute("SELECT at, kind, title FROM wiki_log ORDER BY at").fetchall()

    for old in out.glob("*/*.md"):
        old.unlink()
    by_type = defaultdict(list)
    for p in pages:
        d = out / p["page_type"]
        d.mkdir(parents=True, exist_ok=True)
        src = "".join(f"\n  - {s['source']}:{s['external_id']}" for s in sources[p["id"]])
        title = re.sub(r'"', "'", p["title"])
        fm = f'---\ntitle: "{title}"\ntype: {p["page_type"]}\nupdated: {p["updated_at"]:%Y-%m-%d}\nsources:{src or " []"}\n---\n\n'
        (d / f"{p['slug']}.md").write_text(fm + p["content"], encoding="utf-8")
        by_type[p["page_type"]].append(p)

    index = ["# Wiki index", ""]
    for t in sorted(by_type):
        index += [f"## {t}", ""]
        index += [f"- [[{p['slug']}]] — {p['summary']}" for p in sorted(by_type[t], key=lambda p: p["slug"])]
        index.append("")
    (out / "index.md").write_text("\n".join(index), encoding="utf-8")
    (out / "log.md").write_text(
        "# Log\n\n" + "\n".join(f"## [{l['at']:%Y-%m-%d %H:%M}] {l['kind']} | {l['title']}" for l in logs),
        encoding="utf-8",
    )
    return len(pages)
