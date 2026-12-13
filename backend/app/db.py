from contextlib import contextmanager
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import settings

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@contextmanager
def connect():
    with psycopg.connect(settings().database_url, row_factory=dict_row) as conn:
        register_vector(conn)
        yield conn


def init_db() -> None:
    dim = settings().embed_dim
    # Extension must exist before register_vector can look up the type.
    with psycopg.connect(settings().database_url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        for f in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(f.read_text().replace("vector(384)", f"vector({dim})"))


def log(conn, kind: str, title: str, detail: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO wiki_log (kind, title, detail) VALUES (%s, %s, %s)",
        (kind, title, Jsonb(detail or {})),
    )
