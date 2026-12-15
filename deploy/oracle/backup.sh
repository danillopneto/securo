#!/usr/bin/env bash
# Daily backup of Securo on the VM (docs/deploy/oracle-cloud.md).
#
# Writes a database dump and an archive of the attachments to BACKUP_DIR and
# keeps only the last KEEP_LAST of each. Run it from cron, from the
# repository folder:
#
#   30 3 * * * cd /home/ubuntu/securo && ./deploy/oracle/backup.sh >> /home/ubuntu/securo-backups/backup.log 2>&1
#
# The files hold all of your financial data: keep copies only where you
# would keep the data itself.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-$HOME/securo-backups}"
KEEP_LAST="${KEEP_LAST:-2}"
[[ "$KEEP_LAST" =~ ^[1-9][0-9]*$ ]] || { echo "KEEP_LAST must be a number from 1 up" >&2; exit 1; }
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

# Only reached once both files above were written, so a failed backup never
# costs an older one. The date in the name is the order.
for pattern in 'securo-*.dump' 'attachments-*.tgz'; do
  find "$BACKUP_DIR" -maxdepth 1 -type f -name "$pattern" | sort -r | tail -n +"$((KEEP_LAST + 1))" |
    while IFS= read -r old; do rm -f -- "$old"; done
done

echo "$(date -u +%FT%TZ) backup written: securo-$STAMP.dump, attachments-$STAMP.tgz"
