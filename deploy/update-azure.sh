#!/usr/bin/env bash
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$HOME/nexus-os"
CONF=/etc/nginx/sites-available/nexus-os
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="$HOME/nexus-backup-$STAMP"
[[ "$SOURCE" != "$TARGET" ]] || { echo 'Extract update into a separate directory first'; exit 1; }
[[ -x "$TARGET/backend/.venv/bin/python" && -f "$CONF" ]] || { echo 'Existing deployment not found'; exit 1; }
mkdir -m 700 "$BACKUP"
sudo systemctl stop nexus-os
cp -a "$TARGET/backend/app" "$BACKUP/app"
cp -a "$TARGET/frontend" "$BACKUP/frontend"
cp -a "$TARGET/backend/tests" "$BACKUP/tests"
if [[ -d "$TARGET/backend/data" ]]; then cp -a "$TARGET/backend/data" "$BACKUP/data"; fi
sudo cp "$CONF" "$BACKUP/nginx.conf"
rollback() {
  echo "Update failed; restoring code and Nginx from $BACKUP"
  rm -rf "$TARGET/backend/app" "$TARGET/frontend" "$TARGET/backend/tests"
  cp -a "$BACKUP/app" "$TARGET/backend/app"
  cp -a "$BACKUP/frontend" "$TARGET/frontend"
  cp -a "$BACKUP/tests" "$TARGET/backend/tests"
  sudo cp "$BACKUP/nginx.conf" "$CONF"
  sudo nginx -t && sudo systemctl reload nginx
  sudo systemctl start nexus-os
}
trap rollback ERR
cp -a "$SOURCE/backend/app/." "$TARGET/backend/app/"
cp -a "$SOURCE/backend/tests/." "$TARGET/backend/tests/"
cp -a "$SOURCE/frontend/src/." "$TARGET/frontend/src/"
cp -a "$SOURCE/frontend/public" "$TARGET/frontend/"
cp -a "$SOURCE/frontend/index.html" "$TARGET/frontend/index.html"
rm -rf "$TARGET/frontend/dist"
cp -a "$SOURCE/frontend/dist" "$TARGET/frontend/dist"
sudo install -m 644 "$SOURCE/deploy/nginx-preview.conf" /etc/nginx/nexus-preview.conf
sudo python3 - "$CONF" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]); s=p.read_text()
line='    include /etc/nginx/nexus-preview.conf;'
if line not in s:
    marker='    location / {'
    if s.count(marker)!=1 or 'listen 443 ssl' not in s: raise SystemExit('Unexpected Nginx configuration; refusing automatic edit')
    p.write_text(s.replace(marker,line+'\n'+marker,1))
PY
sudo nginx -t
sudo systemctl start nexus-os
for i in {1..20}; do if curl -fsS http://127.0.0.1:8003/api/health >/dev/null; then break; fi; sleep 1; done
curl -fsS http://127.0.0.1:8003/api/health
sudo systemctl reload nginx
trap - ERR
echo "Update installed. Backup: $BACKUP. Verify live preview in browser."
