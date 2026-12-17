#!/bin/sh
set -eu

# This repair changes both Moonraker and loaded Klipper macros. It deliberately
# refuses to run while a job is active or paused because restarting Klipper
# discards that job, homing and work/tool references.
[ "$(id -u)" -eq 0 ] || { echo "Run this installer with sudo." >&2; exit 1; }

state=$(curl -fsS 'http://127.0.0.1:7125/printer/objects/query?webhooks&print_stats&pause_resume&virtual_sdcard')
printf '%s' "$state" | python3 -c '
import json,sys
s=json.load(sys.stdin)["result"]["status"]
job=s.get("print_stats",{}).get("state","")
paused=bool(s.get("pause_resume",{}).get("is_paused"))
active=bool(s.get("virtual_sdcard",{}).get("is_active"))
ready=s.get("webhooks",{}).get("state")=="ready"
if not ready or paused or active or job in ("printing","paused"):
    raise SystemExit("Installation refused: controller must be Ready with no active or paused job. Nothing changed.")
'

spindle=$(curl -fsS 'http://127.0.0.1:7125/machine/cnc_spindle/status')
printf '%s' "$spindle" | python3 -c '
import json,sys
s=json.load(sys.stdin)["result"]
if s.get("state") not in ("stopped","manual") or abs(float(s.get("pwm_us",0))-1000)>1:
    raise SystemExit("Installation refused: spindle controller is not at the 1000 us stop command. Nothing changed.")
'

commit=4c2e7a10922fd1924fdac81ddcb7d93f3c8f0cbd
base="https://raw.githubusercontent.com/dung-adumbs/Mainsail-CNC-Pendant/$commit"
stage=$(mktemp -d)
backup="/home/dunga/printer_data/config_backups/first-resume-rpm-$(date +%Y%m%d-%H%M%S)"
trap 'rm -rf "$stage"' EXIT
mkdir -p "$backup/files"

fetch() { curl -fsSL "$base/$1" -o "$stage/$2"; }
fetch moonraker/cnc_gcode_scan.py cnc_gcode_scan.py
fetch moonraker/cnc_preflight.py cnc_preflight.py
fetch examples/lowrider-v4/cnc_macros.cfg cnc_macros.cfg
fetch examples/lowrider-v4/cnc_preflight_guard.cfg cnc_preflight_guard.cfg
fetch examples/lowrider-v4/cnc_preflight_profile.json cnc_preflight_profile.json
fetch src/cnc-pendant-preflight.js cnc-pendant-preflight.js
fetch src/cnc-pendant.js cnc-pendant.js
fetch src/cnc-pendant.html cnc-pendant.html
fetch src/cnc-pendant-v2.html cnc-pendant-v2.html

cat > "$stage/SHA256SUMS" <<'EOF'
b2f08567dc2838c5915c37903320c7744bc643bc8dc8ec80f730e923f3db3a11  cnc_gcode_scan.py
0849ffafb19ce28df5a798c4d00bd1367f0253163953c86e0c722ff4e585b3bd  cnc_preflight.py
2d0f59c53ebf5a618e15f8095e49f9683da2b9f187b722c3b3aeab2b48fffab3  cnc_macros.cfg
5f665a4d7d5609e3587dcc8489e02a458c3c50a16b7fafeb7ab159d4ff0599c2  cnc_preflight_guard.cfg
6c3066d5762467de2dbfde706989a55770c5ecdf6c4d79732b35da926ce776dd  cnc_preflight_profile.json
06ef6df7d189c0a9e3d5c64573e258e03733f61280e4235b5a4c4e0324809c80  cnc-pendant-preflight.js
9e55bd697fe2ae7c3688ed1444ad453d1bdfc61b5751261dd0c405fd1b4d72a9  cnc-pendant.js
e55f2eca158e12b68648b6091d4aaef8f155cd876c44a8ffa35b22148f8d13b1  cnc-pendant.html
e55f2eca158e12b68648b6091d4aaef8f155cd876c44a8ffa35b22148f8d13b1  cnc-pendant-v2.html
EOF
(cd "$stage" && sha256sum -c SHA256SUMS)
python3 -m py_compile "$stage/cnc_gcode_scan.py" "$stage/cnc_preflight.py"

