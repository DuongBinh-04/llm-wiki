"""Pull raw documents from a source into Postgres (layer 1) and index their chunks."""
import hashlib
from datetime import datetime

from psycopg.types.json import Jsonb

from .connectors import CONNECTORS
from .connectors.base import RawDoc
from .db import connect, log
from .embeddings import chunk_text, embed


def _hash(doc: RawDoc) -> str:
    return hashlib.sha256(f"{doc.title}\n{doc.content}".encode()).hexdigest()


def _upsert(conn, doc: RawDoc) -> str:
    """Returns 'new', 'updated' or 'unchanged'."""
    h = _hash(doc)
    row = conn.execute(
        "SELECT id, content_hash FROM raw_documents WHERE source = %s AND external_id = %s",
        (doc.source, doc.external_id),
    ).fetchone()
    if row and row["content_hash"] == h:
        return "unchanged"

    doc_id = conn.execute(
        """
        INSERT INTO raw_documents (source, external_id, title, url, content, metadata,
                                   content_hash, source_updated_at, compiled_at, compile_error)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, NULL)
        ON CONFLICT (source, external_id) DO UPDATE SET
            title = EXCLUDED.title, url = EXCLUDED.url, content = EXCLUDED.content,
            metadata = EXCLUDED.metadata, content_hash = EXCLUDED.content_hash,
            source_updated_at = EXCLUDED.source_updated_at, ingested_at = now(),
            compiled_at = NULL, compile_error = NULL
        RETURNING id
        """,
        (doc.source, doc.external_id, doc.title, doc.url, doc.content, Jsonb(doc.metadata),
         h, doc.updated_at),
    ).fetchone()["id"]

    chunks = chunk_text(doc.content)
    conn.execute("DELETE FROM raw_chunks WHERE document_id = %s", (doc_id,))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO raw_chunks (document_id, chunk_index, content, embedding) VALUES (%s, %s, %s, %s)",
            [(doc_id, i, c, e) for i, (c, e) in enumerate(zip(chunks, embed(chunks)))],
        )
    return "updated" if row else "new"


def sync(source: str, full: bool = False, echo=print) -> dict:
    connector = CONNECTORS[source]
    stats = {"new": 0, "updated": 0, "unchanged": 0}
    with connect() as conn:
        row = conn.execute("SELECT cursor FROM sync_state WHERE source = %s", (source,)).fetchone()
        since: datetime | None = None if full or not row else row["cursor"]
        cursor = since
        for doc in connector.fetch(since):
            result = _upsert(conn, doc)
            stats[result] += 1
            if doc.updated_at and (cursor is None or doc.updated_at > cursor):
                cursor = doc.updated_at
            conn.commit()  # commit per doc so a failure mid-sync keeps progress
            if result != "unchanged":
                echo(f"  [{result}] {doc.source} {doc.title[:90]}")
        conn.execute(
            """INSERT INTO sync_state (source, cursor) VALUES (%s, %s)
               ON CONFLICT (source) DO UPDATE SET cursor = EXCLUDED.cursor, updated_at = now()""",
            (source, cursor),
        )
        log(conn, "ingest", f"sync {source}", stats)
    return stats
