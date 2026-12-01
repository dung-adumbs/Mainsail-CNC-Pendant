# AM32 router-control integration plan

This plan keeps the existing pen servo on SKR pin `P2.0`.  Router throttle uses
a different SKR output and telemetry uses a separate conductor/interface.  Do
not Y-connect the pen and router signals.

## Before wiring

1. Record the exact controller board, installed AM32 firmware version, voltage
   rating, PWM/DShot input support and telemetry format.
2. Identify an actually unused SKR V1.4 output from the loaded configuration and
   board schematic.  Do not select a pin from connector shape alone.
3. Power the router/ESC from its own 24 V supply.  Connect signal ground to the
   SKR ground; never feed the ESC's BEC output into the SKR 5 V rail.
4. Retain a physical router-enable disconnect.  A stopped PWM signal is not a
   safe substitute for removing motor power while changing cutters.

## Endpoint calibration

The template exposes separate, explicitly confirmed 1.000 ms LOW and 2.000 ms
HIGH signals.  It intentionally provides no automatic sequence.  Confirm the
manufacturer's power-up calibration order first: many RC/AM32 configurations
learn endpoints by powering up at HIGH, waiting for acknowledgement, then
commanding LOW.  An already-powered LOW/HIGH/ten-second/LOW sweep may simply run
the motor at full throttle.

Perform the first test with no cutter installed, the router restrained, the
motor mechanically clear, an accessible power disconnect, and current limiting
where practical.  Start and end with PWM disabled and motor power removed.

## RPM mapping

After endpoints are known, measure a table rather than assuming linearity.  At
each stable command point record pulse width, command percentage, supply volts,
supply amps, RPM (telemetry or optical tachometer), controller temperature and
motor sound.  Suggested initial points are 1.00, 1.10, 1.20 ... 2.00 ms, stopping
if current, temperature, vibration or sound becomes abnormal.

Audio can help find resonances and estimate speed only after determining motor
pole count and the relationship between electrical commutation frequency and
mechanical RPM.  Use telemetry or a tachometer as the calibration authority.

The final Klipper layer should accept requested RPM, interpolate within the
measured table, enforce calibrated minimum/maximum RPM, and fail safe if
telemetry is absent or implausible.  Endpoint-calibration commands must remain
unavailable to posted machining G-code.

## Pendant and controller boundary

The upper-right jog quadrant is not free: the existing Home X/Y/Z and Home All
controls occupy columns 5-7, rows 1-4.  Do not cover or shrink those safety
controls.  The local Pendant preview therefore mounts a compact Spindle status
entry in the main position toolbar and opens a detail dialog from there.

The browser polls `/machine/cnc_spindle/status`.  Missing endpoints, stale
telemetry, or a controller that has not explicitly enabled a capability keep
both controls disabled.  The status contract is:

- `actual_rpm`, `target_rpm`, `voltage`, `current`, `temperature`
- optional `consumed_mah` (hidden when absent; this is mains powered)
- `stale`, `state`, `message`, `can_start`, and `can_stop`
- `current_estimated` when the displayed amps depend on external calibration

Start must remain false until supervised cutter-removed tests prove commanded
stop, signal loss, Pi reboot, and controller-process failure.  The speed loop
belongs in a Pi-side real-time-ish controller, not JavaScript.  Use measured
RPM as feedback, clamp output to the proven pulse range, rate-limit changes,
apply integral anti-windup, and force the minimum-throttle/stop output whenever
telemetry becomes stale.  Begin with proportional-only control after building
an open-loop pulse-to-RPM table; add integral action only if steady error needs
it.  Derivative action is unlikely to help noisy, delayed ESC telemetry.

## Current calibration

Observed AM32 current has been roughly 10-15 times a clamp-meter reading.  Do
not hard-code a divisor or use the raw value for spindle protection.  Record
several simultaneous raw/clamp pairs across the intended range, fit gain plus
offset, retain both raw and corrected values, and label corrected current as
estimated until an independent repeat validates it.