# Refuse to overwrite a newer or unexpected live installation.
cat > "$stage/BASELINE" <<'EOF'
f909d031dbb59b493c749238d2948b54f210d31525d995f0f40a082e1d4fd7b5  /home/dunga/moonraker/moonraker/components/cnc_gcode_scan.py
6769ef64e5f23be14fa9b5c374c7c14e047e1a76aa45b7c183acc0ee804a1bde  /home/dunga/moonraker/moonraker/components/cnc_preflight.py
6762fb15c811f60a291c1898179e5c26be30b730b32749141e4cc3bfe846ca7a  /home/dunga/printer_data/config/cnc_macros.cfg
53aea4bfe76b7c457691d4aeea766a5d574b937b43cb9b344b35c6c9ffd1d685  /home/dunga/printer_data/config/cnc_preflight_guard.cfg
72bb3281035dbed10fc9549f797bb83201ae88b50099e9329844871993c46f12  /home/dunga/printer_data/config/cnc_preflight_profile.json
439767b9c145cc95006cab8856f3f934a75f53f74d2e6af8d3df606a2a9c9c7e  /home/dunga/mainsail/cnc-pendant-preflight.js
dd1e9eea5a029fe0b7bbb144470914c1634bede1cd2526b292deeac39613fe8e  /home/dunga/mainsail/cnc-pendant.js
51cab79fb94bdcb8b01d880b76a6412c75e0e9c054de99802ae90234ba9644cf  /home/dunga/mainsail/cnc-pendant.html
51cab79fb94bdcb8b01d880b76a6412c75e0e9c054de99802ae90234ba9644cf  /home/dunga/mainsail/cnc-pendant-v2.html
EOF
sha256sum -c "$stage/BASELINE" || { echo "Installed files changed since review; nothing was replaced." >&2; exit 1; }

paths='/home/dunga/moonraker/moonraker/components/cnc_gcode_scan.py
/home/dunga/moonraker/moonraker/components/cnc_preflight.py
/home/dunga/printer_data/config/cnc_macros.cfg
/home/dunga/printer_data/config/cnc_preflight_guard.cfg
/home/dunga/printer_data/config/cnc_preflight_profile.json
/home/dunga/mainsail/cnc-pendant-preflight.js
/home/dunga/mainsail/cnc-pendant.js
/home/dunga/mainsail/cnc-pendant.html
/home/dunga/mainsail/cnc-pendant-v2.html'
printf '%s\n' "$paths" | while IFS= read -r path; do cp -a "$path" "$backup/files/$(basename "$path")"; done
sha256sum $paths > "$backup/originals.sha256"
printf 'Repository commit: %s\nKlipper and Moonraker restart required. Restoring files cannot restore homing, zeros or a job.\n' "$commit" > "$backup/README.txt"

install -m 0644 "$stage/cnc_gcode_scan.py" /home/dunga/moonraker/moonraker/components/cnc_gcode_scan.py
install -m 0644 "$stage/cnc_preflight.py" /home/dunga/moonraker/moonraker/components/cnc_preflight.py
install -m 0644 "$stage/cnc_macros.cfg" /home/dunga/printer_data/config/cnc_macros.cfg
install -m 0644 "$stage/cnc_preflight_guard.cfg" /home/dunga/printer_data/config/cnc_preflight_guard.cfg
install -m 0644 "$stage/cnc_preflight_profile.json" /home/dunga/printer_data/config/cnc_preflight_profile.json
install -m 0644 "$stage/cnc-pendant-preflight.js" /home/dunga/mainsail/cnc-pendant-preflight.js
install -m 0644 "$stage/cnc-pendant.js" /home/dunga/mainsail/cnc-pendant.js
install -m 0644 "$stage/cnc-pendant.html" /home/dunga/mainsail/cnc-pendant.html
install -m 0644 "$stage/cnc-pendant-v2.html" /home/dunga/mainsail/cnc-pendant-v2.html

systemctl restart klipper
systemctl restart moonraker
i=0
until state=$(curl -fsS 'http://127.0.0.1:7125/printer/objects/query?webhooks&toolhead&configfile' 2>/dev/null); do
    i=$((i+1)); [ "$i" -lt 60 ] || { systemctl --no-pager --full status klipper moonraker; exit 1; }
    sleep 0.5
done
printf '%s' "$state" | python3 -c '
import hashlib,json,pathlib,sys
s=json.load(sys.stdin)["result"]["status"]
if s.get("webhooks",{}).get("state")!="ready":raise SystemExit("Controller did not return Ready")
body=s["configfile"]["config"]["gcode_macro CNC_RESUME_ORDERED"]["gcode"]
profile=json.loads(pathlib.Path("/home/dunga/printer_data/config/cnc_preflight_profile.json").read_text())
actual=hashlib.sha256(body.encode()).hexdigest();expected=profile["macro_sha256"]["gcode_macro CNC_RESUME_ORDERED"]
if actual!=expected:raise SystemExit("Loaded resume macro does not match reviewed profile")
print("Loaded resume macro profile:",actual)
print("Homed axes after required Klipper restart:",s.get("toolhead",{}).get("homed_axes","") or "none")
'

echo "Installed verified tool-change RPM resume repair."
echo "Backup: $backup"
echo "The controller was restarted; rehome and re-establish work/tool references before any job."
