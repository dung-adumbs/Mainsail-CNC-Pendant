"""Motionless G-code barrier for the Moonraker spindle authority."""

import json
import time
from pathlib import Path


class CNCSpindleWait:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        default_path = Path.home() / "printer_data" / "comms" / "cnc-spindle-status.json"
        self.status_path = config.get("status_path", str(default_path))
        self.tolerance = config.getfloat("tolerance_rpm", 100.0, above=0.0)
        self.stable_seconds = config.getfloat("stable_seconds", 0.5, above=0.0)
        self.timeout_seconds = config.getfloat("timeout_seconds", 30.0, above=1.0)
        self.no_telemetry_seconds = config.getfloat("no_telemetry_seconds", 3.0, above=0.5)
        self.gcode.register_command("CNC_SPINDLE_SET", self.cmd_set, desc="Wait for closed-loop spindle RPM")
        self.gcode.register_command("CNC_SPINDLE_STOP", self.cmd_stop, desc="Stop the Pi-controlled spindle")

    def _remote(self, method, **kwargs):
        self.printer.lookup_object("webhooks").call_remote_method(method, **kwargs)

    def _read(self):
        try:
            with open(self.status_path, "r", encoding="utf-8") as stream:
                return json.load(stream)
        except (OSError, ValueError, TypeError):
            return None

    def cmd_set(self, gcmd):
        target = gcmd.get_float("TARGET", minval=3000.0, maxval=20700.0)
        self.printer.lookup_object("toolhead").wait_moves()
        requested_at = time.time()
        self._remote("cnc_spindle_start_rpm", target_rpm=target)
        started = self.reactor.monotonic()
        stable_since = None
        saturated_since = None
        while True:
            now = self.reactor.monotonic()
            status = self._read()
            current = None if status is None else status.get("actual_rpm")
            fresh = status is not None and time.time() - float(status.get("updated", 0.0)) < 1.0
            ours, effective = self._target_match(status, target)
            problem = None
            if fresh and status.get("state") == "manual" and ours:
                # External router: no feedback. During Resume the operator has just confirmed
                # the router; while running, pause at once so the operator can set it.
                if self.printer.lookup_object("pause_resume").is_paused:
                    gcmd.respond_info("Manual spindle mode: router speed %.0f RPM confirmed at Resume" % (target,))
                    return
                gcmd.respond_raw("!! Manual spindle mode: set the router to %.0f RPM, then Resume." % (target,))
                self.gcode.run_script_from_command("PAUSE_BASE")
                return
            if fresh and status.get("start_rejected") and float(status.get("updated", 0.0)) > requested_at:
                problem = "Spindle start rejected: %s" % (status.get("start_rejected"),)
            elif fresh and status.get("stale") and now - started >= self.no_telemetry_seconds:
                problem = "No spindle telemetry for %.0f s: check the spindle battery and ESC" % (self.no_telemetry_seconds,)
            if problem:
                self._fail(gcmd, problem)
                return
            # The controller holds programmed RPM x spindle override. Accept lock at
            # that commanded speed, still within the same +/- tolerance.
            matching = (
                fresh
                and ours
                and status.get("state") == "running"
                and not status.get("stale")
                and current is not None
                and abs(float(current) - effective) <= self.tolerance
            )
            if matching:
                if stable_since is None:
                    stable_since = now
                elif now - stable_since >= self.stable_seconds:
                    gcmd.respond_info("Spindle locked at %.0f RPM for target %.0f RPM%s"
                                      % (float(current), effective, self._override_note(target, effective)))
                    return
            else:
                stable_since = None
            saturated = (
                fresh
                and ours
                and not status.get("stale")
                and current is not None
                and float(status.get("pwm_us", 0.0)) >= float(status.get("maximum_pulse_us", 2000.0)) - 0.5
                # Full throttle with the shaft stalled or not turning is a failure.
                and float(current) >= 0.5 * effective
            )
            if saturated:
                if saturated_since is None:
                    saturated_since = now
                elif now - saturated_since >= self.stable_seconds:
                    gcmd.respond_raw(
                        "!! WARNING: Maximum spindle PWM reached; requested %.0f RPM, achieved %.0f RPM. "
                        "Continuing at maximum available speed." % (effective, float(current))
                    )
                    return
            else:
                saturated_since = None
            if now - started >= self.timeout_seconds:
                self._fail(gcmd, "Spindle did not reach %.0f RPM in %.0f s%s"
                           % (effective, self.timeout_seconds, self._override_note(target, effective)))
                return
            self.reactor.pause(now + 0.05)

    @staticmethod
    def _target_match(status, target):
        """Return (request is the controller's current one, effective target RPM).

        programmed_rpm is the G-code RPM before the operator spindle override;
        target_rpm is what the controller actually holds. Older status files
        without programmed_rpm fall back to the exact target comparison.
        """
        if status is None:
            return False, target
        try:
            effective = float(status.get("target_rpm", 0.0))
            programmed = status.get("programmed_rpm")
            programmed = effective if programmed is None else float(programmed)
        except (TypeError, ValueError):
            return False, target
        if abs(programmed - target) >= 0.5 or effective <= 0.0:
            return False, target
        return True, effective

    @staticmethod
    def _override_note(target, effective):
        if abs(effective - target) < 0.5:
            return ""
        return " (programmed %.0f RPM x %.0f%% spindle override)" % (target, 100.0 * effective / target)

    def _fail(self, gcmd, problem):
        if self.printer.lookup_object("pause_resume").is_paused:
            # Called from Resume: refuse, so the return move and RESUME never run.
            raise gcmd.error(problem + "; Resume stopped and the job stays paused.")
        gcmd.respond_raw("!! " + problem + "; job paused without advancing.")
        self.gcode.run_script_from_command("PAUSE_BASE")

    def cmd_stop(self, gcmd):
        self.printer.lookup_object("toolhead").wait_moves()
        self._remote("cnc_spindle_stop")


def load_config(config):
    return CNCSpindleWait(config)
