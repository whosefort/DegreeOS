#!/bin/sh
set -eu
cd -P -- "$(dirname -- "$0")"
if ! command -v python3 >/dev/null 2>&1; then
    echo 'Для мастера установки требуется Python 3.' >&2
    exit 1
fi
exec python3 ./setup_env.py "$@"
