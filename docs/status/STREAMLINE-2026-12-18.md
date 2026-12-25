# Streamline release — 18 December 2026

Supersedes the parts of the 18 December handoff that describe the travel optimizer, Pendant projects/rollup, the macro review profile, the approval lease timer and planned-pause RPM derivation. All other invariants stand.

## What changed

| Area | Before | Now |
|---|---|---|
| Rapids (Fusion personal use) | Post marked moves; Pi optimizer previewed, copied and re-staged a faster file | Post 0.15 writes final travel feeds (default 39000 / 6000 mm/min = machine maxima; Klipper clamps) and emits `CNC_SPINDLE_FEED_MODE CUT=0/1` itself. Rapid % is the live control. |
| Tool changes (one tool per Fusion post) | Add-in split stages; Pendant grouped, reviewed, combined | Add-in posts each stage and joins them **on the PC** into one job file (`fusion-addin/CncOutbox/combine.py`). |
| Tool-change pause | `PAUSE_BASE` before the next M3; Resume derived the upcoming RPM from scanned byte positions | `CNC_TOOL_CHANGE STAGE TOOL CLEARANCE`: M400, M5, refuses below the travel plane, `PAUSE_BASE TOOL_CHANGE=1`. Resume returns **spindle-off at clearance**; the next stage's own `M3` + spindle barrier start the spindle before any cutting move. |
| Ordinary pause | Saved RPM or derived RPM | Saved RPM only (`M3.last_rpm`); missing RPM keeps the job paused. |
| Start/Resume approval | Single-use flags plus 30 s `expires` timer | Single-use flags set and consumed in the same G-code script; timer removed. |
| Macro gate | SHA-256 review profile of macro bodies | Removed. Checks remain for the ordered-resume hook, `CNC_TOOL_CHANGE` (for multi-tool jobs), arcs and loops. The scanner's fixed command allow-list is unchanged. |
| Pendant | Projects, rollup, tool review, setup sheet, optimizer screens | Removed. Files shows Inbox by default. `cnc-hash.js` provides the LAN SHA-256 used by live run estimates. |
| Spindle warning text | "approaching 75 °C" even above it | Says the limit is reached and a pause was requested. Behaviour unchanged. |

Kept as-is: one Pi spindle authority, 1000 µs stop on boot/stop/abort/terminal state/failed resume, spindle-at-speed barrier, controlled pause on telemetry/temperature, homing and travel-fit checks, keep-outs, file fingerprint at Start/Resume, no automatic resume.

Removed files: `moonraker/cnc_travel_optimize.py`, `examples/lowrider-v4/cnc_preflight_profile.json`, `tools/cnc_profile_audit.py`, `tools/review_macro_profile.py`, `src/cnc-pendant-projects.js`, `src/cnc-pendant-rollup.js`, `src/cnc-tool-review.js`, `src/cnc-setup-sheet.js`, superseded one-off deploy scripts. `cnc-pendant-v2.html` stays because the Windows wrapper loads it.

Old combined/optimized files on the Pi (Projects/…, cnc_optimized/…) were made for the old flow. Repost from Fusion with post 0.15 and the updated add-in.

## Deploying

`deploy/activate-streamline.sh` (run with sudo from a staging folder holding the files, `SHA256SUMS` and `LIVE-SHA256SUMS`):
1. verifies staged and live hashes, compiles the Python;
2. refuses unless idle with the spindle at 1000 µs and zero target;
3. backs up everything replaced to `config_backups/streamline-<stamp>/` and moves retired files to its `retired/` folder;
4. installs, restarts Klipper and Moonraker;
5. verifies Ready, `CNC_TOOL_CHANGE` loaded, cancel hook M5, no timer, optimizer endpoint gone, spindle stopped, installed hashes;
6. rolls back automatically on any failure.

PC side: install `post/Mainsail-CNC-Pendant.cps` (0.15) in the Fusion local post library and update the CncOutbox add-in files (`CncOutbox.py`, `batch.py`, new `combine.py`).

## Validation still required (supervised, no cutter)

1. Spindle battery disconnected: stage a fresh multi-tool job, Start, confirm the first tool change pauses with the spindle stopped at clearance.
2. Resume at the tool change: machine returns at clearance with spindle off; then (battery connected, no cutter) the next M3 starts the spindle and motion waits for RPM.
3. Ordinary mid-job pause and resume: spindle restarts to the saved RPM before the return move.
4. Abort while running: UI, controller and physical signal reach 1000 µs.
5. Review the telemetry CSV, Klipper and Moonraker logs.

Before reconnecting spindle power, inspect the ESC/motor: the last 17 December telemetry reported 157 °C at full output and 4200 RPM.
