#!/usr/bin/env bash
set -euo pipefail

apply=0
restart=0
for arg in "$@"; do
  case "$arg" in
    --apply) apply=1 ;;
    --restart) restart=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$script_dir/.." && pwd)
pi_user=${SUDO_USER:-$USER}
pi_home=$(getent passwd "$pi_user" | cut -d: -f6)

if [[ -z "$pi_home" || "$pi_home" == "/" ]]; then
  echo "Unable to resolve a safe Pi home directory for $pi_user" >&2
  exit 1
fi

config_dir="$pi_home/printer_data/config"
mainsail_dir="$pi_home/mainsail"
moonraker_dir="$pi_home/moonraker/moonraker/components"
klipper_extras_dir="$pi_home/klipper/klippy/extras"

declare -a mappings=(
  "moonraker/cnc_spindle.py|$moonraker_dir/cnc_spindle.py"
  "moonraker/cnc_preflight.py|$moonraker_dir/cnc_preflight.py"
  "moonraker/cnc_gcode_scan.py|$moonraker_dir/cnc_gcode_scan.py"
  "moonraker/cnc_travel_optimize.py|$moonraker_dir/cnc_travel_optimize.py"
  "moonraker/cnc_health.py|$moonraker_dir/cnc_health.py"
  "klipper/cnc_spindle_wait.py|$klipper_extras_dir/cnc_spindle_wait.py"
  "examples/lowrider-v4/cnc_macros.cfg|$config_dir/cnc_macros.cfg"
  "examples/lowrider-v4/cnc_spindle_gcode.cfg|$config_dir/cnc_spindle_gcode.cfg"
  "examples/lowrider-v4/cnc_job_speed_policy.cfg|$config_dir/cnc_job_speed_policy.cfg"
  "examples/lowrider-v4/cnc_preflight_guard.cfg|$config_dir/cnc_preflight_guard.cfg"
  "examples/lowrider-v4/cnc_preflight_profile.json|$config_dir/cnc_preflight_profile.json"
  "tools/cnc_profile_audit.py|$config_dir/cnc_profile_audit.py"
  "src/cnc-pendant.html|$mainsail_dir/cnc-pendant.html"
  "src/cnc-pendant-v2.html|$mainsail_dir/cnc-pendant-v2.html"
  "src/cnc-pendant.css|$mainsail_dir/cnc-pendant.css"
  "src/cnc-pendant-core.js|$mainsail_dir/cnc-pendant-core.js"
  "src/cnc-pendant-preflight.js|$mainsail_dir/cnc-pendant-preflight.js"
  "src/cnc-pendant.js|$mainsail_dir/cnc-pendant.js"
  "src/cnc-pendant-link.js|$mainsail_dir/cnc-pendant-link.js"
  "src/cnc-pendant-projects.js|$mainsail_dir/cnc-pendant-projects.js"
  "src/cnc-pendant-rollup.js|$mainsail_dir/cnc-pendant-rollup.js"
  "src/cnc-pendant-settings.js|$mainsail_dir/cnc-pendant-settings.js"
  "src/cnc-run.js|$mainsail_dir/cnc-run.js"
  "src/cnc-operation.js|$mainsail_dir/cnc-operation.js"
  "src/cnc-spindle.js|$mainsail_dir/cnc-spindle.js"
  "src/cnc-battery.js|$mainsail_dir/cnc-battery.js"
  "src/cnc-chipload.js|$mainsail_dir/cnc-chipload.js"
  "src/cnc-health.js|$mainsail_dir/cnc-health.js"
  "src/cnc-estop.js|$mainsail_dir/cnc-estop.js"
  "src/cnc-backup-prompt.js|$mainsail_dir/cnc-backup-prompt.js"
  "src/cnc-endstop-test.js|$mainsail_dir/cnc-endstop-test.js"
  "src/cnc-setup-sheet.js|$mainsail_dir/cnc-setup-sheet.js"
  "src/cnc-tool-review.js|$mainsail_dir/cnc-tool-review.js"
  "deploy/systemd/cnc-pwm-setup.service|/etc/systemd/system/cnc-pwm-setup.service"
)

echo "LowRider reference deployment"
echo "Repository: $repo_dir"
echo "Pi user:    $pi_user"
echo "Mode:       $([[ $apply -eq 1 ]] && echo APPLY || echo DRY-RUN)"
echo

for mapping in "${mappings[@]}"; do
  IFS='|' read -r relative destination <<< "$mapping"
  source="$repo_dir/$relative"
  [[ -f "$source" ]] || { echo "Missing source: $source" >&2; exit 1; }
  printf '%-58s -> %s\n' "$relative" "$destination"
done

if [[ $apply -ne 1 ]]; then
  echo
  echo "Dry run only. Re-run with sudo and --apply after reviewing this list."
  exit 0
fi

[[ $(id -u) -eq 0 ]] || { echo "--apply requires sudo/root" >&2; exit 1; }
stamp=$(date +%Y%m%d-%H%M%S)
backup="$pi_home/printer_data/config_backups/consolidated-release-$stamp"
mkdir -p "$backup/files"
: > "$backup/originals.sha256"
: > "$backup/installed.sha256"

index=0
for mapping in "${mappings[@]}"; do
  IFS='|' read -r relative destination <<< "$mapping"
  source="$repo_dir/$relative"
  index=$((index + 1))
  backup_file="$backup/files/$(printf '%03d' "$index")-$(basename "$destination")"
  if [[ -f "$destination" ]]; then
    cp -a "$destination" "$backup_file"
    sha256sum "$backup_file" >> "$backup/originals.sha256"
  fi
  install -D -m 0644 "$source" "$destination"
  sha256sum "$destination" >> "$backup/installed.sha256"
done

systemctl daemon-reload

cat > "$backup/README.txt" <<EOF
LowRider consolidated release backup
Created: $(date --iso-8601=seconds)
Repository: $repo_dir
The numbered files in files/ are the pre-install originals in mapping order.
Review originals.sha256 and installed.sha256 before any manual rollback.
Restoring configuration cannot restore homing, work zeros, or physical position.
EOF

echo
echo "Installed and read back. Backup: $backup"

if [[ $restart -eq 1 ]]; then
  systemctl restart moonraker
  echo "Moonraker restarted. Restart Klipper only while idle; it clears homing."
else
  echo "Services were not restarted. Use --restart only while the controller is idle."
fi
