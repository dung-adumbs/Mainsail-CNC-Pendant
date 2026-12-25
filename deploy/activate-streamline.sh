#!/bin/sh
# Streamline release (Dec 2026): post-side feeds, PC-joined jobs, spindle-off tool-change resume,
# no optimizer / macro profile / approval timer / Pendant projects.
# Run on the Pi with sudo from the staging folder that holds these files and SHA256SUMS.
# Refuses unless idle with the spindle stopped. Backs up everything it replaces or retires.
# Rolls back automatically if Klipper or Moonraker do not come back healthy.
set -eu

H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
CFG=$H/printer_data/config
WEB=$H/mainsail
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
stamp=$(date +%Y%m%d-%H%M%S)
backup=$H/printer_data/config_backups/streamline-$stamp

[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }

echo "== 1/7 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_preflight.py" "$stage/cnc_gcode_scan.py" "$stage/cnc_spindle.py"

echo "== 2/7 Checking the live files are the expected pre-streamline versions"
sha256sum -c "$stage/LIVE-SHA256SUMS"

echo "== 3/7 Checking the machine is idle and the spindle is stopped"
python3 - <<'PY'
import json, urllib.request
def get(path):
    with urllib.request.urlopen('http://127.0.0.1:7125' + path, timeout=10) as r:
        return json.load(r)['result']
s = get('/printer/objects/query?print_stats&pause_resume&virtual_sdcard')['status']
if s.get('print_stats', {}).get('state') in ('printing', 'paused') or s.get('pause_resume', {}).get('is_paused') or s.get('virtual_sdcard', {}).get('is_active'):
    raise SystemExit('REFUSED: a job is active or paused.')
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0:
    raise SystemExit('REFUSED: spindle output is not 1000 us with zero target.')
print('Idle; spindle at', sp.get('pwm_us'), 'us')
PY

