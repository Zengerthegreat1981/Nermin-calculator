#!/usr/bin/env bash
# Install or update the app on the server. Run from the project folder as a user with docker and sudo:
#   bash deploy/server-install.sh
# Safe to re-run: it keeps the existing secrets, database and nginx site.
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${SITE_HOST:-nermin-calculator.projectspace.site}"
PORT="${WEB_PORT:-8090}"
ENV_FILE=deploy/.env
dc() { docker compose -f deploy/compose.yml --env-file "$ENV_FILE" "$@"; }

if [ ! -f "$ENV_FILE" ]; then
  if ss -ltn | grep -q ":${PORT} "; then
    echo "Port ${PORT} is already used. Re-run with another one: WEB_PORT=8095 bash deploy/server-install.sh"
    exit 1
  fi
  (
    umask 077
    printf 'SITE_HOST=%s\nWEB_PORT=%s\nDJANGO_SECRET_KEY=%s\nDB_PASSWORD=%s\nDB_ROOT_PASSWORD=%s\n' \
      "$HOST" "$PORT" "$(openssl rand -hex 32)" "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > "$ENV_FILE"
  )
fi
HOST="$(grep '^SITE_HOST=' "$ENV_FILE" | cut -d= -f2)"
PORT="$(grep '^WEB_PORT=' "$ENV_FILE" | cut -d= -f2)"

dc up -d --build

echo "Waiting for the app..."
ok=""
for _ in $(seq 1 60); do
  if [ "$(curl -s -H "Host: $HOST" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$PORT/healthz")" = "ok" ]; then
    ok=1; break
  fi
  sleep 3
done
[ -n "$ok" ] || { dc logs --tail 40 web; echo "The app did not start."; exit 1; }

SITE="/etc/nginx/sites-available/$HOST"
if [ ! -f "$SITE" ]; then
  sed -e "s/SITE_HOST/$HOST/g" -e "s/8090/$PORT/" deploy/nginx.conf | sudo tee "$SITE" >/dev/null
  sudo ln -s "$SITE" "/etc/nginx/sites-enabled/$HOST"
  sudo nginx -t || { sudo rm "/etc/nginx/sites-enabled/$HOST" "$SITE"; exit 1; }
  sudo systemctl reload nginx
fi
if ! sudo grep -q 'ssl_certificate' "$SITE"; then
  sudo certbot --nginx -d "$HOST" --redirect
fi

echo
echo "Online: https://$HOST"
echo "One-time password link for each person (creates the account if needed):"
echo "  docker compose -f deploy/compose.yml --env-file deploy/.env exec web python manage.py password_link NAME"
