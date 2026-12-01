# Consolidated reference release — 2026-12-01

This branch consolidates the tested LowRider CNC Pendant, Fusion post,
Klipper configuration, Moonraker components, spindle controller, and deployment
files into one versioned source tree.

## Runtime authority

`moonraker/cnc_spindle.py` is the single spindle authority. It owns GPIO18
hardware PWM, AM32 telemetry parsing, direct-PWM control, closed-loop RPM
control, spindle readiness, warning state, and telemetry logging. Superseded
standalone PWM and telemetry components are not part of this release.

The controller warns and requests a coordinated job pause for prolonged
telemetry loss or excessive temperature; it does not abruptly stop a cutting
spindle for those conditions. The independent operator stop remains available.

## Canonical configuration

The canonical LowRider files are under `examples/lowrider-v4/`:

- `cnc_macros.cfg`
- `cnc_spindle_gcode.cfg`
- `cnc_job_speed_policy.cfg`
- `cnc_preflight_guard.cfg`
- `cnc_preflight_profile.json`

Hyphenated and misplaced historical duplicates were removed. The release
installer in `deploy/install-reference.sh` backs up every replaced file and is
dry-run by default. Service restarts require an additional explicit option.

## Pendant and job behavior

The pendant displays spindle state and measured RPM during jobs, provides an
independent spindle-stop control, supports RPM and direct-PWM modes, and guards
job resume when the spindle has been paused. The Fusion post and travel
optimizer distinguish cutting moves from machine-maximum rapid travel. Dynamic
chip-load and spindle-speed controls remain separate from the manual rapid
override.

## Firmware evidence

`firmware/` retains the official AM32 v2.21 image and the LowRider calibration
build used during development. Voltage and current telemetry remain calibration
evidence rather than trusted protection measurements until validated across
more operating points.

## Verification

- 102 Python unit tests passed; one environment-dependent test was skipped.
- 24 Node/CommonJS test suites passed.
- JavaScript syntax checks passed.
- Python byte-compilation passed.
- `git diff --check` passed.
- `RELEASE-MANIFEST.sha256` matches the captured live-machine files for all 19
  listed production artifacts.
- A credential and private-key scan found no tracked secrets.

No motion, homing, spindle start, or live deployment was performed as part of
this consolidation. The live controller was left stopped and unchanged.

## Known follow-up

- Validate telemetry reliability and AM32 voltage/current scaling with external
  instruments before using those values for protection decisions.
- Run a supervised, motionless deployment dry-run before the next live update.
- Physically verify guarded pause/resume and RPM stabilization before cutting.
- Treat `src/cnc-pendant-v2.html` as a compatibility alias until all installed
  Windows wrappers have migrated to the canonical page name.