echo "== 4/7 Backing up to $backup"
mkdir -p "$backup/moonraker" "$backup/config" "$backup/mainsail" "$backup/retired"
for f in cnc_preflight.py cnc_gcode_scan.py cnc_spindle.py; do cp -a "$MR/$f" "$backup/moonraker/"; done
for f in cnc_macros.cfg cnc_preflight_guard.cfg; do cp -a "$CFG/$f" "$backup/config/"; done
for f in cnc-pendant.html cnc-pendant-v2.html cnc-pendant.js cnc-pendant-preflight.js cnc-run.js; do cp -a "$WEB/$f" "$backup/mainsail/"; done
sha256sum "$backup"/moonraker/* "$backup"/config/* "$backup"/mainsail/* > "$backup/originals.sha256"

rollback() {
    echo "!! ROLLING BACK: $1"
    for f in cnc_preflight.py cnc_gcode_scan.py cnc_spindle.py; do cp -a "$backup/moonraker/$f" "$MR/$f"; done
    for f in cnc_macros.cfg cnc_preflight_guard.cfg; do cp -a "$backup/config/$f" "$CFG/$f"; done
    for f in cnc-pendant.html cnc-pendant-v2.html cnc-pendant.js cnc-pendant-preflight.js cnc-run.js; do cp -a "$backup/mainsail/$f" "$WEB/$f"; done
    rm -f "$WEB/cnc-hash.js"
    for p in "$backup"/retired/*; do [ -e "$p" ] || continue; b=$(basename "$p"); case "$b" in
        cnc_travel_optimize.py) cp -a "$p" "$MR/";; cnc_preflight_profile.json|cnc_profile_audit.py) cp -a "$p" "$CFG/";; *) cp -a "$p" "$WEB/";; esac; done
    systemctl restart klipper; systemctl restart moonraker
    echo "!! Previous version restored. Nothing new is active. Rehome before use."
    exit 1
}

echo "== 5/7 Installing"
for f in cnc_preflight.py cnc_gcode_scan.py cnc_spindle.py; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$MR/$f"; done
for f in cnc_macros.cfg cnc_preflight_guard.cfg; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$CFG/$f"; done
for f in cnc-pendant.html cnc-pendant-v2.html cnc-pendant.js cnc-pendant-preflight.js cnc-run.js cnc-hash.js; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$WEB/$f"; done
# Retire superseded parts (moved into the backup, not deleted).
for p in "$MR/cnc_travel_optimize.py" "$CFG/cnc_preflight_profile.json" "$CFG/cnc_profile_audit.py" "$WEB/cnc-pendant-projects.js" "$WEB/cnc-pendant-rollup.js" "$WEB/cnc-tool-review.js" "$WEB/cnc-setup-sheet.js"; do
    if [ -e "$p" ]; then mv "$p" "$backup/retired/"; fi
done

echo "== 6/7 Restarting Klipper and Moonraker (homing is cleared)"
systemctl restart klipper
systemctl restart moonraker
i=0
until curl -fsS http://127.0.0.1:7125/server/info >/dev/null 2>&1; do
    i=$((i + 1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5
done
i=0
until curl -fsS 'http://127.0.0.1:7125/printer/objects/query?webhooks' 2>/dev/null | grep -q '"state": *"ready"'; do
    i=$((i + 1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready (config error?)"; sleep 0.5
done

echo "== 7/7 Verifying the new behaviour is loaded"
if ! python3 - "$stage" "$H" <<'PY'
import json, sys, urllib.request, urllib.error, hashlib, pathlib
stage = pathlib.Path(sys.argv[1]); home = sys.argv[2]
def get(path):
    with urllib.request.urlopen('http://127.0.0.1:7125' + path, timeout=10) as r:
        return json.load(r)['result']
problems = []
q = get('/printer/objects/query?webhooks&toolhead&configfile=config&gcode_macro%20_CLIENT_VARIABLE&gcode_macro%20PAUSE_BASE&gcode_macro%20_CNC_PREFLIGHT_STATE')['status']
config = {k.lower() for k in q.get('configfile', {}).get('config', {})}
client = q.get('gcode_macro _CLIENT_VARIABLE', {})
if q.get('webhooks', {}).get('state') != 'ready': problems.append('Klipper not Ready')
if 'gcode_macro cnc_tool_change' not in config: problems.append('CNC_TOOL_CHANGE macro not loaded')
if 'tool_change' not in q.get('gcode_macro PAUSE_BASE', {}): problems.append('PAUSE_BASE tool_change flag missing')
if 'expires' in q.get('gcode_macro _CNC_PREFLIGHT_STATE', {}): problems.append('old approval timer still loaded')
if client.get('user_cancel_macro') != 'M5': problems.append('CANCEL_PRINT spindle stop hook is not M5')
if client.get('user_resume_macro') != 'CNC_RESUME_ORDERED': problems.append('ordered resume hook missing')
get('/machine/cnc_preflight/status')
try:
    urllib.request.urlopen('http://127.0.0.1:7125/machine/cnc_preflight/optimization', timeout=10); problems.append('old optimizer endpoint still answers')
except urllib.error.HTTPError as e:
    if e.code != 404: problems.append('unexpected optimizer endpoint status %s' % e.code)
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0: problems.append('spindle not stopped after restart')
mr = home + '/moonraker/moonraker/components/'; cfg = home + '/printer_data/config/'
targets = {'cnc_preflight.py': mr, 'cnc_gcode_scan.py': mr, 'cnc_spindle.py': mr, 'cnc_macros.cfg': cfg, 'cnc_preflight_guard.cfg': cfg}
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    folder = targets.get(name, home + '/mainsail/')
    if hashlib.sha256(pathlib.Path(folder, name).read_bytes()).hexdigest() != digest: problems.append('installed hash differs: ' + name)
if problems:
    print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; CNC_TOOL_CHANGE loaded; cancel hook M5; no approval timer; optimizer endpoint gone.')
print('Spindle output:', sp['pwm_us'], 'us; target', sp['target_rpm'], 'RPM')
print('Homed axes after restart:', q.get('toolhead', {}).get('homed_axes') or 'none')
PY
then rollback "post-install verification failed"; fi

sha256sum "$MR"/cnc_preflight.py "$MR"/cnc_gcode_scan.py "$MR"/cnc_spindle.py "$CFG"/cnc_macros.cfg "$CFG"/cnc_preflight_guard.cfg "$WEB"/cnc-pendant.html "$WEB"/cnc-pendant-v2.html "$WEB"/cnc-pendant.js "$WEB"/cnc-pendant-preflight.js "$WEB"/cnc-run.js "$WEB"/cnc-hash.js > "$backup/installed.sha256"
echo "STREAMLINE INSTALLED OK"
echo "Backup and retired files: $backup"
echo "Klipper restarted: rehome and re-establish work/tool zeros before any job. Hard-refresh or reopen the Pendant."
