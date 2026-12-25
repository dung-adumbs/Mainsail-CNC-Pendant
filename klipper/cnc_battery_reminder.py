"""Spindle battery reminder (Klipper extra).

Reads the spindle status file that the Moonraker spindle controller writes about
20 times a second. Fresh ESC telemetry means the spindle battery is connected.
When the spindle has been idle with the battery connected for `idle_minutes`,
the work light flashes and a warning is sent to the console/message line until
the battery is unplugged, the spindle runs, or CNC_BATTERY_SNOOZE is used
(another `snooze_minutes`).

While the reminder is active it also asks the Pi to switch the ESC signal off:
with no signal the ESC stops the motor and beeps. The signal returns at neutral
on snooze, on unplugging, or on any spindle start. If ESC telemetry stops while
the signal is off, the signal is briefly restored to check whether the battery
is still connected.
"""

import json
import time


class CNCBatteryReminder:
    CHECK_INTERVAL = 1.0

    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        self.status_path = config.get("status_path", "/home/dunga/printer_data/comms/cnc-spindle-status.json")
        self.idle_seconds = config.getfloat("idle_minutes", 15.0, above=0.0) * 60.0
        self.snooze_seconds = config.getfloat("snooze_minutes", 15.0, above=0.0) * 60.0
        self.led_name = config.get("led", "work_lights")
        self.flash_period = config.getfloat("flash_period", 3.0, above=0.5)
        self.signal_off_enabled = config.getboolean("signal_off", True)
        self.signal_requested_off = False
        self.probe_until = None
        self.idle_since = None
        self.snooze_until = 0.0
        self.active = False
        self.connected = False
        self.spinning = False
        self.announced = False
        self.restore_white = None
        self.blink_step = 0
        self.led = None
        self.check_timer = self.reactor.register_timer(self._check)
        self.flash_timer = self.reactor.register_timer(self._flash)
        self.gcode.register_command("CNC_BATTERY_SNOOZE", self.cmd_snooze,
                                    desc="Snooze the spindle battery reminder")
        self.gcode.register_command("CNC_BATTERY_REMINDER", self.cmd_report,
                                    desc="Report the spindle battery reminder state")
        self.printer.register_event_handler("klippy:ready", self._ready)

    # ---- state -------------------------------------------------------
    def _ready(self):
        try:
            self.led = self.printer.lookup_object("led " + self.led_name)
        except Exception:
            self.led = None
        self.reactor.update_timer(self.check_timer, self.reactor.NOW)

    def _read(self):
        try:
            with open(self.status_path, "r", encoding="utf-8") as stream:
                return json.load(stream)
        except (OSError, ValueError, TypeError):
            return None

    def evaluate(self, status, now, wall_now=None):
        """Update connected/idle/active from one status sample. Returns active."""
        wall_now = time.time() if wall_now is None else wall_now
        fresh = status is not None and wall_now - float(status.get("updated", 0.0)) < 3.0
        self.connected = bool(fresh and not status.get("stale"))
        self.spinning = bool(status) and (
            float(status.get("target_rpm") or 0.0) > 0.0
            or float(status.get("actual_rpm") or 0.0) > 0.0
            or status.get("state") in ("reverse", "direct_pwm", "coasting", "adjusting", "running", "acquiring"))
        if not self.connected or self.spinning:
            self.idle_since = None
            self.active = False
            self.announced = False
            return False
        if self.idle_since is None:
            self.idle_since = now
        self.active = now >= max(self.idle_since + self.idle_seconds, self.snooze_until)
        if not self.active:
            self.announced = False
        return self.active

    def _signal(self, on):
        try:
            self.printer.lookup_object("webhooks").call_remote_method("cnc_spindle_signal", on=bool(on))
        except Exception:
            pass
        self.signal_requested_off = not on

    def _check(self, eventtime):
        was_active = self.active
        status = self._read()
        try:
            stale = status is None or status.get("stale") or time.time() - float(status.get("updated", 0.0)) >= 3.0
            if self.signal_requested_off and stale:
                # Telemetry may stop because there is no signal: restore it and look again.
                if self.probe_until is None:
                    self.probe_until = eventtime + 6.0
                    self._signal(True)
                    self.signal_requested_off = True   # still ours to turn back off
                if eventtime < self.probe_until:
                    return eventtime + self.CHECK_INTERVAL
            self.probe_until = None
            self.evaluate(status, eventtime)
        except Exception:
            self.active = False
        if self.active and self.signal_off_enabled and not (status or {}).get("signal_off"):
            self._signal(False)
        elif not self.active and self.signal_requested_off:
            self._signal(True)
        if self.active and not was_active:
            self._start_flashing(eventtime)
        elif was_active and not self.active:
            self._stop_flashing()
        if self.active and not self.announced:
            self.announced = True
            minutes = (eventtime - (self.idle_since or eventtime)) / 60.0
            self.gcode.respond_raw(
                "!! Spindle battery still connected: spindle idle %.0f min. "
                "Unplug the battery, or CNC_BATTERY_SNOOZE for %.0f more minutes."
                % (minutes, self.snooze_seconds / 60.0))
        return eventtime + self.CHECK_INTERVAL

    # ---- light -------------------------------------------------------
    def _white(self, eventtime):
        if self.led is None:
            return None
        try:
            return float(self.led.get_status(eventtime)["color_data"][0][3])
        except Exception:
            return None

    def _set_white(self, value):
        if self.led is None or value is None:
            return
        try:
            self.gcode.run_script("SET_LED LED=%s WHITE=%.3f SYNC=0" % (self.led_name, value))
        except Exception:
            pass

    def _other_warning_running(self):
        """The stepper idle warning also flashes this light; let it have the light."""
        macro = self.printer.lookup_object("gcode_macro _LED_IDLE_STATE", None)
        if macro is None:
            return False
        try:
            return int(macro.variables.get("automatic", 0)) == 1
        except Exception:
            return False

    def _start_flashing(self, eventtime):
        self.restore_white = self._white(eventtime)
        self.blink_step = 0
        self.reactor.update_timer(self.flash_timer, self.reactor.NOW)

    def _stop_flashing(self):
        self.reactor.update_timer(self.flash_timer, self.reactor.NEVER)
        if self.restore_white is not None and not self._other_warning_running():
            self._set_white(self.restore_white)
        self.restore_white = None

    def _flash(self, eventtime):
        if not self.active or self.led is None:
            return self.reactor.NEVER
        if self._other_warning_running():
            return eventtime + self.flash_period
        steady = self.restore_white if self.restore_white is not None else 0.7
        bright = steady if steady >= 0.3 else 1.0
        # Three quick blinks (off / on), then hold steady until the next period.
        if self.blink_step < 6:
            self._set_white(0.0 if self.blink_step % 2 == 0 else bright)
            self.blink_step += 1
            return eventtime + 0.18
        self._set_white(steady)
        self.blink_step = 0
        return eventtime + self.flash_period

    # ---- commands ----------------------------------------------------
    def cmd_snooze(self, gcmd):
        minutes = gcmd.get_float("MINUTES", self.snooze_seconds / 60.0, minval=1.0, maxval=240.0)
        now = self.reactor.monotonic()
        self.snooze_until = now + minutes * 60.0
        if self.active:
            self.active = False
            self._stop_flashing()
        if self.signal_requested_off:
            self._signal(True)
        self.announced = False
        gcmd.respond_info("Spindle battery reminder snoozed for %.0f minutes." % minutes)

    def cmd_report(self, gcmd):
        s = self.get_status(self.reactor.monotonic())
        gcmd.respond_info("Battery connected: %s; spindle idle: %s s; reminder active: %s; snoozed: %s s"
                          % (s["battery_connected"], s["idle_seconds"], s["active"], s["snoozed_seconds"]))

    def get_status(self, eventtime):
        idle = 0.0 if self.idle_since is None else max(0.0, eventtime - self.idle_since)
        due = None if self.idle_since is None else max(self.idle_since + self.idle_seconds, self.snooze_until)
        return {
            "active": self.active,
            "battery_connected": self.connected,
            "idle_seconds": round(idle),
            "due_in_seconds": None if due is None else round(max(0.0, due - eventtime)),
            "snoozed_seconds": round(max(0.0, self.snooze_until - eventtime)),
            "idle_minutes": self.idle_seconds / 60.0,
            "snooze_minutes": self.snooze_seconds / 60.0,
            "signal_off_requested": self.signal_requested_off,
        }


def load_config(config):
    return CNCBatteryReminder(config)
