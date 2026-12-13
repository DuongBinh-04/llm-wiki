# Development image: Python 3.12 + uv + make + psql. Node 22 and Docker CLI come from features.
FROM ghcr.io/astral-sh/uv:0.13.12 AS uv

FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# Corporate root CA (optional): same docker/certs/ folder as the production image
COPY docker/certs/ /usr/local/share/ca-certificates/corp/
# The base image ships a yarn apt repo with an expired key; drop it (yarn is not needed).
RUN rm -f /etc/apt/sources.list.d/yarn.list \
 && update-ca-certificates \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends make postgresql-client \
 && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /uvx /usr/local/bin/

ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt \
    UV_SYSTEM_CERTS=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
