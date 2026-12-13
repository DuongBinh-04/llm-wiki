-- Idempotent schema. Vector dimension must match EMBED_DIM (default 384).
CREATE EXTENSION IF NOT EXISTS vector;

-- Layer 1: raw sources (immutable copies of what we pulled)
CREATE TABLE IF NOT EXISTS raw_documents (
    id                BIGSERIAL PRIMARY KEY,
    source            TEXT NOT NULL,              -- confluence | jira | servicenow | teams
    external_id       TEXT NOT NULL,              -- page id, issue key, incident number, file name
    title             TEXT NOT NULL,
    url               TEXT,
    content           TEXT NOT NULL,              -- normalized markdown/plain text
    metadata          JSONB NOT NULL DEFAULT '{}',
    content_hash      TEXT NOT NULL,
    source_updated_at TIMESTAMPTZ,
    ingested_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    compiled_at       TIMESTAMPTZ,                -- NULL = needs (re)compiling into the wiki
    compile_error     TEXT,
    UNIQUE (source, external_id)
);
CREATE INDEX IF NOT EXISTS raw_documents_pending ON raw_documents (ingested_at) WHERE compiled_at IS NULL;

CREATE TABLE IF NOT EXISTS raw_chunks (
    id          BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES raw_documents(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content     TEXT NOT NULL,
    embedding   vector(384),
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    UNIQUE (document_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS raw_chunks_embedding ON raw_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS raw_chunks_tsv ON raw_chunks USING gin (tsv);

-- Layer 2: the wiki (LLM-owned pages)
CREATE TABLE IF NOT EXISTS wiki_pages (
    id         BIGSERIAL PRIMARY KEY,
    slug       TEXT NOT NULL UNIQUE,
    title      TEXT NOT NULL,
    page_type  TEXT NOT NULL,                     -- system | service | incident | runbook | concept | team | tool
    summary    TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL,
    embedding  vector(384),
    tsv        tsvector GENERATED ALWAYS AS (
                   setweight(to_tsvector('simple', title), 'A') ||
                   setweight(to_tsvector('simple', summary), 'B') ||
                   setweight(to_tsvector('simple', content), 'C')) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS wiki_pages_embedding ON wiki_pages USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS wiki_pages_tsv ON wiki_pages USING gin (tsv);

CREATE TABLE IF NOT EXISTS wiki_revisions (
    id                 BIGSERIAL PRIMARY KEY,
    page_id            BIGINT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
    content            TEXT NOT NULL,
    reason             TEXT,
    source_document_id BIGINT REFERENCES raw_documents(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Which raw documents back which page (traceability)
CREATE TABLE IF NOT EXISTS wiki_page_sources (
    page_id     BIGINT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL REFERENCES raw_documents(id) ON DELETE CASCADE,
    PRIMARY KEY (page_id, document_id)
);

-- [[slug]] links between pages (to_slug may not exist yet = missing page)
CREATE TABLE IF NOT EXISTS wiki_links (
    from_page_id BIGINT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
    to_slug      TEXT NOT NULL,
    PRIMARY KEY (from_page_id, to_slug)
);
CREATE INDEX IF NOT EXISTS wiki_links_to ON wiki_links (to_slug);

-- Append-only activity log (ingest / compile / query / lint)
CREATE TABLE IF NOT EXISTS wiki_log (
    id     BIGSERIAL PRIMARY KEY,
    at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind   TEXT NOT NULL,
    title  TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'
);

-- Incremental sync cursors per source
CREATE TABLE IF NOT EXISTS sync_state (
    source     TEXT PRIMARY KEY,
    cursor     TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
