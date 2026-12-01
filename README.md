# Mainsail CNC Pendant

**Mainsail CNC optimization — LowRider V4 reference, built for a phone-sized pendant.**

### Your phone becomes your CNC pendant.

**LowRider V4 reference implementation · Klipper + Moonraker · consolidated 1 December 2026**

A dedicated CNC control page alongside the standard Mainsail dashboard. Set up with a compact jog cross; switch automatically to a job-running screen; return to guarded jogging when paused. Use a PC, Android browser, or the separate Android app.

## Current reference release

The reference LowRider now uses one Pi-side spindle authority for GPIO18
hardware PWM, AM32 telemetry, closed-loop shaft RPM, spindle and chip-load
overrides, telemetry logging, and guarded Pause Spindle / Resume behavior.
Fusion posts shaft-RPM commands and explicit cutting/clearance classifications;
Klipper keeps cutting-feed scaling independent from the rapid override. Resume
must restore and verify spindle RPM before recovery motion is submitted.

The exact installed source is represented by this consolidation branch. Start
with the [consolidated reference record](docs/status/CONSOLIDATED-REFERENCE-2026-12-01.md) and
the dry-run deployment script in `deploy/`. Historical standalone PWM and
telemetry components are intentionally excluded; `moonraker/cnc_spindle.py` is
the only supported spindle controller.

> **Early days, built through brainstorming and hands-on testing.** Most implementation and documentation were created with **ChatGPT / OpenAI Codex**, guided by the owner's ideas and LowRider testing. Every machine needs individual review and testing. This is not a certified safety system or a universal drop-in CNC conversion.

[Tester guide / executive summary](docs/TESTER-GUIDE.md) · [Install with ChatGPT/Codex](docs/CHATGPT-INSTALL-STARTER.md) · [Install & recover](docs/SETUP.md) · [Android APK](android/apk/CNC-Pendant-preview.apk) · [Compatibility](docs/COMPATIBILITY.md) · [What persists](docs/PERSISTENCE.md) · [Roadmap](docs/ROADMAP.md)

**Installing with an AI assistant?** Start with [Install with ChatGPT or Codex](docs/CHATGPT-INSTALL-STARTER.md), then give it the detailed [AI implementation handoff](docs/AI-IMPLEMENTATION-HANDOFF.md). Both include ready-to-copy requests, compatibility checks, safety boundaries, testing and recovery requirements.

**Posting from Fusion?** The [marked Klipper Fusion post and optional travel optimizer](docs/FUSION-TRAVEL.md) let you preview travel-feed changes, create a separate copy, then stage and verify it before Start.

**Automatic PC uploads:** the optional [Windows CNC Outbox helper](pc-outbox/README.md) sends completed posts to a Pi Inbox, verifies checksums, and archives the PC originals. It starts at Windows sign-in, retries offline transfers, and only notifies when queued posts cannot reach the Pi.

**Fusion posting command:** [CNC Outbox add-in](fusion-addin/README.md) identifies an assigned machine, reviews selected operations, splits ordered stages at tool changes, and posts with unique filenames. The reference installation has completed real Fusion-to-PC-to-Pi transfers; every other machine still requires its own setup and verification.

## Watch it in use

