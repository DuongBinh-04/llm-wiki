# syntax=docker/dockerfile:1.7
#
# Local LLM Wiki — production image (API + built UI + CLI/scheduler).
#   docker build -t local-llm-wiki:latest .
# Corporate TLS inspection: drop the root CA (*.crt, PEM) into docker/certs/ before building.
# Proxy: pass --build-arg HTTPS_PROXY=... (Docker forwards the standard proxy args automatically).

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG NODE_IMAGE=node:22-bookworm-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.12

# ---------------------------------------------------------------- uv binary
FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- frontend build
FROM ${NODE_IMAGE} AS frontend
COPY docker/certs/ /usr/local/share/ca-certificates/corp/
RUN cat /usr/local/share/ca-certificates/corp/*.crt > /tmp/corp-ca.pem 2>/dev/null || true
ENV NODE_EXTRA_CA_CERTS=/tmp/corp-ca.pem
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- python deps + app
FROM ${PYTHON_IMAGE} AS backend
COPY docker/certs/ /usr/local/share/ca-certificates/corp/
RUN update-ca-certificates
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_SYSTEM_CERTS=1 \
    UV_PYTHON_DOWNLOADS=never \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
WORKDIR /app/backend
# Dependencies first (cached layer), then the project itself.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev

# ---------------------------------------------------------------- embedding model (baked in, no runtime download)
FROM backend AS model
ARG EMBED_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
ENV FASTEMBED_CACHE_PATH=/models
RUN /app/backend/.venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('${EMBED_MODEL}')" \
 && chmod -R a+rX /models

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
ARG EMBED_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
ARG VERSION=0.1.0
ARG REVISION=unknown
LABEL org.opencontainers.image.title="local-llm-wiki" \
      org.opencontainers.image.description="LLM-compiled knowledge wiki from Confluence, Jira, ServiceNow and Teams" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

COPY docker/certs/ /usr/local/share/ca-certificates/corp/
RUN update-ca-certificates \
 && groupadd --system --gid 10001 wiki \
 && useradd --system --uid 10001 --gid wiki --home-dir /app --shell /usr/sbin/nologin wiki

ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    FASTEMBED_CACHE_PATH=/models \
    HF_HUB_OFFLINE=1 \
    EMBED_MODEL=${EMBED_MODEL} \
    STATIC_DIR=/app/static \
    AUTO_MIGRATE=true \
    WEB_CONCURRENCY=1

WORKDIR /app
COPY --from=backend --chown=root:root /app/backend /app/backend
COPY --from=model   --chown=root:root /models /models
COPY --from=frontend --chown=root:root /src/dist /app/static
COPY config/ /app/config/
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh \
 && mkdir -p /app/data/teams /app/wiki \
 && chown wiki:wiki /app/data/teams /app/wiki

USER wiki
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
