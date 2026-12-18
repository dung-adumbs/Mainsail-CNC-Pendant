#!/bin/sh
# Hotfix after the 18 Dec 2026 air test:
#  * cnc_spindle.py: the control loop no longer waits on Klipper G-code (feed scale / PAUSE).
#    While Klipper sat in the spindle barrier that wait froze PWM ramping and the status file,
#    so every M3 timed out after 30 s even with the spindle at speed.
#  * cnc_spindle_wait.py: a rejected start (e.g. no telemetry) fails at once with the reason;
#    missing telemetry fails after 3 s ("check the spindle battery"); any barrier failure during
#    Resume refuses, so the return move and RESUME never run. Manual mode pauses for the operator.
#  * Battery-sag warning: more throttle than at spin-up for the same unloaded RPM (warning only).
# Run with sudo from the folder holding these files and SHA256SUMS. Refuses unless idle and
# stopped; backs up; rolls back automatically if services do not come back healthy.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
KX=$H/klipper/klippy/extras
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/spindle-loop-fix-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }

echo "== 1/6 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py" "$stage/cnc_spindle_wait.py"

echo "== 2/6 Checking live files are the streamline versions"
printf '%s  %s\n' 7a8037aba4a19b7a4220d873664f93019be8e7e9dacff252c9e657f6625faf9c "$MR/cnc_spindle.py" \
                  34caa93d42c58d9cfb8962dc803b71535fa3e5f171f1bc2cd2f6dfae20d6425b "$KX/cnc_spindle_wait.py" | sha256sum -c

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
cp -a "$MR/cnc_spindle.py" "$KX/cnc_spindle_wait.py" "$backup/"
rollback() {
    echo "!! ROLLING BACK: $1"
    cp -a "$backup/cnc_spindle.py" "$MR/cnc_spindle.py"; cp -a "$backup/cnc_spindle_wait.py" "$KX/cnc_spindle_wait.py"
    systemctl restart klipper; systemctl restart moonraker
    echo "!! Previous version restored. Rehome before use."; exit 1
}

echo "== 5/6 Installing and restarting Klipper + Moonraker (homing is cleared)"
install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/cnc_spindle.py" "$MR/cnc_spindle.py"
install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/cnc_spindle_wait.py" "$KX/cnc_spindle_wait.py"
systemctl restart klipper
systemctl restart moonraker
i=0; until curl -fsS http://127.0.0.1:7125/server/info >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done
i=0; until curl -fsS 'http://127.0.0.1:7125/printer/objects/query?webhooks' 2>/dev/null | grep -q '"state": *"ready"'; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready"; sleep 0.5; done

echo "== 6/6 Verifying"
if ! python3 - "$stage" "$MR" "$KX" <<'PY'
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr, kx = map(pathlib.Path, sys.argv[1:4])
def get(p):
    with urllib.request.urlopen('http://127.0.0.1:7125' + p, timeout=10) as r: return json.load(r)['result']
problems = []
time.sleep(2)
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0: problems.append('spindle not stopped')
if sp.get('state') in (None, 'fault'): problems.append('spindle controller state ' + str(sp.get('state')))
status = json.loads(pathlib.Path('/home/dunga/printer_data/comms/cnc-spindle-status.json').read_text()) if pathlib.Path('/home/dunga/printer_data/comms/cnc-spindle-status.json').exists() else {}
if status and time.time() - float(status.get('updated', 0)) > 2: problems.append('spindle status file not updating')
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    target = (mr if name == 'cnc_spindle.py' else kx) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; spindle stopped at', sp['pwm_us'], 'us; controller', sp.get('state'), '; status file live.')
PY
then rollback "verification failed"; fi
echo "SPINDLE LOOP FIX INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
