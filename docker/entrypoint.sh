#!/bin/sh
# Container entrypoint: optional idempotent schema migration, then the given command.
set -eu

if [ "${AUTO_MIGRATE:-true}" = "true" ]; then
  attempt=1
  until wiki db-init >/dev/null 2>&1; do
    if [ "$attempt" -ge 30 ]; then
      echo "entrypoint: database not reachable after $attempt attempts" >&2
      wiki db-init  # print the real error
      exit 1
    fi
    echo "entrypoint: waiting for database ($attempt)..."
    attempt=$((attempt + 1))
    sleep 2
  done
  echo "entrypoint: database schema ready"
fi

exec "$@"
