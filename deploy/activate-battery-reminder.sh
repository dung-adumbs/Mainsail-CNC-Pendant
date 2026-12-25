#!/bin/sh
# Spindle battery reminder (25 Dec 2026, requested by the operator).
#  * Klipper extra cnc_battery_reminder: spindle idle 15 min with the ESC battery connected ->
#    work light flashes, "!!" warning in the console/message line, ESC signal off (ESC beeps).
#    CNC_BATTERY_SNOOZE = 15 more minutes. Unplugging or any spindle start clears it.
#  * Moonraker: remote method cnc_spindle_signal (off only while idle; on at neutral with a 2 s
#    re-arm hold before any spin-up).
#  * Pendant: red banner with "Snooze 15 min".
# Run with sudo. Refuses unless idle and stopped; backs up; rolls back if anything fails.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
KX=$H/klipper/klippy/extras
CFG=$H/printer_data/config
WEB=$H/mainsail
API=${CNC_API:-http://127.0.0.1:7125}
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/battery-reminder-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }
dest() { case "$1" in cnc_spindle.py) echo "$MR/$1";; cnc_battery_reminder.py) echo "$KX/$1";; *.cfg) echo "$CFG/$1";; *) echo "$WEB/$1";; esac; }
FULL="cnc_spindle.py cnc_battery_reminder.py cnc-operation.js cnc-pendant.html cnc-pendant-v2.html"

echo "== 1/6 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py" "$stage/cnc_battery_reminder.py"

echo "== 2/6 Checking live files"
printf '%s  %s\n' 1481aab71f7ee5bcaee585428e059367de286f7c7f4059bdc92d79c3a85879ba "$MR/cnc_spindle.py" \
                  9e5d15af2343a8211c140f89148b26ffef196de91843cc49fabab0aa222c7391 "$WEB/cnc-operation.js" \
                  8b18eeca368b2e138b3bbc01b23b8c73cfd3a49af07590ac17dc73113ea6a377 "$WEB/cnc-pendant.html" \
                  8b18eeca368b2e138b3bbc01b23b8c73cfd3a49af07590ac17dc73113ea6a377 "$WEB/cnc-pendant-v2.html" | sha256sum -c
[ ! -e "$KX/cnc_battery_reminder.py" ] || cmp -s "$KX/cnc_battery_reminder.py" "$stage/cnc_battery_reminder.py" \
    || { echo "REFUSED: a different cnc_battery_reminder.py already exists" >&2; exit 1; }
grep -q '^\[cnc_spindle_wait\]$' "$CFG/cnc_spindle_gcode.cfg" || { echo "REFUSED: cnc_spindle_gcode.cfg has no [cnc_spindle_wait]" >&2; exit 1; }
grep -q 'cnc-rpm-control' "$WEB/cnc-pendant.css" || { echo "REFUSED: Pendant CSS is not the spindle-control version" >&2; exit 1; }

echo "== 3/6 Checking idle and spindle at rest"
python3 - "$API" <<'PY'
import json, sys, urllib.request
def get(p):
    with urllib.request.urlopen(sys.argv[1] + p, timeout=10) as r: return json.load(r)['result']
s = get('/printer/objects/query?print_stats&pause_resume&virtual_sdcard')['status']
if s['print_stats'].get('state') in ('printing', 'paused') or s['pause_resume'].get('is_paused') or s['virtual_sdcard'].get('is_active'):
    raise SystemExit('REFUSED: a job is active or paused (or a stale pause flag: send CLEAR_PAUSE).')
sp = get('/machine/cnc_spindle/status')
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5 or float(sp.get('target_rpm') or 0) != 0 or float(sp.get('actual_rpm') or 0) != 0:
    raise SystemExit('REFUSED: spindle not at rest at 1500 us.')
print('Idle; spindle at rest.')
PY

echo "== 4/6 Backing up to $backup"
mkdir -p "$backup"
for f in cnc_spindle.py cnc-operation.js cnc-pendant.html cnc-pendant-v2.html cnc-pendant.css cnc_spindle_gcode.cfg; do cp -a "$(dest $f)" "$backup/"; done
rollback() {
    echo "!! ROLLING BACK: $1"
    for f in cnc_spindle.py cnc-operation.js cnc-pendant.html cnc-pendant-v2.html cnc-pendant.css cnc_spindle_gcode.cfg; do cp -a "$backup/$f" "$(dest $f)"; done
    rm -f "$KX/cnc_battery_reminder.py"
    systemctl restart klipper; systemctl restart moonraker
    echo "!! Previous version restored. Rehome before use."; exit 1
}

echo "== 5/6 Installing; restarting Klipper + Moonraker (homing is cleared)"
for f in $FULL; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$(dest $f)"; done
grep -q 'cnc-battery-reminder' "$WEB/cnc-pendant.css" || cat "$stage/cnc-pendant-battery.css" >> "$WEB/cnc-pendant.css"
grep -q '^\[cnc_battery_reminder\]$' "$CFG/cnc_spindle_gcode.cfg" || cat "$stage/battery-reminder.cfg" >> "$CFG/cnc_spindle_gcode.cfg"
chown "$OWNER:$OWNER" "$WEB/cnc-pendant.css" "$CFG/cnc_spindle_gcode.cfg"
systemctl restart klipper
systemctl restart moonraker
i=0; until curl -fsS "$API/server/info" >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done
i=0; until curl -fsS "$API/printer/objects/query?webhooks" 2>/dev/null | grep -q '"state": *"ready"'; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready"; sleep 0.5; done

echo "== 6/6 Verifying"
python3 - "$stage" "$MR" "$KX" "$WEB" "$API" <<'PY' || rollback "verification failed"
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr, kx, web = map(pathlib.Path, sys.argv[1:5]); api = sys.argv[5]
def get(p):
    with urllib.request.urlopen(api + p, timeout=10) as r: return json.load(r)['result']
time.sleep(3)
problems = []
sp = get('/machine/cnc_spindle/status')
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5: problems.append(f"PWM is {sp.get('pwm_us')} us")
if sp.get('signal_off') is not False: problems.append('signal_off missing from spindle status (new Pi code not running)')
br = get('/printer/objects/query?cnc_battery_reminder')['status'].get('cnc_battery_reminder')
if not br or br.get('idle_minutes') != 15.0: problems.append('Klipper battery reminder not loaded')
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    if name.endswith(('.css', '.cfg')): continue
    target = (mr if name == 'cnc_spindle.py' else kx if name == 'cnc_battery_reminder.py' else web) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; battery reminder loaded (battery connected: %s, idle %s s); spindle at neutral.' % (br.get('battery_connected'), br.get('idle_seconds')))
PY
echo "BATTERY REMINDER INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
echo "On the phone: Settings > Apps > CNC Pendant > Clear cache, then reopen."
