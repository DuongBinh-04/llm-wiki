#!/usr/bin/env bash
# Runs once after the Dev Container is created.
set -euo pipefail
cd /workspaces/local-llm-wiki

# Named volumes are created root-owned; hand them to the dev user.
sudo chown -R "$(id -u):$(id -g)" /home/vscode/.venv /home/vscode/.cache /home/vscode/.claude

echo "==> Python dependencies (uv)"
(cd backend && uv sync --frozen)

echo "==> Frontend dependencies (npm)"
(cd frontend && npm ci --no-audit --no-fund)

echo "==> Database schema"
(cd backend && uv run wiki db-init)

if [ ! -f config/sources.yaml ]; then
  cp config/sources.example.yaml config/sources.yaml
  echo "NOTE: created config/sources.yaml from the example; set your spaces/projects."
fi
if [ ! -f .env ]; then
  echo "NOTE: no .env yet. Run: cp env.template .env  and fill in tokens."
fi
echo "==> Ready. Try: make api   (and in another terminal) make ui"
