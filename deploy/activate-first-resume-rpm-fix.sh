#!/bin/sh
set -eu

# Refuse to replace Moonraker code while a CNC job is active or paused.
state=$(curl -fsS 'http://127.0.0.1:7125/printer/objects/query?print_stats&pause_resume&virtual_sdcard')
python3 -c '
import json, sys
s=json.load(sys.stdin)["result"]["status"]
job=s.get("print_stats",{}).get("state","")
paused=bool(s.get("pause_resume",{}).get("is_paused"))
active=bool(s.get("virtual_sdcard",{}).get("is_active"))
if paused or active or job in ("printing","paused"):
    raise SystemExit("Installation refused: abort or finish the current job first; the controller was not changed.")
' <<EOF
$state
EOF

commit=1525adf5a182d695d43cd836e1df447b096f7591
base="https://raw.githubusercontent.com/dung-adumbs/Mainsail-CNC-Pendant/$commit"
stage=$(mktemp -d)
backup="/home/dunga/printer_data/config_backups/first-resume-rpm-$(date +%Y%m%d-%H%M%S)"
trap 'rm -rf "$stage"' EXIT
mkdir -p "$backup"

curl -fsSL "$base/moonraker/cnc_preflight.py" -o "$stage/cnc_preflight.py"
curl -fsSL "$base/src/cnc-pendant-preflight.js" -o "$stage/cnc-pendant-preflight.js"
curl -fsSL "$base/src/cnc-pendant.html" -o "$stage/cnc-pendant.html"
curl -fsSL "$base/src/cnc-pendant-v2.html" -o "$stage/cnc-pendant-v2.html"

cat > "$stage/SHA256SUMS" <<'EOF'
07c79eedd4390f105e039b14f990b17041c7798bd2affd6d922e42ba27197792  cnc_preflight.py
e5c42a27c7181bcc1aceeab3ac384eeb95c3e31aba7c3834f545f0dbc74c0b58  cnc-pendant-preflight.js
ea5e4d2979404d0fd33fbe3832c1ee06276b0c3512a4fa373ba46c54686ff933  cnc-pendant.html
ea5e4d2979404d0fd33fbe3832c1ee06276b0c3512a4fa373ba46c54686ff933  cnc-pendant-v2.html
EOF
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_preflight.py"

cp -a /home/dunga/moonraker/moonraker/components/cnc_preflight.py "$backup/"
cp -a /home/dunga/mainsail/cnc-pendant-preflight.js "$backup/"
cp -a /home/dunga/mainsail/cnc-pendant.html "$backup/"
cp -a /home/dunga/mainsail/cnc-pendant-v2.html "$backup/"

install -m 0644 "$stage/cnc_preflight.py" /home/dunga/moonraker/moonraker/components/cnc_preflight.py
install -m 0644 "$stage/cnc-pendant-preflight.js" /home/dunga/mainsail/cnc-pendant-preflight.js
install -m 0644 "$stage/cnc-pendant.html" /home/dunga/mainsail/cnc-pendant.html
install -m 0644 "$stage/cnc-pendant-v2.html" /home/dunga/mainsail/cnc-pendant-v2.html

systemctl restart moonraker
i=0
until curl -fsS 'http://127.0.0.1:7125/machine/cnc_preflight/status' > /tmp/cnc-first-resume-status.json; do
    i=$((i+1)); [ "$i" -lt 40 ] || { systemctl --no-pager --full status moonraker; exit 1; }
    sleep 0.5
done

echo "Installed first-tool resume RPM fix."
echo "Backup: $backup"
cat /tmp/cnc-first-resume-status.json
echo
