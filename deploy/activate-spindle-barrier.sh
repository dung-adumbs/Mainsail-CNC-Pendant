#!/bin/sh
# Spindle barrier fix after the 19 Dec 2026 jobs:
#  * With a spindle override (e.g. 105%) the controller held 15,750 RPM but the Resume barrier
#    waited for exactly the G-code 15,000 RPM, so every Resume timed out after 30 s, stopped the
#    spindle, and the retry reset the override. The barrier now waits for the speed actually
#    commanded (programmed RPM x override), same +/-100 RPM tolerance.
#  * Moonraker publishes programmed_rpm and spindle_override_percent in the wait status.
# Run with sudo from the folder holding these files and SHA256SUMS. Refuses unless idle and
# stopped; backs up; rolls back automatically if services do not come back healthy.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
KX=$H/klipper/klippy/extras
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/spindle-barrier-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }

echo "== 1/6 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py" "$stage/cnc_spindle_wait.py"

echo "== 2/6 Checking live files are the spindle-safety versions"
printf '%s  %s\n' 76358be39e38276955c9ec97e7fd69eb1679cb01d6ee6dd000c746b9fb963061 "$MR/cnc_spindle.py" \
                  45986e2fbd877ea11834f19d83ab4c1f7a5b8fadb5508d99829f580a5c3202fe "$KX/cnc_spindle_wait.py" | sha256sum -c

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
if 'programmed_rpm' not in status: problems.append('status file lacks programmed_rpm (new Moonraker code not running)')
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    target = (mr if name == 'cnc_spindle.py' else kx) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; spindle stopped at', sp['pwm_us'], 'us; controller', sp.get('state'), '; status file live.')
PY
then rollback "verification failed"; fi
echo "SPINDLE BARRIER FIX INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
