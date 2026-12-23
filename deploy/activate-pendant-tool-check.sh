#!/bin/sh
# Pendant UI update (23 Dec 2026), browser files only, no service restart:
#  * Tool-change pauses in PC-joined jobs (CNC_TOOL_CHANGE) are recognised, so the pause
#    panel and the Resume dialog name the NEXT tool, its operation and RPM.
#  * Any cutter that is not a plain flat end mill (ball, tapered/tapered ball, V-bit, drill,
#    corner radius, unknown...) needs a second confirmation at Start and at Resume.
# Run as the Pi user from the folder holding these files and SHA256SUMS.
# Refuses during a running or paused job; backs up; rolls back if the served files differ.
set -eu
H=${CNC_HOME:-/home/dunga}
WEB=$H/mainsail
FILES="cnc-pendant.html cnc-pendant-v2.html cnc-run.js cnc-pendant-preflight.js"
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/pendant-tool-check-$(date +%Y%m%d-%H%M%S)

echo "== 1/5 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)

echo "== 2/5 Checking live files are the streamline versions"
printf '%s  %s\n' \
 517e68a3d1226567419a83eba72c625107efe4b7877572b8c9a51ff39e274cee "$WEB/cnc-pendant.html" \
 517e68a3d1226567419a83eba72c625107efe4b7877572b8c9a51ff39e274cee "$WEB/cnc-pendant-v2.html" \
 7e61317c02361d5fd9863616e78cee1871ac4ff1e6bc7fc3be60bae76de2362c "$WEB/cnc-run.js" \
 ac5b0d5abe2c4f88e560d631530daa07a8b4977a60e8b11aced635682ffb8c30 "$WEB/cnc-pendant-preflight.js" | sha256sum -c

echo "== 3/5 Checking no job is running or paused"
python3 - <<'PY'
import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:7125/printer/objects/query?print_stats&pause_resume', timeout=10) as r:
    s = json.load(r)['result']['status']
if s['print_stats'].get('state') in ('printing', 'paused') or s['pause_resume'].get('is_paused'):
    raise SystemExit('REFUSED: a job is running or paused. Install between jobs.')
print('No active job.')
PY

echo "== 4/5 Backing up to $backup and installing"
mkdir -p "$backup"
for f in $FILES; do cp -a "$WEB/$f" "$backup/"; done
rollback() { echo "!! ROLLING BACK: $1"; for f in $FILES; do cp -a "$backup/$f" "$WEB/$f"; done; echo "!! Previous Pendant files restored."; exit 1; }
for f in $FILES; do install -m 0644 "$stage/$f" "$WEB/$f"; done

echo "== 5/5 Verifying files on disk and as served"
for f in $FILES; do
  want=$(grep " $f\$" "$stage/SHA256SUMS" | cut -d' ' -f1)
  disk=$(sha256sum "$WEB/$f" | cut -d' ' -f1)
  [ "$disk" = "$want" ] || rollback "disk hash differs: $f"
  if [ -z "${CNC_TEST:-}" ]; then
    served=$(curl -fsS "http://127.0.0.1/$f" | sha256sum | cut -d' ' -f1) || rollback "web server did not serve $f"
    [ "$served" = "$want" ] || rollback "served hash differs: $f"
  fi
done
echo "PENDANT TOOL CHECK INSTALLED OK"
echo "Backup: $backup"
echo "No restart needed. On the phone: Settings > Apps > CNC Pendant > Clear cache, then reopen."
