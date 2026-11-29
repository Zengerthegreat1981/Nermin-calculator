#!/usr/bin/env bash
# Daily database dump. Old backups are never removed by this script.
# crontab:  30 2 * * * /srv/nermin/deploy/backup.sh >> /srv/nermin/backups/backup.log 2>&1
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
OUT="backups/nermin-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
docker compose -f deploy/compose.yml --env-file deploy/.env exec -T db \
  sh -c 'exec mysqldump --single-transaction --no-tablespaces -uroot -p"$MYSQL_ROOT_PASSWORD" nermin' \
  | gzip -9 > "$OUT.part"
mv "$OUT.part" "$OUT"
echo "Backup written: $OUT"