AM32 converts its ADC reading using target-specific compile-time
`MILLIVOLT_PER_AMP` and `CURRENT_OFFSET` definitions.  A large linear error can
therefore indicate firmware built for a different current-sense amplifier or
shunt.  Identify the exact YSIDO board target and firmware build before changing
anything.  Prefer the correct official target/board definition over a display-
only correction because AM32 may use its internal current estimate for limits.
Back up firmware and settings first; do not alter current-limit settings until
the corrected reading is proven at several loads.

## Telemetry-only bench sequence

1. Leave GPIO18 disconnected from ESC S and do not install the PWM template.
2. With ESC motor power off, continuity-check the common ground and verify the
   T signal voltage is safe for the Pi's 3.3 V UART input.
3. Connect only G and T, then capture `/dev/serial0` at the starting hypothesis
   of 115200 8N1 while the existing receiver provides the known-good throttle.
4. Save raw timestamped bytes before decoding.  Confirm frame length, checksum,
   cadence, voltage, temperature, electrical RPM, and raw current behavior.
5. Verify motor pole count/pole pairs from the motor or prior configuration and
   convert electrical RPM to shaft RPM.  Cross-check at several stable points
   with an optical tachometer; use audio only as a secondary check.
6. Record simultaneous telemetry and clamp-meter current at several stable
   loads.  Do not tune or enforce current limits during this observation pass.
7. Only after telemetry is trustworthy, plan a separate cutter-removed throttle
   test with an accessible power disconnect and explicit operator supervision.

## Pi Zero 2 W hardware-PWM calibration — 2026-11-26

GPIO18 software PWM through `lgpio.tx_pwm()` was rejected after a ToolKitRC
analyzer showed unstable frequency and pulse reporting.  Do not reuse that path.
The Pi now boots with analog audio disabled and the kernel `pwm` overlay routing
PWM0 to GPIO18.  The original boot configuration is preserved as
`config.txt.before-hardware-pwm-20261126` beside the active boot configuration.

The analyzer measured kernel-requested times about 1.112 times long.  A 0.899
request correction produced analyzer-appropriate timing across the observed
1.000, 1.500 and 2.000 ms points.  Current bench values are therefore:

- hardware period request: 17,980,000 ns for an observed approximately 20 ms
  period (50 Hz)
- 1,000 us output: request 899,000 ns
- 1,500 us output: request 1,348,500 ns
- 2,000 us output: request 1,798,000 ns

Treat 0.899 as this Pi/overlay/analyzer calibration, not a universal AM32 value.
Retain analyzer validation when changing the Pi image, kernel, overlay or clock.

First cutter-free spindle test used ten cycles of 1.000 ms for two seconds and
1.200 ms for two seconds.  All ten run phases produced telemetry, normally
about 5,300 electrical RPM median, and every stop phase ended at 0 electrical
RPM.  ESC temperature rose from 51 C to a maximum reported 55 C.  Raw current
was normally about 1.0 A stopped and 4.4-4.8 A median during run, but remains
uncalibrated and must not be treated as physical amps.  Isolated transition
samples reached 10,600 electrical RPM and require longer steady captures before
control-loop tuning.  After the test PWM remained enabled at the corrected
1.000 ms stop request (17,980,000 ns period, 899,000 ns duty).

## Pendant controller preview — 2026-11-26

The reference Pi controller targets 100 Hz using an 8,990,000 ns kernel period
request and retains the measured 0.899 pulse-width correction. Four confirmed
rotor poles mean AM32 electrical RPM is divided by two for displayed shaft RPM.
The unloaded map supplies the initial PWM value; a deliberately limited
proportional trim (no integral or derivative term yet) corrects small steady
errors without chasing every telemetry sample.

The controller stops to the retained 1,000 us pulse when telemetry is older
than 0.75 seconds, temperature exceeds 75 C, the Stop endpoint is used, or
Moonraker closes the component. The main toolbar has an immediate Stop Spindle
control and a Spindle submenu showing requested/actual shaft RPM, electrical
RPM, PWM, frequency, voltage, raw current, temperature and telemetry age.
