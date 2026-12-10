#!/bin/sh
# Explicit local actions only. No automatic migration, deployment or publication.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"
compose() {
    docker compose --env-file .env -f deploy/poc/compose.yaml -p kb_kk_poc "$@"
}
case "${1:-help}" in
    prepare)
        command -v openssl >/dev/null
        command -v python3 >/dev/null
        if [ -e .env ] || [ -e tls ]; then
            echo 'Refusing to overwrite .env or tls; inspect existing local state.' >&2
            exit 1
        fi
        umask 077
        python3 - <<'PY'
import secrets
with open('.env', 'x') as stream:
    stream.write('DB_PASSWORD=' + secrets.token_hex(32) + '\n')
PY
        mkdir tls
        openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
            -keyout tls/key.pem -out tls/cert.pem -subj /CN=localhost \
            -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1'
        ;;
    build) compose build app ;;
    schema)
        # Explicit empty-volume initialization via Compose. Never reapply SQL.
        compose up -d --wait db
        empty=$(compose exec -T db psql -XAt -U kb_poc -d kb_poc -v ON_ERROR_STOP=1 \
            -c 'BEGIN READ ONLY; SELECT NOT EXISTS (SELECT 1 FROM public.users) AND NOT EXISTS (SELECT 1 FROM public.spaces) AND NOT EXISTS (SELECT 1 FROM public.pages); ROLLBACK;' -q)
        if [ "$empty" != t ]; then
            echo 'Refusing first-start setup on a database with existing user content.' >&2
            exit 1
        fi
        ;;
    admin)
        # Same interactive bootstrap as the root Compose; no piped passwords.
        compose run --rm --no-deps app python -m deploy.create_admin
        ;;
    start) compose up -d ;;
    stop) compose stop ;;
    *) echo 'From integrated-kb/: sh deploy/poc/local.sh {prepare|build|schema|admin|start|stop}' ;;
esac
