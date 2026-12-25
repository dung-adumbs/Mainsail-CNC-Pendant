"""Single-authority CNC spindle controller for Moonraker.

Owns hardware PWM, AM32 UART telemetry, safety state, and shaft-RPM control.
GPL-3.0-or-later.
"""

from __future__ import annotations

import asyncio
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import select
import termios
import time
from typing import Optional

from ..common import RequestType


def crc8(data: bytes) -> int:
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


# Operator overrides. Feed per tooth may go to 150% on any tool (23 Dec 2026, by
# request); RPM override stays 20-120%. The Klipper feed macro clamps at the same 150%.
MAX_CHIP_LOAD_OVERRIDE_PERCENT = 150.0
MAX_SPINDLE_OVERRIDE_PERCENT = 120.0
MAX_FEED_PERCENT = 150.0

@dataclass(frozen=True)
class TelemetryFrame:
    temperature_c: float
    voltage_v: float
    current_raw_a: float
    auxiliary_raw: int
    electrical_rpm: int
    shaft_rpm: float


class KissTelemetryParser:
    FRAME_BYTES = 10

    def __init__(self, pole_pairs: float) -> None:
        if pole_pairs <= 0:
            raise ValueError("pole_pairs must be positive")
        self.pole_pairs = pole_pairs
        self.buffer = bytearray()

    def feed(self, data: bytes) -> list[TelemetryFrame]:
        self.buffer.extend(data)
        frames: list[TelemetryFrame] = []
        while len(self.buffer) >= self.FRAME_BYTES:
            packet = self.buffer[: self.FRAME_BYTES]
            if crc8(packet[:9]) != packet[9]:
                del self.buffer[0]
                continue
            electrical_rpm = int.from_bytes(packet[7:9], "big") * 100
            frames.append(
                TelemetryFrame(
                    temperature_c=float(packet[0]),
                    voltage_v=int.from_bytes(packet[1:3], "big") / 100.0,
                    current_raw_a=int.from_bytes(packet[3:5], "big") / 100.0,
                    auxiliary_raw=int.from_bytes(packet[5:7], "big"),
                    electrical_rpm=electrical_rpm,
                    shaft_rpm=electrical_rpm / self.pole_pairs,
                )
            )
            del self.buffer[: self.FRAME_BYTES]
        return frames


