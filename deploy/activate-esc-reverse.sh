#!/bin/sh
# ESC reverse + top cap + telemetry filter (25 Dec 2026, requested by the operator).
#  * Forward top lowered to 2225 us: at 2260 us (the ESC's high threshold) the ESC cut out.
#  * Reverse: a separate bench endpoint /machine/cnc_spindle/reverse that needs
#    confirm=REVERSE_SPINDLE_NO_TOOL_LOADED, pulse_us 785-1480 and duration_s <= 10. Not in the
#    Pendant or G-code. Refused during a job. Never crosses neutral while turning: it sends
#    neutral, waits for 0 RPM, then reverses, and returns to neutral when the time is up.
#    Forward starts are refused until the shaft has coasted to rest after reverse.
#  * Single junk RPM frames from the ESC (seen at start-up) are ignored.
# Run with sudo. Refuses unless idle and stopped; backs up; rolls back if anything fails.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
CFG=$H/printer_data/config
API=${CNC_API:-http://127.0.0.1:7125}
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/esc-reverse-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }

echo "== 1/6 Checking staged file"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py"

echo "== 2/6 Checking live files are the 3D-mode versions installed today"
echo "dd54a175da0235ca0b1fd0856a1e64389a7c0580821620be1f872eb551442ea4  $MR/cnc_spindle.py" | sha256sum -c
grep -q '^stop_us: 1500$' "$CFG/moonraker.conf" && grep -q '^bidirectional: true$' "$CFG/moonraker.conf" \
    || { echo "REFUSED: moonraker.conf is not in 3D mode" >&2; exit 1; }

echo "== 3/6 Checking idle and spindle stopped at neutral"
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
cp -a "$MR/cnc_spindle.py" "$CFG/moonraker.conf" "$backup/"
rollback() {
    echo "!! ROLLING BACK: $1"
    cp -a "$backup/cnc_spindle.py" "$MR/cnc_spindle.py"
    cp -a "$backup/moonraker.conf" "$CFG/moonraker.conf"
    systemctl restart moonraker
    echo "!! Previous version restored (3D mode, stop at 1500 us)."; exit 1
}

echo "== 5/6 Installing; Moonraker restart only (Klipper and homing untouched)"
install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/cnc_spindle.py" "$MR/cnc_spindle.py"
python3 - "$CFG/moonraker.conf" <<'PY' || rollback "could not edit moonraker.conf"
import pathlib, re, sys
path = pathlib.Path(sys.argv[1]); lines = path.read_text().split('\n')
values = {'maximum_run_us': '2225', 'reverse_min_us': '785', 'reverse_max_s': '10'}
start = lines.index('[cnc_spindle]'); end = start + 1
while end < len(lines) and not lines[end].startswith('['): end += 1
section = [l for l in lines[start + 1:end] if re.split(r'\s*[:=]', l.strip(), maxsplit=1)[0] not in values]
section = [l.replace('forward only, never reverse', 'reverse only via the bench endpoint') for l in section]
while section and not section[-1].strip(): section.pop()
section += ['# 25 Dec 2026: top 2225 us (ESC cut out at 2260); bench reverse 785-1480 us, max 10 s'] + [f'{k}: {v}' for k, v in values.items()]
tail = lines[end:]
lines = lines[:start + 1] + section + ([''] if tail and tail[0].strip() else []) + tail
path.write_text('\n'.join(lines))
print('\n'.join(['[cnc_spindle]'] + section))
PY
chown "$OWNER:$OWNER" "$CFG/moonraker.conf"
systemctl restart moonraker
i=0; until curl -fsS "$API/server/info" >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done

echo "== 6/6 Verifying (and watching the motor at neutral for 6 s)"
python3 - "$stage" "$MR" "$API" <<'PY' || rollback "verification failed"
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr = map(pathlib.Path, sys.argv[1:3]); api = sys.argv[3]
def get(p):
    with urllib.request.urlopen(api + p, timeout=10) as r: return json.load(r)['result']
time.sleep(2)
sp = get('/machine/cnc_spindle/status'); problems = []
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5: problems.append(f"PWM is {sp.get('pwm_us')} us")
if float(sp.get('maximum_pulse_us') or 0) != 2225: problems.append('top is not 2225 us')
if not sp.get('reverse_enabled') or float(sp.get('reverse_min_pulse_us') or 0) != 785: problems.append('reverse not enabled at 785 us')
if abs(int(sp.get('pwm_duty_ns') or 0) - 1500000) > 500: problems.append('pulse_scale changed')
if sp.get('state') in (None, 'fault'): problems.append('controller state ' + str(sp.get('state')))
digest = (stage / 'SHA256SUMS').read_text().split()[0]
if hashlib.sha256((mr / 'cnc_spindle.py').read_bytes()).hexdigest() != digest: problems.append('installed file differs')
seen = 0; end = time.time() + 6
while time.time() < end:
    s = get('/machine/cnc_spindle/status')
    if s.get('telemetry_age') is not None and float(s['telemetry_age']) < 1: seen = max(seen, float(s.get('actual_rpm') or 0))
    time.sleep(0.25)
if seen > 0: problems.append(f'motor turned at neutral ({seen:.0f} RPM)')
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Neutral 1500 us; forward top 2225 us; reverse 785-1480 us enabled; motor still.')
PY
echo "ESC REVERSE + 2225 TOP INSTALLED OK"
echo "Backup: $backup"
echo "Only Moonraker restarted: homing and zeros are kept."
