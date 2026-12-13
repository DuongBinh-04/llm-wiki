# Local LLM Wiki

A local LLM wiki (Karpathy's "LLM Wiki" pattern) for Confluence, Jira, ServiceNow and Teams
incident notes. Claude reads each source **once** and integrates it into cross-linked wiki pages
in PostgreSQL. Questions are answered from those compiled pages, with raw excerpts for detail.

```
 Confluence ─┐                   ┌──────────── PostgreSQL (pgvector) ────────────┐
 Jira ───────┤  sync (REST)      │ layer 1  raw_documents + raw_chunks (vectors) │
 ServiceNow ─┼──────────────────▶│ layer 2  wiki_pages, revisions, links, sources│
 Teams notes ┘                   │          wiki_log, sync_state                 │
                                 └───────────────▲───────────────┬───────────────┘
              compile (Claude + config/wiki_schema.md)           │ hybrid search
                                                                 ▼
                                   FastAPI :8000  /api + built React UI at /
```

| Layer | Where |
|---|---|
| Raw sources (immutable) | `raw_documents`, `raw_chunks` |
| Wiki (LLM-owned) | `wiki_pages` (+ `wiki_revisions`, `wiki_links`, `wiki_page_sources`); `wiki export` writes markdown |
| Schema (rules for the LLM) | [`config/wiki_schema.md`](config/wiki_schema.md) |

**Stack:** Python 3.12 + uv · FastAPI · psycopg 3 · PostgreSQL 17 + pgvector · fastembed (local CPU
embeddings, multilingual MiniLM, 384 dimensions) · Claude API (`claude-opus-5-5`, structured outputs, prompt caching)
· React + Vite · Docker / Dev Container.

## Repository layout

```
backend/            Python package `app` (CLI `wiki`, API, connectors, compiler)
  migrations/       idempotent SQL schema
frontend/           React + Vite UI
config/             sources.example.yaml (→ sources.yaml, git-ignored), wiki_schema.md (LLM rules)
data/teams/         manually collected Teams incident sessions (git-ignored)
docker/             entrypoint.sh, certs/ (corporate root CA, optional)
.devcontainer/      development environment (VS Code / devcontainer CLI)
Dockerfile          production image (multi-stage)
compose.yaml        production stack: db + app (+ scheduler profile)
env.template        configuration template → copy to .env
```

## 1. Configure

```bash
cp env.template .env                              # fill in URLs, tokens; set POSTGRES_PASSWORD (openssl rand -hex 24)
cp config/sources.example.yaml config/sources.yaml   # which spaces / projects to sync
```

| Variable | How to get it |
|---|---|
| `CONFLUENCE_PAT` | your Confluence → avatar → Profile → **Personal Access Tokens** → Create |
| `JIRA_PAT` | your Jira → avatar → Profile → **Personal Access Tokens** → Create |
| `SERVICENOW_URL/USER/PASSWORD` | an account with read access to the `incident` table (Table API) |
| `ANTHROPIC_API_KEY` | Claude Console. Confirm that company policy allows sending this internal data to the Claude API. |

What to sync: `config/sources.yaml` (copied from [`config/sources.example.yaml`](config/sources.example.yaml)). **Start small** (one space, one project,
about 50 incidents), review the pages, tune `config/wiki_schema.md`, then widen the scope.
Teams sessions: copy [`data/teams/_TEMPLATE.md`](data/teams/_TEMPLATE.md) to `data/teams/<date>-<topic>.md`.

**Corporate network:** if you see `CERTIFICATE_VERIFY_FAILED`, put the corporate root CA (PEM,
`.crt`) into [`docker/certs/`](docker/certs/) (git-ignored) and rebuild. Both the production image and the Dev Container trust it.
Proxy: `docker build --build-arg HTTPS_PROXY=...`, and set `HTTPS_PROXY`/`NO_PROXY` in `.env` for runtime.

## 2. Develop: Dev Container

Requirements: Docker in WSL, VS Code with the **Dev Containers** extension.

1. `code /home/tom/Repo/local-llm-wiki` → **Reopen in Container**.
2. First start: builds the image (Python 3.12, uv, Node 22, make, psql, Docker CLI) and starts its own
   PostgreSQL. `post-create.sh` then installs dependencies and creates the schema.
3. Work:
   ```bash
   make help
   make sync SRC=teams     # pull sources
   make compile N=5        # Claude compiles pending docs
   make api                # terminal 1 → http://localhost:8000/docs
   make ui                 # terminal 2 → http://localhost:5173 (hot reload)
   ```

The dev database is separate from production (`devdb` volume, user/password `wiki`/`wiki`, host `db`).
The SQLTools extension is preconfigured to connect to it.

## 3. Run: Docker (production)

```bash
make build                 # docker compose build → image local-llm-wiki:latest
make up                    # db + app; UI/API on http://127.0.0.1:8000
make scheduler             # optional: sync + compile + export every SYNC_INTERVAL seconds
make prod-sync SRC=jira    # or run on demand
make prod-compile N=10
make logs / make ps / make down
```

Image design:
- Multi-stage build. The final image contains no Node, no build tools and no secrets.
- The embedding model is baked in, so containers start and run offline (`HF_HUB_OFFLINE=1`).
- Runs as non-root user `wiki` (uid 10001) with a read-only root filesystem, `no-new-privileges`,
  all capabilities dropped, and a memory limit.
- `HEALTHCHECK` on `/healthz` (checks DB connectivity). The scheduler waits until the app is healthy.
- The schema migrates automatically on start (`AUTO_MIGRATE=true`, idempotent).
- PostgreSQL is not published to the host. The UI binds to `127.0.0.1` by default; set
  `WIKI_BIND=0.0.0.0` to expose it on the LAN, ideally behind a reverse proxy with TLS + SSO.
- `config/` is mounted read-only, so schema and source changes need only `docker compose restart`, not a rebuild.
- Logs rotate (json-file, 5 × 10 MB). OCI labels include version and git revision.

Ship the image to another machine or registry:
```bash
docker save local-llm-wiki:latest | gzip > local-llm-wiki.tar.gz      # offline transfer
docker tag local-llm-wiki:latest <registry>/local-llm-wiki:0.1.0 && docker push <registry>/local-llm-wiki:0.1.0
```
On the target machine you need `compose.yaml`, `.env`, `config/`, and `data/teams/`. Then set
`WIKI_IMAGE`/`WIKI_VERSION` in `.env` and run `docker compose up -d`.

### Operations
| Task | Command |
|---|---|
| Backup | `make backup` → `backups/llmwiki-<timestamp>.dump` (pg_dump custom format) |
| Restore | `make restore FILE=backups/llmwiki-....dump` |
| DB shell | `make psql` |
| Markdown copy of the wiki | `make prod-export` → `./wiki/` (Obsidian-compatible) |
| Upgrade | `git pull && make build && make up` (the schema migrates on start) |

Note: `POSTGRES_PASSWORD` is applied only when the `pgdata` volume is first created. To change it
later, use `ALTER USER` in `make psql`.

## How compile works
For each pending document (new or changed since last compile):
1. Collect context: the page index, the pages this document already fed, and the top hybrid-search matches.
2. Claude, guided by `wiki_schema.md` (cached system prompt), returns structured JSON: the full new
   content of every page it creates or updates, plus notes about contradictions or skipped content.
3. Apply in one transaction: keep the old version in `wiki_revisions`, re-embed, store `[[links]]` and
   page-to-source traceability, log to `wiki_log`.
4. On failure the error is stored on the document (`wiki lint` lists it). It is retried only when the
   source changes or you run `wiki compile --retry-failed`.

Cost control: `compile --limit` / `COMPILE_LIMIT`, and `WIKI_EFFORT` (low/medium/high).
Documents that fail (see `make lint` / the Status page) are not retried automatically; after fixing
the cause run `wiki compile --retry-failed`.

## Notes
- Changing `EMBED_MODEL` requires a matching `EMBED_DIM` and a fresh database. For the image, also
  rebuild with `--build-arg EMBED_MODEL=...`.
- `.env`, `wiki/*`, `data/teams/*` and `backups/` are git-ignored, and `.dockerignore` keeps them out of images.
