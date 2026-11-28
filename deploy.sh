#!/bin/sh
set -eu
cd -P -- "$(dirname -- "$0")"
case "${1:-}" in
    --update)
        git pull --ff-only
        exec docker compose up -d --build --no-deps --wait app
        ;;
    --check-ai)
        exec docker compose exec -T app python -m ai_review
        ;;
esac
if ! command -v python3 >/dev/null 2>&1; then
    echo 'Для мастера установки требуется Python 3.' >&2
    exit 1
fi
exec python3 ./setup_env.py "$@"
