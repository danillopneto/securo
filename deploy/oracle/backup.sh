#!/usr/bin/env bash
# Daily backup of Securo on the VM (docs/deploy/oracle-cloud.md).
#
# Writes a database dump and an archive of the attachments to BACKUP_DIR and
# keeps the last KEEP_DAYS days of them. Run it from cron, from the
# repository folder:
#
#   30 3 * * * cd /home/ubuntu/securo && ./deploy/oracle/backup.sh >> /home/ubuntu/securo-backups/backup.log 2>&1
#
# The files hold all of your financial data: keep copies only where you
# would keep the data itself.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-$HOME/securo-backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/oracle/compose.vm.yml)
STAMP="$(date -u +%Y%m%d-%H%M%S)"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
umask 077

# Dump inside the container, then copy out: the custom format (-Fc) is what
# pg_restore reads, and copying avoids any shell re-encoding of the bytes.
"${COMPOSE[@]}" exec -T db pg_dump -U postgres -Fc -f /tmp/securo.dump securo
"${COMPOSE[@]}" cp db:/tmp/securo.dump "$BACKUP_DIR/securo-$STAMP.dump"
"${COMPOSE[@]}" exec -T db rm -f /tmp/securo.dump

# Attachments (receipts, account and invoice logos) live outside the database.
"${COMPOSE[@]}" run --rm --no-deps -T -v "$BACKUP_DIR:/out" --entrypoint sh backend \
  -c "tar czf /out/attachments-$STAMP.tgz -C /app/data/attachments ."

find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'securo-*.dump' -o -name 'attachments-*.tgz' \) \
  -mtime +"$KEEP_DAYS" -delete

echo "$(date -u +%FT%TZ) backup written: securo-$STAMP.dump, attachments-$STAMP.tgz"
