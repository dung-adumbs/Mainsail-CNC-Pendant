#!/bin/sh
# Overrides update (23 Dec 2026, requested by the operator):
#  * Feed per tooth override 20-150% on every tool (was 20-120%); RPM override stays 20-120%.
#    Moonraker controller, Pendant and the Klipper feed macro all use the same 150% limit.
#  * Every pause dialog (Resume) has RPM and feed overrides. After an ordinary pause the values
#    replace the saved ones; at a tool change they apply to the next tool's start (the tool-change
#    stop otherwise resets them to 100%). If the previous tool ran above 100%, the operator must
#    choose "Reset to 100% and continue" or set values. Above 100% always needs a confirmation.
#  * The Resume dialog's Back button is now "Exit to jog".
# Run with sudo. Refuses unless idle and stopped; backs up; rolls back if services fail.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
CFG=$H/printer_data/config
WEB=$H/mainsail
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/override-150-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }
dest() { case "$1" in cnc_spindle.py) echo "$MR/$1";; cnc_spindle_gcode.cfg) echo "$CFG/$1";; *) echo "$WEB/$1";; esac; }
FILES="cnc_spindle.py cnc_spindle_gcode.cfg cnc-operation.js cnc-pendant-preflight.js cnc-pendant.html cnc-pendant-v2.html"

echo "== 1/6 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py"

echo "== 2/6 Checking live files are the versions installed this morning"
printf '%s  %s\n' d01b7887d62803dca69cfd9e5e41877a80159d20c3fa2ebd87c5e881d5e6c427 "$MR/cnc_spindle.py" \
                  640fbe2d098380c762e07e1997c2bc81200dc42c22c8f6ebfc8b05388c6eb51c "$CFG/cnc_spindle_gcode.cfg" \
                  25b6a78a54a4ac450987fd8aaa37d24375a886fc8a54b954936aa639fc560070 "$WEB/cnc-operation.js" \
                  f8ca3d15c01dc71d5534a5eb41f85a87f2db55816a5198948549024e8d62e124 "$WEB/cnc-pendant-preflight.js" \
                  93614de142543ce1697a452148ad64de341b7d409e5c714b2e13ac8f9f19fe7e "$WEB/cnc-pendant.html" \
                  93614de142543ce1697a452148ad64de341b7d409e5c714b2e13ac8f9f19fe7e "$WEB/cnc-pendant-v2.html" | sha256sum -c

echo "== 3/6 Checking idle and spindle stopped"
python3 - <<'PY'
import json, urllib.request
def get(p):
    with urllib.request.urlopen('http://127.0.0.1:7125' + p, timeout=10) as r: return json.load(r)['result']
s = get('/printer/objects/query?print_stats&pause_resume&virtual_sdcard')['status']
if s['print_stats'].get('state') in ('printing', 'paused') or s['pause_resume'].get('is_paused') or s['virtual_sdcard'].get('is_active'):
    raise SystemExit('REFUSED: a job is active or paused.')
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0:
    raise SystemExit('REFUSED: spindle not at 1000 us with zero target.')
print('Idle; spindle stopped.')
PY

echo "== 4/6 Backing up to $backup"
mkdir -p "$backup"
for f in $FILES; do cp -a "$(dest $f)" "$backup/"; done
rollback() {
    echo "!! ROLLING BACK: $1"
    for f in $FILES; do cp -a "$backup/$f" "$(dest $f)"; done
    systemctl restart klipper; systemctl restart moonraker
    echo "!! Previous version restored. Rehome before use."; exit 1
}

echo "== 5/6 Installing and restarting Klipper + Moonraker (homing is cleared)"
for f in $FILES; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$(dest $f)"; done
systemctl restart klipper
systemctl restart moonraker
i=0; until curl -fsS http://127.0.0.1:7125/server/info >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done
i=0; until curl -fsS 'http://127.0.0.1:7125/printer/objects/query?webhooks' 2>/dev/null | grep -q '"state": *"ready"'; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready"; sleep 0.5; done

echo "== 6/6 Verifying"
if ! python3 - "$stage" "$MR" "$CFG" "$WEB" <<'PY'
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr, cfg, web = map(pathlib.Path, sys.argv[1:5])
def get(p):
    with urllib.request.urlopen('http://127.0.0.1:7125' + p, timeout=10) as r: return json.load(r)['result']
problems = []
time.sleep(2)
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0: problems.append('spindle not stopped')
if sp.get('state') in (None, 'fault'): problems.append('spindle controller state ' + str(sp.get('state')))
status = json.loads(pathlib.Path('/home/dunga/printer_data/comms/cnc-spindle-status.json').read_text()) if pathlib.Path('/home/dunga/printer_data/comms/cnc-spindle-status.json').exists() else {}
if status and time.time() - float(status.get('updated', 0)) > 2: problems.append('spindle status file not updating')
if float(sp.get('maximum_chip_load_override_percent') or 0) != 150.0: problems.append('controller does not report the 150% limit (new Moonraker code not running)')
if 'continue_overrides' not in sp: problems.append('controller lacks continue_overrides')
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    target = (mr if name == 'cnc_spindle.py' else cfg if name.endswith('.cfg') else web) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; spindle stopped at', sp['pwm_us'], 'us; feed-per-tooth limit', sp['maximum_chip_load_override_percent'], '%; files verified.')
PY
then rollback "verification failed"; fi
echo "OVERRIDE 150% UPDATE INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
echo "On the phone: Settings > Apps > CNC Pendant > Clear cache, then reopen."
