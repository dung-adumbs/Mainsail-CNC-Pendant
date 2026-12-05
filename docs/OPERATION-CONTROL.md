# CNC operation control

The Pendant uses one operational model. Fusion supplies the immutable programmed tool, spindle RPM, cutting feed, cutter diameter and flute count. The operator may change only:

- RPM override: 20–120%.
- Feed per tooth override: 20–120%.
- Clearance-travel override: 20–100%.

The display derives the effective RPM target, selected chip load, motion feed and surface speed from those values. CNC-spindle RPM uses live shaft feedback; it does not use a predictive RPM/PWM lookup table. Maximum PWM saturation is a warning and an accepted ready condition, not a reason to abandon a job.

The primary jog screen contains jog controls, homing/zero controls and the guarded below-Z-zero action. It shows spindle state but does not duplicate cutting overrides.

## Start and tool changes

Start is blocked only when execution is unsafe or cannot be verified: controller unavailable, required axes unhomed, unsupported or changed G-code, machine-travel overflow, a verified keep-out conflict, or an unverified tool/tool-Z condition.

The first tool and each genuine tool change present one checkpoint. It shows the Fusion tool and operation values and requires one **Tool verified — proceed** action. That action starts or confirms the selected spindle, waits for locked RPM or accepted maximum output, then continues. Advisory telemetry or saturation warnings remain visible but do not add another confirmation.

## Spindle modes and pause

- **CNC spindle**: the Pi owns the stop pulse, closed-loop RPM feedback and telemetry.
- **Manual spindle**: the Pi records the programmed target for feed calculations but never energizes its PWM output. The operator is responsible for starting and stopping the external spindle.

**Pause job safely** first invokes the protected job pause/retract, waits for queued motion to finish, and only then stops the CNC spindle. Resume restarts the saved spindle target and waits for readiness before return motion. **Stop spindle** is available from the operation dialog only when the job is paused or idle. E-stop remains independent and always visible.

Telemetry loss and high temperature request a machine pause and warning; they do not abruptly stop a cutter. Physical E-stop and electrical protection remain independent of this software.
