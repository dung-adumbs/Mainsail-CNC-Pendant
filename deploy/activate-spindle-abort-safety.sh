#!/bin/sh
set -eu

stage=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
stamp=$(date +%Y%m%d-%H%M%S)
backup=/home/dunga/printer_data/config_backups/spindle-abort-safety-$stamp

cat > "$stage/SHA256SUMS" <<'EOF'
42a6279b57841593a1382ad54f0ccce476353a07f3f045cfabecc7ff6446c375  cnc_preflight.py
38fac340765d4b2ca8af0497f73bf6e7a3b3a23758169f0cdab0bf57d493bafe  cnc_spindle.py
38f35ecd4dcf229bc28fdfd25c8b4bd16c646d80684fffd4deba9a9771d9175a  cnc_macros.cfg
EOF
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_preflight.py" "$stage/cnc_spindle.py"

cat > "$stage/LIVE-SHA256SUMS" <<'EOF'
b5d35e3f368c21d199c2e58bc743d25c8c88c7b4dcb10d4fc7226dcf39d70afa  /home/dunga/moonraker/moonraker/components/cnc_preflight.py
4a13c41d127554e7432c9427b8c133fbd359c5b81735c14f3ae86ba86120cdf5  /home/dunga/moonraker/moonraker/components/cnc_spindle.py
845894cd134e32b95bcc0e350ab32ab5f08a3f55c2342f4c01709a58eaf401bf  /home/dunga/printer_data/config/cnc_macros.cfg
EOF
sha256sum -c "$stage/LIVE-SHA256SUMS"

python3 - <<'PY'
import json
import urllib.request

def get(path):
    with urllib.request.urlopen('http://127.0.0.1:7125' + path, timeout=10) as response:
        return json.load(response)['result']

status = get('/printer/objects/query?print_stats&pause_resume&virtual_sdcard')['status']
state = status.get('print_stats', {}).get('state')
if state in ('printing', 'paused') or status.get('pause_resume', {}).get('is_paused') or status.get('virtual_sdcard', {}).get('is_active'):
    raise SystemExit('Refusing restart while a job is active or paused')
spindle = get('/machine/cnc_spindle/status')
if float(spindle.get('pwm_us') or 0) > 1000.5 or float(spindle.get('target_rpm') or 0) != 0:
    raise SystemExit('Refusing restart until spindle output is confirmed at 1000 us with zero target')
PY

mkdir -p "$backup/moonraker" "$backup/config"
cp -a /home/dunga/moonraker/moonraker/components/cnc_preflight.py "$backup/moonraker/"
cp -a /home/dunga/moonraker/moonraker/components/cnc_spindle.py "$backup/moonraker/"
cp -a /home/dunga/printer_data/config/cnc_macros.cfg "$backup/config/"

install -m 0644 "$stage/cnc_preflight.py" /home/dunga/moonraker/moonraker/components/cnc_preflight.py
install -m 0644 "$stage/cnc_spindle.py" /home/dunga/moonraker/moonraker/components/cnc_spindle.py
install -m 0644 "$stage/cnc_macros.cfg" /home/dunga/printer_data/config/cnc_macros.cfg

systemctl restart klipper
systemctl restart moonraker

i=0
while [ "$i" -lt 40 ]; do
    if curl -fsS http://127.0.0.1:7125/server/info >/dev/null 2>&1; then break; fi
    i=$((i + 1))
    sleep 0.5
done

python3 - <<'PY'
import json
import urllib.request

def get(path):
    with urllib.request.urlopen('http://127.0.0.1:7125' + path, timeout=10) as response:
        return json.load(response)['result']

status = get('/printer/objects/query?webhooks&toolhead&gcode_macro%20_CLIENT_VARIABLE')['status']
if status.get('webhooks', {}).get('state') != 'ready':
    raise SystemExit('Klipper did not return Ready')
if status.get('gcode_macro _CLIENT_VARIABLE', {}).get('user_cancel_macro') != 'M5':
    raise SystemExit('Loaded CANCEL_PRINT spindle-stop hook is not M5')
spindle = get('/machine/cnc_spindle/status')
if float(spindle.get('pwm_us') or 0) > 1000.5 or float(spindle.get('target_rpm') or 0) != 0:
    raise SystemExit('Spindle did not remain stopped after service restart')
print('Loaded CANCEL_PRINT spindle stop:', status['gcode_macro _CLIENT_VARIABLE']['user_cancel_macro'])
print('Spindle output:', spindle['pwm_us'], 'us; target:', spindle['target_rpm'], 'RPM')
print('Homed axes after required Klipper restart:', status.get('toolhead', {}).get('homed_axes') or 'none')
PY

echo "Installed spindle abort/resume-failure safety repair."
echo "Backup: $backup"
echo "Klipper restarted; rehome and re-establish work/tool references before any job."