@dataclass(frozen=True)
class Settings:
    serial_path: str
    pwm_path: Path
    frequency_hz: float
    kernel_period_ns: int
    pulse_scale: float
    stop_us: float
    minimum_run_us: float
    maximum_run_us: float
    startup_us: float
    minimum_rpm: float
    maximum_rpm: float
    pole_pairs: float
    temperature_warning_c: float
    maximum_temperature_c: float
    telemetry_timeout_s: float
    telemetry_pause_s: float
    control_interval_s: float
    rpm_tolerance: float
    telemetry_log_interval_s: float = 0.2
    feed_update_interval_s: float = 0.5
    minimum_feed_percent: float = 10.0
    # AM32 "3D mode": stop_us is the ESC neutral (about 1500). The PWM clamp never goes
    # below stop_us, so the Pi can never command reverse.
    bidirectional: bool = False
    # Reverse is a separate, deliberate bench action (never G-code). 0 = disabled.
    reverse_min_us: float = 0.0
    reverse_max_s: float = 10.0
    reverse_near_us: float = 0.0   # reverse pulse closest to neutral; 0 = stop_us - 20

    @property
    def forward_span_us(self) -> float:
        return self.maximum_run_us - self.stop_us

    @classmethod
    def from_config(cls, config) -> "Settings":
        frequency_hz = float(config.get("frequency_hz", "100"))
        pulse_scale = float(config.get("pulse_scale", "0.899"))
        kernel_period_ns = int(config.get("kernel_period_ns", "8990000"))
        settings = cls(
            serial_path=config.get("serial", "/dev/serial0"),
            pwm_path=Path(config.get("pwm_path", "/sys/class/pwm/pwmchip0/pwm0")),
            frequency_hz=frequency_hz,
            kernel_period_ns=kernel_period_ns,
            pulse_scale=pulse_scale,
            stop_us=float(config.get("stop_us", "1000")),
            minimum_run_us=float(config.get("minimum_run_us", "1020")),
            maximum_run_us=float(config.get("maximum_run_us", "2000")),
            startup_us=float(config.get("startup_us", "1175")),
            minimum_rpm=float(config.get("minimum_rpm", "2700")),
            maximum_rpm=float(config.get("maximum_rpm", "20700")),
            pole_pairs=float(config.get("pole_pairs", "2")),
            temperature_warning_c=float(config.get("temperature_warning_c", "70")),
            maximum_temperature_c=float(config.get("maximum_temperature_c", "75")),
            telemetry_timeout_s=float(config.get("telemetry_timeout_s", "0.75")),
            telemetry_pause_s=float(config.get("telemetry_pause_s", "15")),
            control_interval_s=float(config.get("control_interval_s", "0.05")),
            rpm_tolerance=float(config.get("rpm_tolerance", "100")),
            telemetry_log_interval_s=float(config.get("telemetry_log_interval_s", "0.2")),
            feed_update_interval_s=float(config.get("feed_update_interval_s", "0.5")),
            minimum_feed_percent=float(config.get("minimum_feed_percent", "10")),
            bidirectional=str(config.get("bidirectional", "false")).strip().lower() in ("1", "true", "yes", "on"),
            reverse_min_us=float(config.get("reverse_min_us", "0")),
            reverse_max_s=float(config.get("reverse_max_s", "10")),
            reverse_near_us=float(config.get("reverse_near_us", "0")),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.frequency_hz <= 0 or self.kernel_period_ns <= 0 or self.pulse_scale <= 0:
            raise ValueError("PWM timing values must be positive")
        if not self.stop_us < self.minimum_run_us <= self.startup_us <= self.maximum_run_us:
            raise ValueError("Expected stop_us < minimum_run_us <= startup_us <= maximum_run_us")
        if not 0 < self.minimum_rpm < self.maximum_rpm:
            raise ValueError("RPM limits are invalid")
        if self.pole_pairs <= 0 or self.telemetry_timeout_s <= 0 or self.control_interval_s <= 0:
            raise ValueError("Telemetry and motor settings must be positive")
        if not self.temperature_warning_c < self.maximum_temperature_c:
            raise ValueError("temperature_warning_c must be below maximum_temperature_c")
        if self.telemetry_pause_s <= self.telemetry_timeout_s:
            raise ValueError("telemetry_pause_s must be longer than telemetry_timeout_s")
        if self.telemetry_log_interval_s <= 0 or self.feed_update_interval_s <= 0:
            raise ValueError("Logging and feed update intervals must be positive")
        if not 0 < self.minimum_feed_percent <= 100:
            raise ValueError("minimum_feed_percent must be within 0-100")
        if self.bidirectional:
            if not 1400 <= self.stop_us <= 1600:
                raise ValueError("bidirectional ESC: stop_us must be the ESC neutral (1400-1600 us)")
            if self.minimum_run_us < self.stop_us + 10:
                raise ValueError("bidirectional ESC: minimum_run_us must clear neutral by at least 10 us")
        elif self.stop_us > 1100:
            raise ValueError("stop_us above 1100 us needs bidirectional = true (AM32 3D mode)")
        if self.reverse_min_us:
            if not self.bidirectional:
                raise ValueError("reverse_min_us needs bidirectional = true")
            if not 700 <= self.reverse_min_us <= self.stop_us - 40:
                raise ValueError("reverse_min_us must be 700 us to 40 us below stop_us")
            if not 0 < self.reverse_max_s <= 60:
                raise ValueError("reverse_max_s must be within 0-60 s")
            if self.reverse_near_us and not self.reverse_min_us < self.reverse_near_us <= self.stop_us - 10:
                raise ValueError("reverse_near_us must be above reverse_min_us and at least 10 us below stop_us")

    @property
    def reverse_enabled(self) -> bool:
        return bool(self.bidirectional and self.reverse_min_us)

    @property
    def reverse_max_us(self) -> float:
        return self.reverse_near_us or (self.stop_us - 20.0)


class HardwarePwm:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.path = settings.pwm_path
        self.pulse_us = settings.stop_us

    def _write(self, name: str, value: int) -> None:
        (self.path / name).write_text(str(value))

    def _duty_ns(self, pulse_us: float) -> int:
        return round(pulse_us * 1000.0 * self.settings.pulse_scale)

    def open_at_stop(self) -> None:
        if not self.path.exists():
            (self.path.parent / "export").write_text("0")
            deadline = time.monotonic() + 2.0
            while not self.path.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
        if not self.path.exists():
            raise RuntimeError(f"PWM channel did not appear at {self.path}")
        self._write("enable", 0)
        self._write("period", self.settings.kernel_period_ns)
        self._write("duty_cycle", self._duty_ns(self.settings.stop_us))
        self._write("enable", 1)
        self.pulse_us = self.settings.stop_us
        self.verify_configuration()

    def verify_configuration(self) -> None:
        period = int((self.path / "period").read_text().strip())
        enabled = int((self.path / "enable").read_text().strip())
        if period != self.settings.kernel_period_ns or enabled != 1:
            raise RuntimeError("PWM sysfs readback does not match the requested safe configuration")

    def set_pulse(self, pulse_us: float) -> None:
        bounded = min(self.settings.maximum_run_us, max(self.settings.stop_us, pulse_us))
        self._write("duty_cycle", self._duty_ns(bounded))
        self.pulse_us = bounded

    def set_reverse_pulse(self, pulse_us: float) -> None:
        """Only path below neutral. Bounded to the configured reverse window."""
        if not self.settings.reverse_enabled:
            raise RuntimeError("Reverse is not enabled in [cnc_spindle].")
        bounded = min(self.settings.reverse_max_us, max(self.settings.reverse_min_us, pulse_us))
        self._write("duty_cycle", self._duty_ns(bounded))
        self.pulse_us = bounded

    def stop(self) -> None:
        self.set_pulse(self.settings.stop_us)

    signal_off = False

    def disable_signal(self) -> None:
        """No pulses at all: the ESC stops the motor and beeps (battery reminder)."""
        self.set_pulse(self.settings.stop_us)
        self._write("enable", 0)
        self.signal_off = True

    def enable_signal(self) -> None:
        """Pulses back on at neutral; the ESC needs a moment to re-arm."""
        self._write("duty_cycle", self._duty_ns(self.settings.stop_us))
        self._write("enable", 1)
        self.pulse_us = self.settings.stop_us
        self.signal_off = False


class SerialTelemetry:
    def __init__(self, path: str, pole_pairs: float) -> None:
        self.path = path
        self.parser = KissTelemetryParser(pole_pairs)
        self.fd: Optional[int] = None
        self.original_attributes = None

    def open(self) -> None:
        self.fd = os.open(self.path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        self.original_attributes = termios.tcgetattr(self.fd)
        attributes = termios.tcgetattr(self.fd)
        attributes[0] = attributes[1] = attributes[3] = 0
        attributes[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attributes[4] = attributes[5] = termios.B115200
        termios.tcsetattr(self.fd, termios.TCSANOW, attributes)
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def read_available(self) -> list[TelemetryFrame]:
        if self.fd is None:
            return []
        ready, _, _ = select.select([self.fd], [], [], 0)
        return self.parser.feed(os.read(self.fd, 4096)) if ready else []

    def close(self) -> None:
        if self.fd is None:
            return
        try:
            if self.original_attributes is not None:
                termios.tcsetattr(self.fd, termios.TCSANOW, self.original_attributes)
        finally:
            os.close(self.fd)
            self.fd = None


def feedback_step(error_rpm: float, actual_rpm: float, tolerance: float) -> float:
    """Bounded feedback-only PWM adjustment for one controller interval."""
    if abs(error_rpm) <= tolerance:
        return 0.0
    if actual_rpm <= 0 and error_rpm > 0:
        return 4.0
    magnitude = abs(error_rpm)
    step = 6.0 if magnitude >= 3000 else 4.0 if magnitude >= 1000 else 2.0 if magnitude >= 300 else 1.0
    return step if error_rpm > 0 else -step


# Accept "maximum PWM reached" only when the shaft really turns at a useful speed.
SATURATION_MIN_FRACTION = 0.5
# Hold the stop pulse this long before a fresh spin-up so the ESC can (re)arm.
ARM_HOLD_S = 1.0


class SpindleController:
    def __init__(self, settings: Settings, pwm: HardwarePwm, telemetry: SerialTelemetry) -> None:
        self.settings = settings
        self.pwm = pwm
        self.telemetry = telemetry
        self.state = "initializing"
        self.message = "Initializing spindle controller."
        self.fault: Optional[str] = None
        self.latest: Optional[TelemetryFrame] = None
        self.last_frame_monotonic: Optional[float] = None
        self.target_rpm = 0.0
        self.programmed_rpm = 0.0
        self.spindle_mode = "cnc"
        self.spindle_override_percent = 100.0
        self.chip_load_override_percent = 100.0
        self.resume_programmed_rpm = 0.0
        self.resume_spindle_override_percent = 100.0
        self.resume_chip_load_override_percent = 100.0
        # Overrides chosen during a tool-change pause for the NEXT spindle start
        # (a tool change stops the spindle, which otherwise resets them to 100%).
        self.next_start_spindle_override_percent: Optional[float] = None
        self.next_start_chip_load_override_percent: Optional[float] = None
        # What the previous tool ran at, shown in the tool-change Resume dialog.
        self.previous_spindle_override_percent = 100.0
        self.previous_chip_load_override_percent = 100.0
        self.restart_required = False
        self.direct_pwm_us: Optional[float] = None
        # Reverse bench mode: active pulse, end time, a request waiting for the shaft to
        # coast to rest, and which direction the shaft may still be coasting in.
        self.reverse_pwm_us: Optional[float] = None
        self.reverse_until: Optional[float] = None
        self.reverse_pending: Optional[tuple] = None
        self.coasting_from: Optional[str] = None
        # Telemetry spike filter (AM32 sends occasional junk RPM frames at start-up).
        self.rejected_frames = 0
        self.spike_candidates: list = []
        # Start watchdog: never climb towards full throttle against a motor that is not turning.
        self.spinup_since: Optional[float] = None
        self.start_attempts = 0
        self.warning: Optional[str] = None
        self.pause_reason: Optional[str] = None
        self.pause_sent = False
        self.ready = False
        # Battery-sag watch: unloaded throttle needed for the same RPM, per spin-up.
        self.unloaded = False
        self.sag_baseline_us: Optional[float] = None
        self.sag_locked_since: Optional[float] = None
        self.sag_high_since: Optional[float] = None
        self.sag_warning: Optional[str] = None
        self.arm_until: Optional[float] = None
        self.reached_target = False
        self.stall_since: Optional[float] = None

    START_TIMEOUT_S = 2.0   # no rotation this long after the start pulse: back to neutral
    START_RETRIES = 2

    SAG_SETTLE_S = 2.0      # locked and unloaded this long before taking the baseline
    SAG_RISE_FRACTION = 0.03  # this much more throttle (3% of the forward span) for the same RPM...
    SAG_PERSIST_S = 5.0     # ...for this long means the battery is sagging

    def _watch_battery_sag(self, moment: float) -> None:
        """Warn when the spindle needs clearly more throttle for the same RPM while unloaded.

        Voltage telemetry is not trustworthy on this ESC, but at a fixed RPM with no
        cutting load the throttle needed rises as the battery voltage falls. Warning only.
        """
        if not self.unloaded:
            self.sag_locked_since = None
            self.sag_high_since = None
            return
        if self.sag_locked_since is None:
            self.sag_locked_since = moment
        if self.sag_baseline_us is None:
            if moment - self.sag_locked_since >= self.SAG_SETTLE_S:
                self.sag_baseline_us = self.pwm.pulse_us
            return
        rise = self.pwm.pulse_us - self.sag_baseline_us
        if rise >= self.SAG_RISE_FRACTION * (self.settings.maximum_run_us - self.settings.stop_us):
            self.sag_high_since = self.sag_high_since or moment
            if moment - self.sag_high_since >= self.SAG_PERSIST_S:
                self.sag_warning = (
                    f"Battery may be getting low: the spindle needs {rise:.0f} µs more throttle for "
                    f"{self.target_rpm:.0f} RPM than at spin-up (unloaded). Plan a battery change."
                )
        else:
            self.sag_high_since = None

    def open(self) -> None:
        self.pwm.open_at_stop()
        self.telemetry.open()
        self.ready = True
        self.state = "stopped"
        self.message = "Spindle stopped."

    def telemetry_age(self, now: Optional[float] = None) -> Optional[float]:
        if self.last_frame_monotonic is None:
            return None
        return (time.monotonic() if now is None else now) - self.last_frame_monotonic

    def telemetry_stale(self, now: Optional[float] = None) -> bool:
        age = self.telemetry_age(now)
        return age is None or age > self.settings.telemetry_timeout_s

    def force_stop(self, message: str, fault: Optional[str] = None, preserve_resume: bool = False) -> None:
        if preserve_resume and self.programmed_rpm > 0:
            self.resume_programmed_rpm = self.programmed_rpm
            self.resume_spindle_override_percent = self.spindle_override_percent
            self.resume_chip_load_override_percent = self.chip_load_override_percent
            self.restart_required = True
        elif not preserve_resume:
            if self.programmed_rpm > 0:
                self.previous_spindle_override_percent = self.spindle_override_percent
                self.previous_chip_load_override_percent = self.chip_load_override_percent
            self.next_start_spindle_override_percent = None
            self.next_start_chip_load_override_percent = None
            self.resume_programmed_rpm = 0.0
            self.resume_spindle_override_percent = 100.0
            self.resume_chip_load_override_percent = 100.0
            self.restart_required = False
        self.target_rpm = 0.0
        self.programmed_rpm = 0.0
        if not preserve_resume:
            self.spindle_override_percent = 100.0
            self.chip_load_override_percent = 100.0
        if self.reverse_pwm_us is not None:
            self.coasting_from = "reverse"
        self.direct_pwm_us = None
        self.reverse_pwm_us = None
        self.reverse_until = None
        self.reverse_pending = None
        self.spinup_since = None
        self.arm_until = None
        self.reached_target = False
        self.stall_since = None
        self.pwm.stop()
        self.state = "fault" if fault else "stopped"
        self.message = message
        self.fault = fault
        self.warning = None
        self.pause_reason = None
        self.pause_sent = False

    def accept_frame(self, frame: TelemetryFrame, now: Optional[float] = None) -> None:
        # Only plausible frames refresh the safety watchdog.
        if not (-20 <= frame.temperature_c <= 200 and 0 <= frame.voltage_v <= 100 and frame.shaft_rpm >= 0):
            return
        moment = time.monotonic() if now is None else now
        if not self._plausible(frame, moment):
            self.rejected_frames += 1
            return
        self.latest = frame
        self.last_frame_monotonic = moment

    SPIKE_RPM_PER_S = 60000.0   # far faster than this motor can change speed
    SPIKE_SLACK_RPM = 2000.0

    CEILING_RPM_PER_US = 45.0    # measured about 32-35 RPM/us unloaded
    CEILING_SLACK_RPM = 3000.0

    def _throttle_ceiling_rpm(self) -> float:
        offset = abs(getattr(self.pwm, "pulse_us", self.settings.stop_us) - self.settings.stop_us)
        return self.CEILING_SLACK_RPM + self.CEILING_RPM_PER_US * offset

    def _plausible(self, frame: TelemetryFrame, moment: float) -> bool:
        """Reject single junk RPM frames; accept a real change once it repeats."""
        if frame.shaft_rpm > 1.8 * self.settings.maximum_rpm:
            return False
        dt = (max(0.0, moment - self.last_frame_monotonic)
              if self.last_frame_monotonic is not None else 1.0)
        allowed = self.SPIKE_SLACK_RPM + self.SPIKE_RPM_PER_S * dt
        # A shaft never turns much faster than the throttle allows; it may still be coasting
        # down from a higher, already accepted speed.
        previous = self.latest.shaft_rpm if self.latest is not None else 0.0
        ceiling = max(self._throttle_ceiling_rpm(), previous + allowed)
        if frame.shaft_rpm > ceiling:
            return False
        if self.latest is None or self.last_frame_monotonic is None:
            return True
        if abs(frame.shaft_rpm - self.latest.shaft_rpm) <= allowed:
            self.spike_candidates = []
            return True
        self.spike_candidates = (self.spike_candidates + [frame.shaft_rpm])[-3:]
        if len(self.spike_candidates) == 3:
            low, high = min(self.spike_candidates), max(self.spike_candidates)
            if high - low <= max(1500.0, 0.15 * high):
                self.spike_candidates = []
                return True
        return False

    def _monitor_running_conditions(self, now: float) -> Optional[str]:
        """Warn and request a machine pause without changing spindle output."""
        self.warning = None
        age = self.telemetry_age(now)
        temperature = self.latest.temperature_c if self.latest else None
        reason = None
        if age is None or age > self.settings.telemetry_timeout_s:
            age_text = "never received" if age is None else f"missing for {age:.1f} s"
            self.warning = f"Spindle telemetry {age_text}; spindle output is being maintained."
            if age is not None and age >= self.settings.telemetry_pause_s:
                reason = f"Spindle telemetry missing for {age:.1f} s"
        if temperature is not None and temperature >= self.settings.temperature_warning_c:
            if temperature >= self.settings.maximum_temperature_c:
                self.warning = (
                    f"ESC temperature {temperature:.0f} °C is at or above the "
                    f"{self.settings.maximum_temperature_c:.0f} °C limit; pause requested, spindle output is being maintained."
                )
                reason = f"ESC temperature reached {temperature:.0f} °C"
            else:
                self.warning = (
                    f"ESC temperature {temperature:.0f} °C is approaching the "
                    f"{self.settings.maximum_temperature_c:.0f} °C pause threshold; spindle output is being maintained."
                )
        # Stall after reaching speed (ESC cut out, battery pulled, cutter jammed): the
        # shaft is far below target while running. Request a controlled pause.
        if (self.reached_target and self.target_rpm > 0 and self.latest is not None
                and not self.telemetry_stale(now) and self.latest.shaft_rpm < 0.3 * self.target_rpm):
            self.stall_since = self.stall_since or now
            if now - self.stall_since >= 1.5:
                self.warning = (f"Spindle stalled: {self.latest.shaft_rpm:.0f} RPM for a "
                                f"{self.target_rpm:.0f} RPM target. Pause requested.")
                reason = reason or f"Spindle stalled at {self.latest.shaft_rpm:.0f} RPM"
        else:
            self.stall_since = None
        if reason and not self.pause_sent:
            self.pause_reason = reason
            return reason
        return None

    def tick(self, now: Optional[float] = None) -> Optional[str]:
        moment = time.monotonic() if now is None else now
        for frame in self.telemetry.read_available():
            self.accept_frame(frame, moment)
        at_rest = (self.latest is not None and not self.telemetry_stale(moment)
                   and self.latest.shaft_rpm == 0)
        if self.coasting_from and at_rest and self.pwm.pulse_us == self.settings.stop_us:
            self.coasting_from = None
        if self.reverse_pending is not None:
            if self.telemetry_stale(moment):
                self.reverse_pending = None
                self.state, self.message = "stopped", "Reverse cancelled: no spindle telemetry."
            elif at_rest and self.coasting_from is None:
                pulse, duration = self.reverse_pending
                self.reverse_pending = None
                self._apply_reverse(pulse, duration, moment)
            else:
                self.state = "coasting"
                self.message = "Coasting to rest before reversing."
                return None
        if self.reverse_pwm_us is not None:
            if moment >= (self.reverse_until or 0):
                self.reverse_pwm_us = None
                self.reverse_until = None
                self.coasting_from = "reverse"
                self.pwm.stop()
                self.state = "stopped"
                self.message = "Reverse finished; neutral sent, coasting to rest."
                return None
            pause_reason = self._monitor_running_conditions(moment)
            self.state = "reverse"
            self.message = (f"REVERSE at {self.reverse_pwm_us:.0f} µs; neutral in "
                            f"{self.reverse_until - moment:.1f} s.")
            return pause_reason
        if self.direct_pwm_us is not None:
            pause_reason = self._monitor_running_conditions(moment)
            self.state = "direct_pwm"
            self.message = f"Holding maintenance PWM {self.direct_pwm_us:.0f} µs."
            return pause_reason
        if self.target_rpm <= 0:
            self.warning = None
            return None
        if self.spindle_mode == "manual":
            self.state = "manual"
            self.message = "Manual spindle selected; operator confirmation controls spindle readiness."
            return None
        pause_reason = self._monitor_running_conditions(moment)
        if pause_reason:
            self.state = "warning"
            self.message = f"Pause requested: {pause_reason}. Maintaining current PWM."
            return pause_reason
        if self.arm_until is not None:
            if moment < self.arm_until:
                self.pwm.stop()
                return pause_reason
            self.arm_until = None
            self.pwm.set_pulse(self.settings.startup_us)
            self.spinup_since = moment
            self.message = "ESC re-armed; starting and acquiring target RPM."
        if self.telemetry_stale(moment) or self.latest is None:
            # Hold the last known-safe output. Never stop a cutter because feedback disappeared.
            self.state = "warning"
            self.message = "RPM feedback unavailable; maintaining current PWM."
            return pause_reason
        if self.latest.shaft_rpm > 0:
            self.spinup_since = None
            self.start_attempts = 0
        elif self.spinup_since is not None and moment - self.spinup_since >= self.START_TIMEOUT_S:
            self.start_attempts += 1
            if self.start_attempts <= self.START_RETRIES:
                self.pwm.stop()
                self.spinup_since = None
                self.arm_until = moment + ARM_HOLD_S
                self.state = "acquiring"
                self.message = (f"Spindle did not turn; neutral sent, retrying start "
                                f"({self.start_attempts}/{self.START_RETRIES}).")
                return pause_reason
            attempts = self.start_attempts
            self.force_stop(f"Spindle did not start after {attempts} attempts; neutral sent.",
                            fault="start_failed")
            self.start_attempts = 0
            self.pause_reason = "Spindle did not start"
            return self.pause_reason
        error = self.target_rpm - self.latest.shaft_rpm
        self.pwm.set_pulse(self.pwm.pulse_us + feedback_step(error, self.latest.shaft_rpm, self.settings.rpm_tolerance))
        if abs(error) <= self.settings.rpm_tolerance:
            if self.warning and self.warning.startswith("Maximum PWM reached"):
                self.warning = None
            self.state = "locked"
            self.reached_target = True
            self.message = "Holding requested shaft RPM."
            self._watch_battery_sag(moment)
        else:
            if error > 0 and self.pwm.pulse_us >= self.settings.maximum_run_us:
                self.warning = (
                    f"Maximum PWM reached at {self.latest.shaft_rpm:.0f} RPM; "
                    f"requested {self.target_rpm:.0f} RPM cannot be reached at present supply voltage/load."
                )
            elif self.warning and self.warning.startswith("Maximum PWM reached"):
                self.warning = None
            self.state = "acquiring"
            self.message = "Adjusting PWM from live shaft-RPM feedback."
        if self.sag_warning and not self.warning:
            self.warning = self.sag_warning
        return pause_reason

    def can_start(self) -> bool:
        if self.spindle_mode == "manual":
            return self.ready
        return bool(
            self.ready
            and not self.telemetry_stale()
            and self.latest
            and self.latest.temperature_c <= self.settings.maximum_temperature_c
        )

    def _update_target(self) -> None:
        requested = self.programmed_rpm * self.spindle_override_percent / 100.0
        self.target_rpm = min(self.settings.maximum_rpm, max(self.settings.minimum_rpm, requested))

    @staticmethod
    def _validate_overrides(spindle_percent: float, chip_percent: float) -> None:
        if not math.isfinite(spindle_percent) or not 20.0 <= spindle_percent <= MAX_SPINDLE_OVERRIDE_PERCENT:
            raise ValueError("Spindle override must be 20-%.0f%%." % MAX_SPINDLE_OVERRIDE_PERCENT)
        if not math.isfinite(chip_percent) or not 20.0 <= chip_percent <= MAX_CHIP_LOAD_OVERRIDE_PERCENT:
            raise ValueError("Chip-load override must be 20-%.0f%%." % MAX_CHIP_LOAD_OVERRIDE_PERCENT)

    def continue_overrides(self) -> dict:
        """The overrides that will apply when a paused job continues, and where they live."""
        if self.restart_required:
            return {"source": "restore", "spindle_percent": self.resume_spindle_override_percent,
                    "chip_percent": self.resume_chip_load_override_percent}
        if self.programmed_rpm > 0:
            return {"source": "running", "spindle_percent": self.spindle_override_percent,
                    "chip_percent": self.chip_load_override_percent}
        return {"source": "next_start",
                "spindle_percent": self.next_start_spindle_override_percent if self.next_start_spindle_override_percent is not None else 100.0,
                "chip_percent": self.next_start_chip_load_override_percent if self.next_start_chip_load_override_percent is not None else 100.0}

    def set_continue_overrides(self, spindle_percent: float, chip_percent: float) -> None:
        """Set the overrides a paused job continues with: restored after an ordinary
        pause, live if the spindle is still turning, or for the next tool's start."""
        self._validate_overrides(spindle_percent, chip_percent)
        if self.restart_required:
            self.resume_spindle_override_percent = spindle_percent
            self.resume_chip_load_override_percent = chip_percent
        elif self.programmed_rpm > 0:
            self.set_overrides(spindle_percent, chip_percent)
        else:
            self.next_start_spindle_override_percent = spindle_percent
            self.next_start_chip_load_override_percent = chip_percent

    def set_overrides(self, spindle_percent: float, chip_percent: float) -> None:
        self._validate_overrides(spindle_percent, chip_percent)
        self.spindle_override_percent = spindle_percent
        self.chip_load_override_percent = chip_percent
        if self.programmed_rpm > 0:
            self._update_target()

    def start_rpm(self, target_rpm: float) -> None:
        if not math.isfinite(target_rpm) or not self.settings.minimum_rpm <= target_rpm <= self.settings.maximum_rpm:
            raise ValueError(
                f"Requested RPM must be {self.settings.minimum_rpm:.0f}-{self.settings.maximum_rpm:.0f}."
            )
        if not self.can_start():
            raise RuntimeError("No fresh spindle telemetry: check that the spindle battery is connected and the ESC is powered.")
        if self.reverse_pwm_us is not None or self.reverse_pending is not None or self.coasting_from == "reverse":
            raise RuntimeError("Spindle is reversing or still coasting from reverse; wait until it reads 0 RPM.")
        already_active = self.target_rpm > 0 or self.direct_pwm_us is not None or (self.latest and self.latest.shaft_rpm > 0)
        restoring = self.restart_required and abs(target_rpm - self.resume_programmed_rpm) < 0.5
        if restoring:
            self.spindle_override_percent = self.resume_spindle_override_percent
            self.chip_load_override_percent = self.resume_chip_load_override_percent
            self.restart_required = False
        elif not already_active:
            self.spindle_override_percent = (self.next_start_spindle_override_percent
                                             if self.next_start_spindle_override_percent is not None else 100.0)
            self.chip_load_override_percent = (self.next_start_chip_load_override_percent
                                               if self.next_start_chip_load_override_percent is not None else 100.0)
        self.next_start_spindle_override_percent = None
        self.next_start_chip_load_override_percent = None
        self.programmed_rpm = target_rpm
        self._update_target()
        self.direct_pwm_us = None
        self.fault = None
        self.warning = None
        self.pause_reason = None
        self.pause_sent = False
        if self.spindle_mode == "manual":
            self.pwm.stop()
            self.state = "manual"
            self.message = "Manual spindle target recorded; waiting on operator confirmation."
            return
        self.reached_target = False
        self.stall_since = None
        if not already_active:
            # New spin-up (start, tool change, battery change): take a fresh sag baseline.
            self.sag_baseline_us = None
            self.sag_locked_since = None
            self.sag_high_since = None
            self.sag_warning = None
        if getattr(self.pwm, "signal_off", False):
            self._restore_signal_for_start()
            self.state = "acquiring"
            self.message = "Spindle signal restored; ESC re-arming at neutral before spin-up."
            return
        spinning = self.latest is not None and self.latest.shaft_rpm > 0 and not self.telemetry_stale()
        if spinning and self.pwm.pulse_us > self.settings.stop_us:
            # Shaft already turning (e.g. RPM change): inherit the throttle, no drop.
            self.arm_until = None
            self.state = "acquiring"
            self.message = "Inheriting active PWM and acquiring target RPM."
            return
        if self.pwm.pulse_us > self.settings.stop_us + 0.5:
            # Throttle raised but shaft not turning (ESC lost power and will not arm
            # at high throttle): send the stop pulse first, then spin up from startup.
            self.pwm.stop()
            self.arm_until = time.monotonic() + ARM_HOLD_S
            self.state = "acquiring"
            self.message = "Shaft not turning: re-arming the ESC at the stop pulse before spin-up."
            return
        self.arm_until = None
        self.pwm.set_pulse(self.settings.startup_us)
        self.spinup_since = time.monotonic()
        self.start_attempts = 0
        self.state = "acquiring"
        self.message = "Starting and acquiring target RPM."

    def set_spindle_mode(self, mode: str) -> None:
        if mode not in ("cnc", "manual"):
            raise ValueError("Spindle mode must be cnc or manual.")
        if self.target_rpm > 0 or self.programmed_rpm > 0:
            raise RuntimeError("Stop the spindle before changing spindle mode.")
        self.spindle_mode = mode
        self.message = "CNC spindle selected." if mode == "cnc" else "Manual spindle selected."

    def hold_direct_pwm(self, pulse_us: float) -> None:
        if not math.isfinite(pulse_us) or not self.settings.minimum_run_us <= pulse_us <= self.settings.maximum_run_us:
            raise ValueError(
                f"pulse_us must be {self.settings.minimum_run_us:.0f}-{self.settings.maximum_run_us:.0f}"
            )
        if not self.can_start():
            raise RuntimeError("Fresh, safe spindle telemetry is required before direct PWM.")
        if self.reverse_pwm_us is not None or self.reverse_pending is not None or self.coasting_from == "reverse":
            raise RuntimeError("Spindle is reversing or still coasting from reverse; wait until it reads 0 RPM.")
        if getattr(self.pwm, "signal_off", False):
            self.pwm.enable_signal()
            raise RuntimeError("Spindle signal was off (battery reminder); restored at neutral. Wait 2 s, then retry.")
        self.target_rpm = 0.0
        self.programmed_rpm = 0.0
        self.direct_pwm_us = pulse_us
        self.fault = None
        self.warning = None
        self.pause_reason = None
        self.pause_sent = False
        self.pwm.set_pulse(pulse_us)
        self.state = "direct_pwm"
        self.message = f"Holding maintenance PWM {pulse_us:.0f} µs."

    SIGNAL_REARM_S = 2.0

    def spindle_idle(self) -> bool:
        return (self.target_rpm <= 0 and self.direct_pwm_us is None and self.reverse_pwm_us is None
                and self.reverse_pending is None and self.pwm.pulse_us == self.settings.stop_us
                and (self.latest is None or self.latest.shaft_rpm == 0))

    def set_signal(self, on: bool) -> bool:
        """Battery reminder: switch the ESC signal off (beeps) only while idle; on at neutral."""
        if not on:
            if not self.spindle_idle() or getattr(self.pwm, "signal_off", False):
                return False
            self.pwm.disable_signal()
            self.message = "Spindle signal off (battery reminder): the ESC beeps until snoozed or unplugged."
            return True
        if getattr(self.pwm, "signal_off", False):
            self.pwm.enable_signal()
            self.message = "Spindle signal restored at neutral."
            return True
        return False

    def _restore_signal_for_start(self) -> None:
        if getattr(self.pwm, "signal_off", False):
            self.pwm.enable_signal()
            # Hold neutral so the ESC re-arms before any throttle.
            self.arm_until = time.monotonic() + self.SIGNAL_REARM_S

    def request_reverse(self, pulse_us: float, duration_s: float) -> None:
        """Deliberate reverse (bench only). Never crosses neutral while turning:
        if the shaft is moving, neutral is sent and reverse starts once it reads 0 RPM."""
        if not self.settings.reverse_enabled:
            raise RuntimeError("Reverse is not enabled in [cnc_spindle] (reverse_min_us).")
        if self.spindle_mode != "cnc":
            raise RuntimeError("Reverse needs the CNC spindle mode.")
        low, high = self.settings.reverse_min_us, self.settings.reverse_max_us
        if not math.isfinite(pulse_us) or not low <= pulse_us <= high:
            raise ValueError(f"Reverse pulse_us must be {low:.0f}-{high:.0f} (lower = faster reverse).")
        if not math.isfinite(duration_s) or not 0.2 <= duration_s <= self.settings.reverse_max_s:
            raise ValueError(f"duration_s must be 0.2-{self.settings.reverse_max_s:.0f} s.")
        if not self.can_start():
            raise RuntimeError("Fresh, safe spindle telemetry is required before reverse.")
        if getattr(self.pwm, "signal_off", False):
            self.pwm.enable_signal()
            raise RuntimeError("Spindle signal was off (battery reminder); restored at neutral. Wait 2 s, then retry.")
        if self.reverse_pwm_us is not None:
            # Already reversing: adjust the speed and duration in place.
            self._apply_reverse(pulse_us, duration_s, time.monotonic())
            return
        moving = self.latest.shaft_rpm > 0 or self.pwm.pulse_us != self.settings.stop_us
        if self.target_rpm > 0 or self.direct_pwm_us is not None or moving:
            self.force_stop("Neutral sent; reverse will start once the spindle coasts to rest.")
            self.coasting_from = "forward"
            self.reverse_pending = (pulse_us, duration_s)
            self.state = "coasting"
            return
        self._apply_reverse(pulse_us, duration_s, time.monotonic())

    def _apply_reverse(self, pulse_us: float, duration_s: float, moment: float) -> None:
        self.fault = None
        self.warning = None
        self.pause_reason = None
        self.pause_sent = False
        self.pwm.set_reverse_pulse(pulse_us)
        self.reverse_pwm_us = self.pwm.pulse_us
        self.reverse_until = moment + duration_s
        self.state = "reverse"
        self.message = f"REVERSE at {self.reverse_pwm_us:.0f} µs for {duration_s:.1f} s."

    def status(self) -> dict:
        frame = self.latest
        ratio = None
        target_ratio = None
        feed_percent = 100.0
        if self.spindle_mode == "manual" and self.programmed_rpm > 0:
            feed_percent = self.chip_load_override_percent
        elif self.programmed_rpm > 0 and frame and not self.telemetry_stale():
            ratio = max(0.0, frame.shaft_rpm / self.programmed_rpm * 100.0)
            target_ratio = max(0.0, frame.shaft_rpm / self.target_rpm * 100.0)
            feed_percent = min(MAX_FEED_PERCENT, max(
                self.settings.minimum_feed_percent,
                ratio * self.chip_load_override_percent / 100.0,
            ))
        # Preserve the existing client vocabulary during the staged UI migration.
        public_state = {
            "locked": "running",
            "acquiring": "adjusting",
            "direct_pwm": "calibrating",
        }.get(self.state, self.state)
        return {
            "state": public_state,
            "message": self.message,
            "fault": self.fault,
            "warning": self.warning,
            "pause_reason": self.pause_reason,
            "pause_sent": self.pause_sent,
            "ready": self.ready,
            "stale": self.telemetry_stale(),
            "telemetry_age": self.telemetry_age(),
            "actual_rpm": frame.shaft_rpm if frame else None,
            "programmed_rpm": self.programmed_rpm,
            "target_rpm": self.target_rpm,
            "rpm_ratio_percent": ratio,
            "rpm_target_achievement_percent": target_ratio,
            "spindle_override_percent": self.spindle_override_percent,
            "chip_load_override_percent": self.chip_load_override_percent,
            "continue_overrides": self.continue_overrides(),
            "previous_spindle_override_percent": self.previous_spindle_override_percent,
            "previous_chip_load_override_percent": self.previous_chip_load_override_percent,
            "maximum_chip_load_override_percent": MAX_CHIP_LOAD_OVERRIDE_PERCENT,
            "maximum_spindle_override_percent": MAX_SPINDLE_OVERRIDE_PERCENT,
            "restart_required": self.restart_required,
            "resume_programmed_rpm": self.resume_programmed_rpm,
            "cut_feed_percent": feed_percent,
            "spindle_feed_percent": feed_percent,
            "electrical_rpm": frame.electrical_rpm if frame else None,
            "temperature": frame.temperature_c if frame else None,
            "temperature_limit": self.settings.maximum_temperature_c,
            "temperature_warning": self.settings.temperature_warning_c,
            "voltage": frame.voltage_v if frame else None,
            "voltage_adc_raw": frame.auxiliary_raw if frame else None,
            "current": None,
            "current_raw": frame.current_raw_a if frame else None,
            "current_estimated": False,
            "pwm_us": self.pwm.pulse_us,
            "pwm_frequency_hz": self.settings.frequency_hz,
            "pwm_period_ns": self.settings.kernel_period_ns,
            "pwm_duty_ns": self.pwm._duty_ns(self.pwm.pulse_us),
            "control_mode": ("reverse" if self.reverse_pwm_us is not None else "direct_pwm"
                             if self.direct_pwm_us is not None else "closed_loop_rpm"),
            "spindle_mode": self.spindle_mode,
            "can_start": self.can_start(),
            "can_stop": self.ready,
            "minimum_rpm": self.settings.minimum_rpm,
            "maximum_rpm": self.settings.maximum_rpm,
            "minimum_calibration_pulse_us": self.settings.minimum_run_us,
            "maximum_pulse_us": self.settings.maximum_run_us,
            "startup_pulse_us": self.settings.startup_us,
            "stop_pulse_us": self.settings.stop_us,
            "esc_bidirectional": bool(getattr(self.settings, "bidirectional", False)),
            "reverse_enabled": bool(getattr(self.settings, "reverse_enabled", False)),
            "reverse_min_pulse_us": getattr(self.settings, "reverse_min_us", 0.0) or None,
            "reverse_active": self.reverse_pwm_us is not None,
            "reverse_pending": self.reverse_pending is not None,
            "reverse_remaining_s": (max(0.0, self.reverse_until - time.monotonic())
                                    if self.reverse_until is not None else None),
            "coasting_from": self.coasting_from,
            "signal_off": bool(getattr(self.pwm, "signal_off", False)),
            "rejected_telemetry_frames": self.rejected_frames,
            "rpm_deadband": self.settings.rpm_tolerance,
            "telemetry_pause_s": self.settings.telemetry_pause_s,
        }

    def close(self) -> None:
        try:
            if self.ready:
                self.force_stop("Moonraker is stopping; stop signal retained.")
        finally:
            self.telemetry.close()
            self.ready = False


class CNCSpindle:
    """Thin Moonraker adapter around the testable controller."""

    def __init__(self, config) -> None:
        self.server = config.get_server()
        self.klippy_apis = self.server.lookup_component("klippy_apis")
        self.settings = Settings.from_config(config)
        self.controller = SpindleController(
            self.settings,
            HardwarePwm(self.settings),
            SerialTelemetry(self.settings.serial_path, self.settings.pole_pairs),
        )
        self.task: Optional[asyncio.Task] = None
        self.lock = asyncio.Lock()
        self.wait_status_path = Path(config.get(
            "wait_status_path",
            str(Path.home() / "printer_data" / "comms" / "cnc-spindle-status.json"),
        ))
        self.telemetry_log_path = Path(config.get(
            "telemetry_log_path", "/home/dunga/printer_data/logs/cnc-spindle-telemetry.csv"
        ))
        self.next_log_at = 0.0
        self.next_context_at = 0.0
        self.next_feed_at = 0.0
        self.last_feed_percent = 100.0
        self.klippy_context: dict = {}
        endpoints = (
            ("status", RequestType.GET),
            ("start", RequestType.POST),
            ("mode", RequestType.POST),
            ("override", RequestType.POST),
            ("pause_spindle", RequestType.POST),
            ("pulse", RequestType.POST),
            ("reverse", RequestType.POST),
            ("stop", RequestType.POST),
        )
        for name, method in endpoints:
            self.server.register_endpoint(f"/machine/cnc_spindle/{name}", method, getattr(self, f"_{name}"))
        self.server.register_remote_method("cnc_spindle_start_rpm", self._remote_start_rpm)
        self.server.register_remote_method("cnc_spindle_stop", self._remote_stop)
        self.server.register_remote_method("cnc_spindle_signal", self._remote_signal)

    async def component_init(self) -> None:
        try:
            self.controller.open()
            self._publish_wait_status()
            self.task = asyncio.create_task(self._control_loop())
        except Exception as error:
            self.controller.state = "fault"
            self.controller.fault = "initialization_failed"
            self.controller.message = f"Spindle controller unavailable: {error}"

    def _background(self, name: str, coroutine) -> None:
        """Run one Klipper interaction per name without blocking the control loop.

        A G-code request waits for Klipper's G-code queue. While Klipper is inside
        the spindle-at-speed barrier (CNC_SPINDLE_SET) that queue is busy, so an
        awaited request froze this loop: PWM stopped ramping and the wait status
        went stale, so the barrier could never see the spindle reach speed.
        """
        tasks = self.__dict__.setdefault("_klippy_tasks", {})
        running = tasks.get(name)
        if running is not None and not running.done():
            coroutine.close()
            return
        task = asyncio.ensure_future(coroutine)
        tasks[name] = task
        def done(finished: asyncio.Task) -> None:
            if not finished.cancelled() and finished.exception() is not None:
                self.controller.warning = f"Klipper request '{name}' failed: {finished.exception()}"
        task.add_done_callback(done)

    async def _request_pause(self, reason: str) -> None:
        try:
            await self.klippy_apis.run_gcode("PAUSE")
            self.controller.message = f"Machine pause requested: {reason}. Spindle output maintained."
        except Exception as pause_error:
            self.controller.warning = f"Unable to request PAUSE: {pause_error}. Spindle output maintained."

    PAUSED_TELEMETRY_STOP_S = 3.0

    async def _control_step(self) -> None:
        context = getattr(self, "klippy_context", {}) or {}
        self.controller.unloaded = context.get("feed_mode") == "travel" and context.get("job_state") == "printing"
        pause_reason = self.controller.tick()
        age = self.controller.telemetry_age()
        if (context.get("job_state") == "paused" and self.controller.target_rpm > 0
                and self.controller.spindle_mode != "manual"
                and (age is None or age > self.PAUSED_TELEMETRY_STOP_S)):
            # Paused means the tool has lifted clear, so there is no cut to protect.
            # Without telemetry (battery removed) holding throttle only stops the ESC
            # re-arming. Stop now; Resume restarts the remembered RPM from rest.
            self.controller.force_stop(
                "Spindle telemetry lost while paused (battery removed?): stop pulse sent. Resume restarts the spindle.",
                preserve_resume=True)
        if self.controller.fault == "runtime_error":
            self.controller.fault = None
        now = time.monotonic()
        if now >= self.next_context_at:
            self._background("context", self._refresh_klippy_context())
            self.next_context_at = now + 1.0
        if now >= self.next_feed_at:
            self._background("feed", self._apply_spindle_feed())
            self.next_feed_at = now + self.settings.feed_update_interval_s
        if now >= self.next_log_at:
            self._log_telemetry()
            self.next_log_at = now + self.settings.telemetry_log_interval_s
        self._publish_wait_status()
        if pause_reason and not self.controller.pause_sent:
            self.controller.pause_sent = True
            self._background("pause", self._request_pause(pause_reason))

    async def _control_loop(self) -> None:
        while True:
            await asyncio.sleep(self.settings.control_interval_s)
            try:
                await self._control_step()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if (self.controller.target_rpm > 0 or self.controller.direct_pwm_us is not None
                        or self.controller.reverse_pwm_us is not None):
                    self.controller.state = "warning"
                    self.controller.fault = "runtime_error"
                    self.controller.warning = f"Spindle controller error: {error}. Output maintained; operator action required."
                else:
                    self.controller.state = "stopped"
                    self.controller.fault = None
                    self.controller.warning = f"Controller integration temporarily unavailable: {error}."

    async def _status(self, request) -> dict:
        result = self.controller.status()
        result.update({
            "manual_feed_percent": self.klippy_context.get("manual_feed_percent"),
            "rapid_override_percent": self.klippy_context.get("manual_feed_percent"),
            "effective_feed_percent": self.klippy_context.get("effective_feed_percent"),
            "feed_mode": self.klippy_context.get("feed_mode", "travel"),
            "job_state": self.klippy_context.get("job_state", "unknown"),
            "spindle_feed_applied_percent": (
                result["cut_feed_percent"] if self.klippy_context.get("feed_mode") == "cut"
                else self.klippy_context.get("manual_feed_percent", 100.0)
            ),
            "telemetry_log_path": str(self.telemetry_log_path),
        })
        return result

    async def _refresh_klippy_context(self) -> None:
        status = await self.klippy_apis.query_objects({
            "print_stats": ["filename", "state"],
            "virtual_sdcard": ["file_position", "file_size", "progress"],
            "gcode_move": ["speed_factor"],
            "save_variables": ["variables"],
            "gcode_macro CNC_SPINDLE_FEED_MODE": ["cutting"],
        }, default={})
        variables = status.get("save_variables", {}).get("variables", {})
        manual = float(variables.get("cnc_run_speed", 100.0))
        self.klippy_context = {
            "filename": status.get("print_stats", {}).get("filename", ""),
            "job_state": status.get("print_stats", {}).get("state", "unknown"),
            "file_position": status.get("virtual_sdcard", {}).get("file_position"),
            "file_size": status.get("virtual_sdcard", {}).get("file_size"),
            "manual_feed_percent": manual,
            "effective_feed_percent": float(status.get("gcode_move", {}).get("speed_factor", 1.0)) * 100.0,
            "feed_mode": "cut" if status.get("gcode_macro CNC_SPINDLE_FEED_MODE", {}).get("cutting", 0) else "travel",
        }
        # CANCEL_PRINT normally reaches M5 through the client macro, but the Pi
        # is the spindle authority and must also fail safe if that G-code path
        # is interrupted.  Never preserve a restart target after a terminal job
        # state: cancelled/error/complete means output must be the stop pulse.
        terminal = self.klippy_context["job_state"] in ("cancelled", "error", "complete")
        if terminal and (self.controller.target_rpm > 0 or self.controller.direct_pwm_us is not None
                         or self.controller.reverse_pwm_us is not None):
            async with self.lock:
                self.controller.force_stop(
                    f"Spindle stopped because job state is {self.klippy_context['job_state']}.")
                self._publish_wait_status()

    async def _apply_spindle_feed(self) -> None:
        spindle = self.controller.status()["cut_feed_percent"]
        # A stale stream holds the last multiplier; telemetry loss is handled by
        # the existing warning/pause policy and must not suddenly accelerate motion.
        if self.controller.target_rpm > 0 and not self.controller.telemetry_stale():
            desired = round(float(spindle))
        elif self.controller.target_rpm <= 0:
            desired = 100
        else:
            desired = self.last_feed_percent
        manual = float(self.klippy_context.get("manual_feed_percent", 100.0))
        effective = float(self.klippy_context.get("effective_feed_percent", manual))
        expected = desired if self.klippy_context.get("feed_mode") == "cut" else manual
        if desired != self.last_feed_percent or abs(effective - expected) >= 0.6:
            await self.klippy_apis.run_gcode(f"CNC_SPINDLE_FEED_SCALE S={desired:.0f}")
            self.last_feed_percent = float(desired)

    def _log_telemetry(self) -> None:
        result = self.controller.status()
        if result["target_rpm"] <= 0 and self.klippy_context.get("job_state") not in ("printing", "paused"):
            return
        fields = (
            "timestamp_utc", "job_state", "filename", "file_position", "file_size",
            "controller_state", "programmed_rpm", "spindle_override_percent", "target_rpm",
            "actual_rpm", "rpm_ratio_percent", "rpm_target_achievement_percent",
            "pwm_us", "voltage_v", "current_raw_a", "temperature_c", "telemetry_age_s",
            "telemetry_stale", "rapid_override_percent", "chip_load_override_percent", "cut_feed_percent", "feed_mode",
            "effective_feed_percent", "warning",
        )
        row = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "job_state": self.klippy_context.get("job_state"),
            "filename": self.klippy_context.get("filename"),
            "file_position": self.klippy_context.get("file_position"),
            "file_size": self.klippy_context.get("file_size"),
            "controller_state": result["state"],
            "programmed_rpm": result["programmed_rpm"],
            "spindle_override_percent": result["spindle_override_percent"],
            "target_rpm": result["target_rpm"],
            "actual_rpm": result["actual_rpm"],
            "rpm_ratio_percent": result["rpm_ratio_percent"],
            "rpm_target_achievement_percent": result["rpm_target_achievement_percent"],
            "pwm_us": result["pwm_us"],
            "voltage_v": result["voltage"],
            "current_raw_a": result["current_raw"],
            "temperature_c": result["temperature"],
            "telemetry_age_s": result["telemetry_age"],
            "telemetry_stale": result["stale"],
            "rapid_override_percent": self.klippy_context.get("manual_feed_percent"),
            "chip_load_override_percent": result["chip_load_override_percent"],
            "cut_feed_percent": self.last_feed_percent,
            "feed_mode": self.klippy_context.get("feed_mode", "travel"),
            "effective_feed_percent": self.klippy_context.get("effective_feed_percent"),
            "warning": result["warning"],
        }
        log_path = self.telemetry_log_path
        expected_header = ",".join(fields)
        if log_path.exists() and log_path.stat().st_size:
            existing_header = log_path.open("r", encoding="utf-8").readline().rstrip("\r\n")
            if existing_header != expected_header:
                log_path = log_path.with_name(f"{log_path.stem}-operator-model-v2{log_path.suffix}")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not log_path.exists() or log_path.stat().st_size == 0
        with log_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            if new_file:
                writer.writeheader()
            writer.writerow(row)

    def _publish_wait_status(self) -> None:
        result = self.controller.status()
        payload = {
            "updated": time.time(),
            "state": result["state"],
            "target_rpm": result["target_rpm"],
            # G-code RPM before the operator spindle override; the Klipper barrier
            # matches its request on this and waits for target_rpm (the held speed).
            "programmed_rpm": self.controller.programmed_rpm,
            "spindle_override_percent": self.controller.spindle_override_percent,
            "actual_rpm": result["actual_rpm"],
            "pwm_us": result["pwm_us"],
            "maximum_pulse_us": result["maximum_pulse_us"],
            "stale": result["stale"],
            "warning": result["warning"],
            "start_rejected": self.__dict__.get("start_rejected"),
            "signal_off": result.get("signal_off", False),
        }
        self.wait_status_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.wait_status_path.with_suffix(self.wait_status_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, separators=(",", ":")))
        os.replace(temporary, self.wait_status_path)

    async def _start(self, request) -> dict:
        """Manual spindle start/set (Pendant, no job). Jobs use M3 and the RPM override."""
        await self._refresh_klippy_context()
        if self.klippy_context.get("job_state") in ("printing", "paused"):
            raise self.server.error("During a job, change spindle speed with the RPM override.", 409)
        async with self.lock:
            try:
                target = float(request.get_str("target_rpm"))
                self.controller.start_rpm(target)
            except ValueError as error:
                raise self.server.error(str(error), 400) from error
            except RuntimeError as error:
                raise self.server.error(str(error), 409) from error
            return self.controller.status()

    async def _mode(self, request) -> dict:
        await self._refresh_klippy_context()
        if self.klippy_context.get("job_state") == "printing":
            raise self.server.error("Pause the job and stop the spindle before changing spindle mode.", 409)
        async with self.lock:
            try:
                self.controller.set_spindle_mode(request.get_str("mode"))
            except ValueError as error:
                raise self.server.error(str(error), 400) from error
            except RuntimeError as error:
                raise self.server.error(str(error), 409) from error
            return await self._status(request)

    async def _pulse(self, request) -> dict:
        async with self.lock:
            if request.get_str("confirm", "") != "ROUTER_CLEAR":
                raise self.server.error("confirm=ROUTER_CLEAR is required", 400)
            try:
                pulse = float(request.get_str("pulse_us"))
                self.controller.hold_direct_pwm(pulse)
            except ValueError as error:
                raise self.server.error(str(error), 400) from error
            except RuntimeError as error:
                raise self.server.error(str(error), 409) from error
            return self.controller.status()

    REVERSE_CONFIRM = "REVERSE_SPINDLE_NO_TOOL_LOADED"

    async def _reverse(self, request) -> dict:
        """Bench reverse. Deliberately not wired to the Pendant or G-code."""
        async with self.lock:
            if request.get_str("confirm", "") != self.REVERSE_CONFIRM:
                raise self.server.error(f"confirm={self.REVERSE_CONFIRM} is required", 400)
            if self.klippy_context.get("job_state") in ("printing", "paused"):
                raise self.server.error("Reverse is refused while a job is running or paused.", 409)
            try:
                self.controller.request_reverse(float(request.get_str("pulse_us")),
                                                float(request.get_str("duration_s", "3")))
            except ValueError as error:
                raise self.server.error(str(error), 400) from error
            except RuntimeError as error:
                raise self.server.error(str(error), 409) from error
            self._publish_wait_status()
            return self.controller.status()

    async def _stop(self, request) -> dict:
        return await self._pause_or_stop("Spindle stopped from client.")

    async def _pause_spindle(self, request) -> dict:
        return await self._pause_or_stop("Spindle paused for job recovery.", require_job=True)

    async def _pause_or_stop(self, message: str, require_job: bool = False) -> dict:
        await self._refresh_klippy_context()
        state = self.klippy_context.get("job_state")
        active = state in ("printing", "paused")
        if require_job and not active:
            raise self.server.error("Pause Spindle is available only during a running or paused job.", 409)
        if state == "printing":
            await self.klippy_apis.run_gcode("PAUSE_BASE")
            for _ in range(50):
                await asyncio.sleep(0.1)
                await self._refresh_klippy_context()
                if self.klippy_context.get("job_state") == "paused":
                    break
            else:
                raise self.server.error("The job did not confirm Pause; spindle output was not changed.", 409)
            # PAUSE_BASE schedules the protected retract.  Do not remove spindle
            # power until that queued motion has actually completed.
            await self.klippy_apis.run_gcode("M400")
        async with self.lock:
            self.controller.force_stop(message, preserve_resume=active)
            self._publish_wait_status()
            return await self._status(None)

    async def _override(self, request) -> dict:
        async with self.lock:
            try:
                spindle = float(request.get_str("spindle_percent", str(self.controller.spindle_override_percent)))
                chip = float(request.get_str("chip_percent", str(self.controller.chip_load_override_percent)))
                if chip > 100.0 and request.get_str("confirm", "") != "HIGHER_CHIP_LOAD":
                    raise self.server.error("confirm=HIGHER_CHIP_LOAD is required above 100% chip load", 400)
                if request.get_str("apply", "now") == "continue":
                    self.controller.set_continue_overrides(spindle, chip)
                else:
                    self.controller.set_overrides(spindle, chip)
            except ValueError as error:
                raise self.server.error(str(error), 400) from error
            return await self._status(request)

    async def _remote_start_rpm(self, target_rpm: float) -> None:
        """Accept a validated shaft-RPM request from Klipper M3."""
        async with self.lock:
            try:
                self.controller.start_rpm(float(target_rpm))
                self.start_rejected = None
                self._publish_wait_status()
            except (TypeError, ValueError, RuntimeError) as error:
                self.start_rejected = str(error)
                self.controller.warning = f"G-code spindle start rejected: {error}"
                self.controller.pause_reason = "G-code spindle start rejected"
                self._publish_wait_status()

    async def _remote_signal(self, on: bool = True) -> None:
        """Klipper battery reminder: ESC signal off (beeps) while idle, back on at neutral."""
        async with self.lock:
            self.controller.set_signal(bool(on))
            self._publish_wait_status()

    async def _remote_stop(self) -> None:
        """Apply the stop pulse (ESC zero throttle) from Klipper M5."""
        async with self.lock:
            self.controller.force_stop("Spindle stopped by G-code M5.")
            self._publish_wait_status()

    async def force_job_stop(self, message: str) -> None:
        """Force the stop pulse without preserving a resumable spindle target."""
        async with self.lock:
            self.controller.force_stop(message)
            self._publish_wait_status()

    async def prepare_job_resume(self, target_rpm: float) -> dict:
        """Restart and verify the paused job spindle before any Resume motion."""
        async with self.lock:
            self.controller.start_rpm(float(target_rpm))
            effective_target = self.controller.target_rpm
            self._publish_wait_status()
            if self.controller.spindle_mode == "manual":
                return {"ready": True, "mode": "manual_confirmed", "actual_rpm": None}
        stable_since = None
        saturated_since = None
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            await asyncio.sleep(0.05)
            result = self.controller.status()
            now = time.monotonic()
            actual = result.get("actual_rpm")
            locked = (
                not result.get("stale") and actual is not None
                and abs(float(result.get("target_rpm", 0.0)) - effective_target) < 0.5
                and abs(float(actual) - effective_target) <= self.settings.rpm_tolerance
            )
            if locked:
                stable_since = stable_since or now
                if now - stable_since >= 0.5:
                    return {"ready": True, "mode": "locked", "actual_rpm": actual}
            else:
                stable_since = None
            saturated = (
                not result.get("stale") and actual is not None
                and result.get("pwm_us", 0.0) >= self.settings.maximum_run_us - 0.5
                # Full throttle with the shaft stalled or not turning (ESC not armed,
                # battery removed) is a failure, never "maximum achievable speed".
                and float(actual) >= SATURATION_MIN_FRACTION * effective_target
            )
            if saturated:
                saturated_since = saturated_since or now
                if now - saturated_since >= 0.5:
                    return {"ready": True, "mode": "maximum_pwm", "actual_rpm": actual}
            else:
                saturated_since = None
        await self.force_job_stop(
            f"Spindle stopped because {target_rpm:.0f} RPM was not ready before timeout.")
        raise RuntimeError(f"Spindle did not become ready at {target_rpm:.0f} RPM; job remains paused.")

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        self.controller.close()


def load_component(config):
    return CNCSpindle(config)

