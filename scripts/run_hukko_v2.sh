#!/bin/sh
# Production run of the new Hukko (Django + Celery + Next.js) behind the Cloudflare tunnel.
#   scripts/run_hukko_v2.sh api   → Celery worker + gunicorn on 127.0.0.1:8001
#   scripts/run_hukko_v2.sh web   → Next.js on 127.0.0.1:8000 (the tunnel's target)
# Secrets (DATABASE_URL, API keys) come from the git-ignored .env, never from this file.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PUBLIC_URL=https://hukko.app FRONTEND_URL=https://hukko.app OPERATOR_NAME=Hukko
export REELPILOT_DATA="$HOME/.reelpilot" REQUIRE_POSTGRES=1
export PADDLE_PRICE_CREATOR=pri_01m891jxjrav949hhqbnk596cc PADDLE_PRICE_PRO=pri_01m891kczaps95ztycht4ctqjs
export PADDLE_PRICE_CREATOR_YEAR=pri_01m894yqpvkma0fde0r549rywv PADDLE_PRICE_PRO_YEAR=pri_01m894z1yfzvzty5gdtznppe7w
PY="$ROOT/src/reelpilot/.venv/bin"

case "$1" in
  api)
    cd "$ROOT/src/hukko/backend"
    "$PY/python" manage.py migrate --noinput -v0
    "$PY/celery" -A hukko_api worker -l info --concurrency 1 &
    WORKER=$!
    trap 'kill $WORKER 2>/dev/null' EXIT INT TERM
    "$PY/gunicorn" hukko_api.wsgi -b 127.0.0.1:8001 -w 3 --timeout 300 --access-logfile -
    ;;
  web)
    export PATH="$HOME/.nvm/versions/node/v20.19.0/bin:$PATH" BACKEND_URL=http://127.0.0.1:8001
    cd "$ROOT/src/hukko/frontend"
    node node_modules/next/dist/bin/next build
    exec node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 8000
    ;;
  *) echo "usage: $0 api|web"; exit 2 ;;
esac
