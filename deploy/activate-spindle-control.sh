#!/bin/sh
# Pendant spindle control + higher RPM range (25 Dec 2026, requested by the operator).
#  * Pendant Operation controls: spindle RPM typed in thousands (15.3 = 15,300) linked to a
#    percentage; +-1k / +-250 steps. No job: Start / Set RPM / Stop (start needs "cutter clear"),
#    plus a STOP SPINDLE button on the jog screen while it runs. In a job: % of the Fusion RPM
#    via the RPM override (20-120%).
#  * Manual /machine/cnc_spindle/start is refused during a running or paused job.
#  * Spindle limit 22,500 RPM (Pi controller, M3 macro, wait barrier, G-code scan).
#    Fusion presets/post stop at 21,500 to leave 1,000 RPM for override.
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
backup=$H/printer_data/config_backups/spindle-control-$(date +%Y%m%d-%H%M%S)
[ "$(id -u)" -eq 0 ] || [ -n "${CNC_TEST:-}" ] || { echo "Run with sudo." >&2; exit 1; }
FULL="cnc_spindle.py cnc_spindle_gcode.cfg cnc-operation.js cnc-pendant.html cnc-pendant-v2.html"
dest() { case "$1" in cnc_spindle.py|cnc_gcode_scan.py) echo "$MR/$1";; cnc_spindle_wait.py) echo "$KX/$1";; *.cfg|moonraker.conf) echo "$CFG/$1";; *) echo "$WEB/$1";; esac; }

echo "== 1/6 Checking staged files"
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_spindle.py"

echo "== 2/6 Checking live files"
printf '%s  %s\n' 790fc96b2171dbfbcb6e863f991c0233fecbdf56b9bcbd43a645c4c3038a69b3 "$MR/cnc_spindle.py" \
                  9f9e8fe0e5adacf4c8c8eda5e60f55cf691ea622b30960d8c44ec1b629bf32d8 "$CFG/cnc_spindle_gcode.cfg" \
                  58f709cb7b00a826303f62d34279535de084edcfe51a6ce2961c13d57136eb84 "$WEB/cnc-operation.js" \
                  dec9abb6f5d243c1dbd664eb5d4dbf173e4a94b074068feb77b5b38495eccc16 "$WEB/cnc-pendant.html" \
                  dec9abb6f5d243c1dbd664eb5d4dbf173e4a94b074068feb77b5b38495eccc16 "$WEB/cnc-pendant-v2.html" | sha256sum -c
[ "$(grep -c "maxval=20700.0" "$KX/cnc_spindle_wait.py")" = 1 ] || { echo "REFUSED: cnc_spindle_wait.py limit line not found once" >&2; exit 1; }
[ "$(grep -c "params\['S'\]>20700:model.issue(model.lines,'M3 shaft RPM must be 3000..20700')" "$MR/cnc_gcode_scan.py")" = 1 ] || { echo "REFUSED: cnc_gcode_scan.py limit line not found once" >&2; exit 1; }
grep -q '^\[cnc_spindle\]$' "$CFG/moonraker.conf" || { echo "REFUSED: no [cnc_spindle] in moonraker.conf" >&2; exit 1; }
[ -f "$WEB/cnc-pendant.css" ] || { echo "REFUSED: cnc-pendant.css missing" >&2; exit 1; }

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
ALL="$FULL cnc_gcode_scan.py cnc_spindle_wait.py cnc-pendant.css moonraker.conf"
mkdir -p "$backup"; for f in $ALL; do cp -a "$(dest $f)" "$backup/"; done
rollback() {
    echo "!! ROLLING BACK: $1"
    for f in $ALL; do cp -a "$backup/$f" "$(dest $f)"; done
    systemctl restart klipper; systemctl restart moonraker
    echo "!! Previous version restored. Rehome before use."; exit 1
}

