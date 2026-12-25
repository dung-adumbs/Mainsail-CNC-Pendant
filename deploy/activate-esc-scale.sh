#!/bin/sh
# ESC pulse scale (25 Dec 2026, requested by the operator). Config only, no code change.
#  * pulse_scale 1.0057: the ESC reads the Pi's pulses 0.57% short (measured: neutral sweep and
#    start thresholds). With it, every pulse number on the Pi equals what the ESC sees, and the
#    Pi's 1500 us sits in the middle of the ESC's +-8 us stop band.
#  * Ends kept at the real values the ESC saw in today's good runs: forward top 2178 us,
#    reverse limit 825 us. Slowest 1512 / 1488 us unchanged (now 4 us outside the band each side).
# Run with sudo. Refuses unless idle and stopped; backs up; rolls back if anything fails.
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
CFG=$H/printer_data/config
API=${CNC_API:-http://127.0.0.1:7125}
backup=$H/printer_data/config_backups/esc-scale-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }

echo "== 1/5 Checking the live spindle code and settings are today's limits version"
echo "790fc96b2171dbfbcb6e863f991c0233fecbdf56b9bcbd43a645c4c3038a69b3  $MR/cnc_spindle.py" | sha256sum -c
grep -q '^pulse_scale: 1.0$' "$CFG/moonraker.conf" && grep -q '^reverse_near_us: 1488$' "$CFG/moonraker.conf" \
    || { echo "REFUSED: moonraker.conf is not the expected limits version" >&2; exit 1; }

echo "== 2/5 Checking idle and spindle at rest"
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

echo "== 3/5 Backing up to $backup"
mkdir -p "$backup"; cp -a "$CFG/moonraker.conf" "$backup/"
rollback() {
    echo "!! ROLLING BACK: $1"
    cp -a "$backup/moonraker.conf" "$CFG/moonraker.conf"
    systemctl restart moonraker
    echo "!! Previous settings restored (pulse_scale 1.0)."; exit 1
}

echo "== 4/5 Setting pulse_scale and ends; restarting Moonraker only (homing kept)"
python3 - "$CFG/moonraker.conf" <<'PY' || rollback "could not edit moonraker.conf"
import pathlib, re, sys
path = pathlib.Path(sys.argv[1]); lines = path.read_text().split('\n')
values = {'pulse_scale': '1.0057', 'maximum_run_us': '2178', 'reverse_min_us': '825'}
start = lines.index('[cnc_spindle]'); end = start + 1
while end < len(lines) and not lines[end].startswith('['): end += 1
section = [l for l in lines[start + 1:end] if re.split(r'\s*[:=]', l.strip(), maxsplit=1)[0] not in values]
section = [l for l in section if not l.startswith('# 25 Dec 2026 limits from tests')]
while section and not section[-1].strip(): section.pop()
section += ['# 25 Dec 2026: pulse_scale makes Pi numbers = ESC numbers; forward 1512-2178 us, bench reverse 1488-825 us']
section += [f'{k}: {v}' for k, v in values.items()]
tail = lines[end:]
lines = lines[:start + 1] + section + ([''] if tail and tail[0].strip() else []) + tail
path.write_text('\n'.join(lines))
print('\n'.join(['[cnc_spindle]'] + section))
PY
chown "$OWNER:$OWNER" "$CFG/moonraker.conf"
systemctl restart moonraker
i=0; until curl -fsS "$API/server/info" >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done

echo "== 5/5 Verifying (and watching the motor at neutral for 6 s)"
python3 - "$API" <<'PY' || rollback "verification failed"
import json, sys, time, urllib.request
def get(p):
    with urllib.request.urlopen(sys.argv[1] + p, timeout=10) as r: return json.load(r)['result']
time.sleep(2)
sp = get('/machine/cnc_spindle/status'); problems = []
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5: problems.append(f"PWM is {sp.get('pwm_us')} us")
if abs(int(sp.get('pwm_duty_ns') or 0) - 1508550) > 200: problems.append(f"duty {sp.get('pwm_duty_ns')} ns, expected 1508550 (pulse_scale 1.0057)")
if float(sp.get('maximum_pulse_us') or 0) != 2178: problems.append('top is not 2178 us')
if float(sp.get('reverse_min_pulse_us') or 0) != 825: problems.append('reverse limit is not 825 us')
if float(sp.get('minimum_calibration_pulse_us') or 0) != 1512: problems.append('slowest forward is not 1512 us')
if sp.get('state') in (None, 'fault'): problems.append('controller state ' + str(sp.get('state')))
seen = 0; end = time.time() + 6
while time.time() < end:
    s = get('/machine/cnc_spindle/status')
    if s.get('telemetry_age') is not None and float(s['telemetry_age']) < 1: seen = max(seen, float(s.get('actual_rpm') or 0))
    time.sleep(0.25)
if seen > 0: problems.append(f'motor turned at neutral ({seen:.0f} RPM)')
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Neutral 1500 us = ESC 1500; forward 1512-2178 us; reverse 1488-825 us; motor still.')
PY
echo "ESC PULSE SCALE INSTALLED OK"
echo "Backup: $backup"
echo "Only Moonraker restarted: homing and zeros are kept."
