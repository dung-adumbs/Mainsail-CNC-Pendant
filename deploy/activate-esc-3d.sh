#!/bin/sh
# ESC 3D mode + override update (25 Dec 2026, requested by the operator).
#  * The new AM32 ESC runs in 3D (bidirectional) mode with servo range 750 / 1500 / 2260 us.
#    Moonraker [cnc_spindle]: stop/arm = 1500 us (neutral), forward 1520-2260 us, start pulse
#    1633 us. The PWM clamp never goes below 1500 us, so the Pi can never command reverse.
#  * pulse_scale 1.0: the new ESC measures true microseconds. With the old 0.899 scale the
#    Pi's "1500" reached the ESC as about 1350 us (measured: ESC neutral at Pi 1677 us).
#  * Includes the 23 Dec override update that refused to install (line-ending mismatch on
#    cnc-operation.js): feed per tooth 20-150% on every tool, overrides in every pause dialog.
# Run with sudo. Refuses unless idle and stopped; backs up; on any failure it switches the
# spindle signal OFF, restores the previous files and leaves Moonraker stopped (the old
# 1000 us stop would mean reverse on a 3D-mode ESC).
set -eu
H=${CNC_HOME:-/home/dunga}
OWNER=${CNC_OWNER:-dunga}
MR=$H/moonraker/moonraker/components
CFG=$H/printer_data/config
WEB=$H/mainsail
PWM=${CNC_PWM:-/sys/class/pwm/pwmchip0/pwm0}
API=${CNC_API:-http://127.0.0.1:7125}
stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup=$H/printer_data/config_backups/esc-3d-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }
dest() { case "$1" in cnc_spindle.py) echo "$MR/$1";; *.cfg|moonraker.conf) echo "$CFG/$1";; *) echo "$WEB/$1";; esac; }
FILES="cnc_spindle.py cnc_spindle_gcode.cfg cnc-operation.js cnc-pendant-preflight.js cnc-pendant.html cnc-pendant-v2.html"

echo "== 1/7 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py"

echo "== 2/7 Checking live files are the expected versions"
python3 - "$MR" "$CFG" "$WEB" <<'PY'
import hashlib, pathlib, sys
mr, cfg, web = map(pathlib.Path, sys.argv[1:4])
expected = {
    mr / 'cnc_spindle.py': {'d01b7887d62803dca69cfd9e5e41877a80159d20c3fa2ebd87c5e881d5e6c427'},
    cfg / 'cnc_spindle_gcode.cfg': {'640fbe2d098380c762e07e1997c2bc81200dc42c22c8f6ebfc8b05388c6eb51c'},
    # same file with Unix or Windows line endings
    web / 'cnc-operation.js': {'25b6a78a54a4ac450987fd8aaa37d24375a886fc8a54b954936aa639fc560070',
                               '08b85d5044606d590e98b9935e54bc5834bf1a9701c7aa93c2a391fe04bce969'},
    web / 'cnc-pendant-preflight.js': {'f8ca3d15c01dc71d5534a5eb41f85a87f2db55816a5198948549024e8d62e124'},
    web / 'cnc-pendant.html': {'93614de142543ce1697a452148ad64de341b7d409e5c714b2e13ac8f9f19fe7e'},
    web / 'cnc-pendant-v2.html': {'93614de142543ce1697a452148ad64de341b7d409e5c714b2e13ac8f9f19fe7e'},
}
bad = [str(p) for p, ok in expected.items() if hashlib.sha256(p.read_bytes()).hexdigest() not in ok]
for p in expected: print(('FAILED ' if str(p) in bad else 'OK     ') + str(p))
conf = (cfg / 'moonraker.conf').read_text()
if '[cnc_spindle]' not in conf: bad.append('moonraker.conf has no [cnc_spindle] section')
if bad: raise SystemExit('REFUSED: unexpected live files: ' + ', '.join(bad))
PY

echo "== 3/7 Checking idle and spindle stopped"
python3 - "$API" <<'PY'
import json, sys, urllib.request
def get(p):
    with urllib.request.urlopen(sys.argv[1] + p, timeout=10) as r: return json.load(r)['result']
s = get('/printer/objects/query?print_stats&pause_resume&virtual_sdcard')['status']
if s['print_stats'].get('state') in ('printing', 'paused') or s['pause_resume'].get('is_paused') or s['virtual_sdcard'].get('is_active'):
    raise SystemExit('REFUSED: a job is active or paused.')
sp = get('/machine/cnc_spindle/status')
if float(sp.get('pwm_us') or 0) > 1000.5 or float(sp.get('target_rpm') or 0) != 0:
    raise SystemExit('REFUSED: spindle not at 1000 us with zero target.')
print('Idle; spindle stopped.')
PY