echo "== 5/6 Installing; restarting Klipper + Moonraker (homing is cleared)"
for f in $FULL; do install -o "$OWNER" -g "$OWNER" -m 0644 "$stage/$f" "$(dest $f)"; done
sed -i 's/maxval=20700.0/maxval=22500.0/' "$KX/cnc_spindle_wait.py"
sed -i "s/params\['S'\]>20700:model.issue(model.lines,'M3 shaft RPM must be 3000..20700')/params['S']>22500:model.issue(model.lines,'M3 shaft RPM must be 3000..22500')/" "$MR/cnc_gcode_scan.py"
sed -i 's/3000<=rpm<=20700/3000<=rpm<=22500/' "$MR/cnc_gcode_scan.py"
! grep -q '20700' "$MR/cnc_gcode_scan.py" "$KX/cnc_spindle_wait.py" || rollback "a 20700 RPM limit remains in the scan or wait code"
grep -q 'cnc-rpm-control' "$WEB/cnc-pendant.css" || cat "$stage/cnc-pendant-spindle.css" >> "$WEB/cnc-pendant.css"
python3 - "$CFG/moonraker.conf" <<'PY' || rollback "could not edit moonraker.conf"
import pathlib, re, sys
path = pathlib.Path(sys.argv[1]); lines = path.read_text().split('\n')
start = lines.index('[cnc_spindle]'); end = start + 1
while end < len(lines) and not lines[end].startswith('['): end += 1
section = [l for l in lines[start + 1:end] if re.split(r'\s*[:=]', l.strip(), maxsplit=1)[0] != 'maximum_rpm']
while section and not section[-1].strip(): section.pop()
section += ['# 25 Dec 2026: spindle limit 22,500 RPM (Fusion presets stop at 21,500)', 'maximum_rpm: 22500']
tail = lines[end:]
lines = lines[:start + 1] + section + ([''] if tail and tail[0].strip() else []) + tail
path.write_text('\n'.join(lines))
PY
chown "$OWNER:$OWNER" "$CFG/moonraker.conf" "$WEB/cnc-pendant.css"
python3 -m py_compile "$KX/cnc_spindle_wait.py" "$MR/cnc_gcode_scan.py" || rollback "edited Python does not compile"
systemctl restart klipper
systemctl restart moonraker
i=0; until curl -fsS "$API/server/info" >/dev/null 2>&1; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Moonraker did not come back"; sleep 0.5; done
i=0; until curl -fsS "$API/printer/objects/query?webhooks" 2>/dev/null | grep -q '"state": *"ready"'; do i=$((i+1)); [ "$i" -lt 60 ] || rollback "Klipper did not return Ready"; sleep 0.5; done

echo "== 6/6 Verifying"
python3 - "$stage" "$MR" "$CFG" "$WEB" "$API" <<'PY' || rollback "verification failed"
import json, sys, time, hashlib, pathlib, urllib.request
stage, mr, cfg, web = map(pathlib.Path, sys.argv[1:5]); api = sys.argv[5]
def get(p):
    with urllib.request.urlopen(api + p, timeout=10) as r: return json.load(r)['result']
time.sleep(2)
sp = get('/machine/cnc_spindle/status'); problems = []
if abs(float(sp.get('pwm_us') or 0) - 1500) > 0.5: problems.append(f"PWM is {sp.get('pwm_us')} us")
if float(sp.get('maximum_rpm') or 0) != 22500: problems.append('maximum RPM is not 22500')
if float(sp.get('maximum_pulse_us') or 0) != 2186: problems.append('pulse limits changed unexpectedly')
if sp.get('state') in (None, 'fault'): problems.append('controller state ' + str(sp.get('state')))
for line in (stage / 'SHA256SUMS').read_text().split('\n'):
    if not line.strip(): continue
    digest, name = line.split(None, 1)
    if name.endswith('.css'): continue
    target = (mr if name == 'cnc_spindle.py' else cfg if name.endswith('.cfg') else web) / name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest: problems.append('hash differs: ' + name)
if 'cnc-rpm-control' not in (web / 'cnc-pendant.css').read_text(): problems.append('CSS not added')
if problems: print('VERIFY FAILED: ' + '; '.join(problems)); sys.exit(1)
print('Klipper Ready; spindle at neutral; limit 22,500 RPM; Pendant spindle control installed.')
PY
echo "SPINDLE CONTROL UPDATE INSTALLED OK"
echo "Backup: $backup"
echo "Klipper restarted: rehome and re-establish zeros before any job."
echo "On the phone: Settings > Apps > CNC Pendant > Clear cache, then reopen."
