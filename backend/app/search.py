"""Hybrid search (pgvector cosine + Postgres full-text), merged with reciprocal rank fusion."""
from .db import connect
from .embeddings import embed_one

_PAGES_SQL = """
WITH q AS (SELECT websearch_to_tsquery('simple', %(q)s) AS tsq),
v AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(e)s) AS r
    FROM wiki_pages WHERE embedding IS NOT NULL
    ORDER BY embedding <=> %(e)s LIMIT 40
),
t AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, q.tsq) DESC) AS r
    FROM wiki_pages, q WHERE tsv @@ q.tsq
    ORDER BY ts_rank_cd(tsv, q.tsq) DESC LIMIT 40
)
SELECT p.id, p.slug, p.title, p.page_type, p.summary, p.content, p.updated_at,
       sum(1.0 / (60 + x.r)) AS score
FROM (SELECT * FROM v UNION ALL SELECT * FROM t) x JOIN wiki_pages p USING (id)
GROUP BY p.id ORDER BY score DESC LIMIT %(k)s
"""

_CHUNKS_SQL = """
WITH q AS (SELECT websearch_to_tsquery('simple', %(q)s) AS tsq),
v AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(e)s) AS r
    FROM raw_chunks WHERE embedding IS NOT NULL
    ORDER BY embedding <=> %(e)s LIMIT 60
),
t AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, q.tsq) DESC) AS r
    FROM raw_chunks, q WHERE tsv @@ q.tsq
    ORDER BY ts_rank_cd(tsv, q.tsq) DESC LIMIT 60
)
SELECT c.id, c.content, d.id AS document_id, d.source, d.external_id, d.title, d.url,
       sum(1.0 / (60 + x.r)) AS score
FROM (SELECT * FROM v UNION ALL SELECT * FROM t) x
JOIN raw_chunks c USING (id) JOIN raw_documents d ON d.id = c.document_id
GROUP BY c.id, d.id ORDER BY score DESC LIMIT %(k)s
"""


def search_pages(query: str, k: int = 8, conn=None, embedding=None) -> list[dict]:
    e = embedding if embedding is not None else embed_one(query)
    if conn is not None:
        return conn.execute(_PAGES_SQL, {"q": query, "e": e, "k": k}).fetchall()
    with connect() as c:
        return c.execute(_PAGES_SQL, {"q": query, "e": e, "k": k}).fetchall()


def search_chunks(query: str, k: int = 8, conn=None, embedding=None) -> list[dict]:
    e = embedding if embedding is not None else embed_one(query)
    if conn is not None:
        return conn.execute(_CHUNKS_SQL, {"q": query, "e": e, "k": k}).fetchall()
    with connect() as c:
        return c.execute(_CHUNKS_SQL, {"q": query, "e": e, "k": k}).fetchall()