[![Watch the Mainsail CNC Pendant Android demonstration](https://img.youtube.com/vi/ZflacJoVMw0/hqdefault.jpg)](https://www.youtube.com/watch?v=ZflacJoVMw0)

**[Watch the 3-minute Android demonstration →](https://www.youtube.com/watch?v=ZflacJoVMw0)**

Recorded by the owner on the LowRider V4: homing controls, file selection, the running-job display, unit changes, and jogging during a pause. This is a demonstration of the early preview in use; follow the setup and compatibility guides for installation.

<table><tr><td width="50%">
<img src="docs/images/current-phone.png" alt="Current phone-size CNC pendant" width="390">
</td><td width="50%">
<img src="docs/images/z-safety-dialog.png" alt="Combined Z Safety settings dialog" width="390">
</td></tr></table>

*Live-page captures at a 390 × 844 phone viewport. No machine motion was commanded for these screenshots. The Android app has been installed and used on the reference owner’s phone; other devices need individual testing.*

## On a real Android phone

These screenshots were captured by the owner in the Android app during LowRider V4 testing. Tap an image for its full-size view. The full-screen viewer below is the expanded version.

<table>
<tr>
<td width="50%" valign="top"><strong>Jogging below Safe Z</strong><br><a href="docs/images/android-motion-warning.jpg"><img src="docs/images/android-motion-warning.jpg" alt="Jogging below Safe Z: Amber motion controls, capped jog speed and a queued-motion reminder." width="340"></a><br>Amber motion controls, capped jog speed and a queued-motion reminder.</td>
<td width="50%" valign="top"><strong>Job running · millimeters</strong><br><a href="docs/images/android-job-running.jpg"><img src="docs/images/android-job-running.jpg" alt="Job running · millimeters: Large Pause control, machine/work coordinates and run-speed adjustment." width="340"></a><br>Large Pause control, machine/work coordinates and run-speed adjustment.</td>
</tr>
<tr>
<td width="50%" valign="top"><strong>Full-screen toolpath viewer</strong><br><a href="docs/images/android-toolpath-fullscreen.jpg"><img src="docs/images/android-toolpath-fullscreen.jpg" alt="Full-screen toolpath viewer: The expanded Mainsail viewer showing a G-code toolpath on the phone." width="340"></a><br>The expanded Mainsail viewer showing a G-code toolpath on the phone.</td>
<td width="50%" valign="top"><strong>Verified job start</strong><br><a href="docs/images/android-verified-start.jpg"><img src="docs/images/android-verified-start.jpg" alt="Verified job start: Current work offsets and programmed travel are checked before the Start confirmation." width="340"></a><br>Current work offsets and programmed travel are checked before the Start confirmation.</td>
</tr>
<tr>
<td width="50%" valign="top"><strong>Below-clearance confirmation</strong><br><a href="docs/images/android-clearance-confirmation.jpg"><img src="docs/images/android-clearance-confirmation.jpg" alt="Below-clearance confirmation: A deliberate confirmation before entering the protected work-Z region." width="340"></a><br>A deliberate confirmation before entering the protected work-Z region.</td>
<td width="50%" valign="top"><strong>Controller recovery</strong><br><a href="docs/images/android-controller-recovery.jpg"><img src="docs/images/android-controller-recovery.jpg" alt="Controller recovery: Restart guidance after E-stop, including the need to rehome and reset zeros." width="340"></a><br>Restart guidance after E-stop, including the need to rehome and reset zeros.</td>
</tr>
<tr>
<td width="50%" valign="top"><strong>Job running · centimeters</strong><br><a href="docs/images/android-job-centimeters.jpg"><img src="docs/images/android-job-centimeters.jpg" alt="Job running · centimeters: Shared unit selection also applies to the running coordinate display." width="340"></a><br>Shared unit selection also applies to the running coordinate display.</td>
<td width="50%" valign="top"><strong>Abort confirmation</strong><br><a href="docs/images/android-abort-confirmation.jpg"><img src="docs/images/android-abort-confirmation.jpg" alt="Abort confirmation: Explicit cancellation guidance with E-stop still available." width="340"></a><br>Explicit cancellation guidance with E-stop still available.</td>
</tr>
</table>

Toolpath visualization and software guards do not certify fixture or cutter clearance.

## Controls built for CNC

- Files can be sorted by date (newest/oldest) or name (A–Z/Z–A), with the chosen order remembered on that device.
- **Upload G-code** opens your PC or phone file picker and selects the uploaded file for review. Existing names are rejected; uploading never starts a job.
- File selection shows an available embedded thumbnail or generates a cached, sampled XY toolpath preview. Tap a generated preview to open the full viewer. New previews wait while a job is running or paused; visualization does not replace travel verification.
- XY jog cross, three-row Z controls and a distinct Coarse/Fine toggle.
- Shared **mm / cm / inch** units; double-tap to switch. Inch jogging uses useful 0.001 / 0.01 / 0.1-inch fine steps, rather than awkward conversions of metric increments.
- Machine limits / editable machine position / axis / editable work position / work limits. **Enter commits; leaving cancels.** Machine-coordinate entries are converted through the current work offset before travel and clearance checks.
- Independent **Rapid %** and **Jog speed** controls. Cutting feed is derived separately from requested chip load and measured spindle RPM.
- **Motion · Live / Requested** shows Klipper's planned live tool velocity and last parsed feed including Run speed override, in mm/s. Live is not encoder feedback; Requested may be ahead of motion because of buffering and remains set while idle.
- Requested RPM changes use the Pi closed-loop spindle controller. Tool-change pauses retain the requested tool, operation and RPM context when Fusion metadata is present.
- Chip-load control combines the operator request with measured shaft RPM and Fusion programmed RPM to derive cutting feed. It remains a machining model, not measured cutting force.
- Optional battery-router profiles track active runtime, prompt at job start and tool changes, and can request a controlled Pause when a reminder is ignored. They do not measure battery voltage or charge state.
- Safe work-Z permission alongside one **Z Safety** dialog for height and jog-speed cap, with explicit Save/Cancel. The cap limits the selected jog speed rather than replacing it. Relocks above safe height and on origin changes.
- Gray unavailable moves, green normal moves, amber downward destinations below safe work height. Forced recovery uses explicit red controls.
- **IN MOTION — Additional moves will be queued. Proceed with caution.** Uses waiting requests plus controller motion timing; it is not an exact count of Klipper's full queue.
- Home and zero dialogs, idle-stepper warning/snooze/automatic disable, and work-light controls.
- Setup / running / paused views, Pause / ordered Resume and confirmed Abort.
- PC controls centered with a compact menu below; larger single-press E-STOP stays at the far upper-left of the browser window. Android uses the full available width with a compact single-row header and reserved app-gear space. Small windows can scroll instead of shrinking controls.
- Pi-backed shared units, jog preferences, safe height/cap and keep-outs. PC and Android follow the same settings, with remote changes deferred during an edit.

## Browser or Android app

The standard Mainsail dashboard stays available. Open `/cnc-pendant.html` directly or use its sidebar link. The Android app adds a home-screen icon, a dedicated window, configurable machine address, screen-awake behavior, and reconnect/settings controls. It loads the same live page from the Pi; it does not maintain a separate copy of the motion logic.

[Android setup and build instructions](docs/ANDROID.md). The preview APK is supplied for individual testing, not through Google Play. Browser launch support uses an explicit app link; Android may ask you to choose the app.

## Project review preview

Files now groups new posts by Fusion document/date, with compact stage review, reordering and named shared projects. Single-file groups have a single-tool confirmation. Files stay separate and Start still requires verification. See [project workflow and current limitations](docs/PROJECTS.md).

## Actual G-code verification

Select a file for a quick metadata warning, then stage it for background scanning of its actual G-code. Start and Resume check current work offsets, machine bounds, file fingerprint and reviewed macro profile. Separate analysis files leave original G-code unchanged. Paused X/Y re-zeroing is blocked; a new tool Z zero requires re-verification. Tested G-code files with 9,220–224,482 moves scanned in about 1.5–40 seconds on the reference Pi. Unsupported commands fail closed.

**The full system requires the Moonraker component and Klipper guards; the UI installer alone is insufficient.** See [full-system setup](docs/PREFLIGHT-SETUP.md). Travel verification does not establish fixture clearance.

## Know what the guards cover

The page guards **its own jog and coordinate-entry paths**. Console commands, advanced macros, homing, and G-code programs can bypass those guards. Keep-outs do not rewrite CAM output. Verify the program and workholding independently. Software E-STOP depends on a working host/network/controller path; retain a suitable physical emergency stop.

Klipper buffers timed motion. Releasing a key or stopping a simple scroll-wheel-to-G-code adapter does not necessarily stop already queued travel. That is why these controls favor deliberate step buttons and motion feedback over pretending to be a real-time handwheel. See [Klipper's motion architecture](https://www.klipper3d.org/Code_Overview.html#code-flow-of-a-move-command).

## What is LowRider-specific?

The reference macros assume upward Z homing, X/Y minimum homing, paired Y/Y1 and Z/Z1 motors, and the owner's LED/idle-warning conventions. The browser obtains machine limits and coordinates from Klipper, but currently retains reference macro names and jog-rate defaults. Forced individual-motor recovery is **Cartesian only** and requires its optional Klipper extension. CoreXY, delta and other coupled kinematics must not use single-motor Cartesian recovery.

This repository deliberately excludes printer.cfg, MCU IDs, credentials, backups and personal G-code files. Review [Compatibility](docs/COMPATIBILITY.md) before adapting it. A fully generic profile-driven installer is future work; current installation stages UI assets and keeps machine configuration review explicit.

## Install, test, recover

New testers should begin with the [tester guide and executive summary](docs/TESTER-GUIDE.md). It covers the coherent Pi/controller installation, Android and Windows clients, Fusion post/add-in, verified PC transfers, first-test sequence and rollback expectations.

```sh
python3 tools/manage.py install --mainsail-dir ~/mainsail --config-dir ~/printer_data/config
# Review the dry run and docs/SETUP.md before adding --apply.
```

Installer backs up full machine configuration locally, records hashes of every managed file, and supports conflict-checked uninstall. It does not silently replace your homing, pause, spindle, pins or machine limits. Upstream Mainsail updates may remove the sidebar loader; the standalone pendant files remain independently recoverable.

## Feedback and contributions welcome

I'm a GitHub newcomer. Pull requests, direct feedback, screenshots and reports from other machines are very welcome. Please describe your kinematics, Mainsail/Klipper versions, relevant macros, and what you tested. The goal is a useful, understandable Klipper CNC interface developed openly with users.

Future work includes loaded spindle tuning, voltage/current characterization,
power-supply regeneration protection, probing/tool workflows, more generic
machine profiles, and the next file-selection improvements in
[the roadmap](docs/ROADMAP.md).

Independent project; not endorsed by Mainsail, Klipper, Moonraker or V1 Engineering. **GPL-3.0-or-later**; see [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Credits — human + AI collaboration

**ChatGPT / OpenAI Codex carried out most of the software implementation, interface iterations, Android wrapper, G-code verification work, automated tests, and documentation.** [dung-adumbs](https://github.com/dung-adumbs) supplied the CNC workflow, design ideas, priorities, and hands-on LowRider V4 testing. This project grew from a brainstorming conversation into an actively tested CNC pendant.

Credit also belongs to the upstream Mainsail, Klipper, Moonraker and V1 Engineering communities. This is an independent early preview. AI authorship does not replace individual machine review and testing. Contributions, corrections and reports from real machines are welcome.