echo "== 4/7 Backing up to $backup"
mkdir -p "$backup"
for f in $FILES moonraker.conf; do cp -a "$(dest $f)" "$backup/"; done
signal_off() { [ -w "$PWM/enable" ] && echo 0 > "$PWM/enable" || true; }
rollback() {
    echo "!! FAILED: $1"
    echo "!! Switching the spindle signal OFF and restoring the previous version."
    systemctl stop moonraker || true
    signal_off
    for f in $FILES moonraker.conf; do cp -a "$backup/$f" "$(dest $f)"; done
    systemctl restart klipper || true
    signal_off
    echo "!! Previous files restored. Moonraker is left STOPPED with the spindle signal off."
    echo "!! The old setup stops at 1000 us, which is REVERSE on a 3D-mode ESC."
    echo "!! Before starting Moonraker: unplug the spindle battery, or set the ESC back to"
    echo "!! normal mode (3D off, servo low 1000 / high 2000). Then: sudo systemctl start moonraker"
    exit 1
}

echo "== 5/7 Installing; setting [cnc_spindle] for the 3D-mode ESC"
for f in $FILES; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$(dest $f)"; done
python3 - "$CFG/moonraker.conf" <<'PY' || rollback "could not edit moonraker.conf"
import pathlib, re, sys
path = pathlib.Path(sys.argv[1]); lines = path.read_text().split('\n')
values = {'bidirectional': 'true', 'stop_us': '1500', 'minimum_run_us': '1520',
          'startup_us': '1633', 'maximum_run_us': '2260', 'pulse_scale': '1.0'}
start = lines.index('[cnc_spindle]'); end = start + 1
while end < len(lines) and not lines[end].startswith('['): end += 1
section = [l for l in lines[start + 1:end] if re.split(r'\s*[:=]', l.strip(), maxsplit=1)[0] not in values]
while section and not section[-1].strip(): section.pop()
section += ['# AM32 3D mode (25 Dec 2026): neutral 1500 us, forward only, never reverse'] + [f'{k}: {v}' for k, v in values.items()]
tail = lines[end:]
lines = lines[:start + 1] + section + ([''] if tail and tail[0].strip() else []) + tail
path.write_text('\n'.join(lines))
print('\n'.join(['[cnc_spindle]'] + section))
PY
chown "$OWNER:$OWNER" "$CFG/moonraker.conf"
systemctl restart klipper
systemctl restart moonraker
i=0; until curl -fsS "$API/server/info" >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done
i=0; until curl -fsS "$API/printer/objects/query?webhooks" 2>/dev/null | grep -q '"state": *"ready"'; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready"; sleep 0.5; done

echo "== 6/7 Verifying"
python3 - "$stage" "$MR" "$CFG" "$WEB" "$API" <<'PY' || rollback "verification failed"
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr, cfg, web = map(pathlib.Path, sys.argv[1:5]); api = sys.argv[5]
def get(p):
    with urllib.request.urlopen(api + p, timeout=10) as r: return json.load(r)['result']
problems = []
time.sleep(2)
sp = get('/machine/cnc_spindle/status')
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5: problems.append(f"PWM is {sp.get('pwm_us')} us, not 1500")
if float(sp.get('stop_pulse_us') or 0) != 1500 or not sp.get('esc_bidirectional'): problems.append('controller is not in 3D mode')
if float(sp.get('maximum_pulse_us') or 0) != 2260: problems.append('maximum pulse is not 2260 us')
if abs(int(sp.get('pwm_duty_ns') or 0) - 1500000) > 500: problems.append(f"PWM duty is {sp.get('pwm_duty_ns')} ns, not 1500000 (pulse_scale not 1.0)")
if float(sp.get('target_rpm') or 0) != 0: problems.append('spindle target not zero')
if sp.get('state') in (None, 'fault'): problems.append('spindle controller state ' + str(sp.get('state')))
if float(sp.get('maximum_chip_load_override_percent') or 0) != 150.0: problems.append('150% feed limit missing')
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    target = (mr if name == 'cnc_spindle.py' else cfg if name.endswith('.cfg') else web) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; spindle output at neutral', sp['pwm_us'], 'us; range', sp['minimum_calibration_pulse_us'], '-', sp['maximum_pulse_us'], 'us.')
PY

echo "== 7/7 Watching the motor at neutral for 8 seconds (it must not turn)"
python3 - "$API" <<'PY' || rollback "the motor turned at neutral"
import json, sys, time, urllib.request
def get(p):
    with urllib.request.urlopen(sys.argv[1] + p, timeout=10) as r: return json.load(r)['result']
seen = fresh = 0
end = time.time() + 8
while time.time() < end:
    sp = get('/machine/cnc_spindle/status')
    if sp.get('telemetry_age') is not None and float(sp['telemetry_age']) < 1.0:
        fresh += 1; seen = max(seen, float(sp.get('actual_rpm') or 0))
    time.sleep(0.25)
if seen > 0: print(f'MOTOR TURNED at neutral: {seen:.0f} RPM'); sys.exit(1)
if fresh: print('Motor stayed still at neutral (telemetry live).')
else: print('No ESC telemetry (ESC battery not connected?). When you connect it, it should beep and stay still.')
PY
echo "ESC 3D MODE + OVERRIDE UPDATE INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
echo "On the phone: Settings > Apps > CNC Pendant > Clear cache, then reopen."
