import asyncio
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.modules.setdefault("termios", types.SimpleNamespace())
package = types.ModuleType("moonraker.components")
package.__path__ = []
sys.modules["moonraker"] = types.ModuleType("moonraker")
sys.modules["moonraker.components"] = package
common = types.ModuleType("moonraker.common")
common.RequestType = types.SimpleNamespace(GET="GET", POST="POST")
sys.modules["moonraker.common"] = common
path = Path(__file__).resolve().parents[1] / "moonraker" / "cnc_spindle.py"
spec = importlib.util.spec_from_file_location("moonraker.components.cnc_spindle_test", path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class Pwm:
    pulse_us = 1200.0
    def set_pulse(self, value): self.pulse_us = value
    def stop(self): self.pulse_us = 1000.0
    def _duty_ns(self, value): return int(value * 1000)


class Telemetry:
    def read_available(self): return []


def settings():
    return types.SimpleNamespace(
        minimum_rpm=2700.0, maximum_rpm=20700.0, stop_us=1000.0,
        startup_us=1175.0, minimum_run_us=1020.0, maximum_run_us=2000.0,
        rpm_tolerance=100.0, telemetry_timeout_s=1.0,
        maximum_temperature_c=75.0, temperature_warning_c=70.0,
        minimum_feed_percent=10.0, frequency_hz=100.0,
        kernel_period_ns=8990000, telemetry_pause_s=15.0,
    )


class PauseSpindleTest(unittest.TestCase):
    def controller(self):
        ctl = module.SpindleController(settings(), Pwm(), Telemetry())
        ctl.ready = True
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0)
        ctl.last_frame_monotonic = module.time.monotonic()
        return ctl

    def test_pause_stop_preserves_and_resume_restores(self):
        ctl = self.controller()
        ctl.start_rpm(16000)
        ctl.set_overrides(95, 90)
        ctl.force_stop("battery", preserve_resume=True)
        self.assertEqual(ctl.pwm.pulse_us, 1000)
        self.assertTrue(ctl.restart_required)
        self.assertEqual(ctl.resume_programmed_rpm, 16000)
        ctl.start_rpm(16000)
        self.assertFalse(ctl.restart_required)
        self.assertEqual(ctl.target_rpm, 15200)
        self.assertEqual(ctl.chip_load_override_percent, 90)

    def test_normal_stop_clears_recovery(self):
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.force_stop("end", preserve_resume=True)
        ctl.force_stop("M5")
        self.assertFalse(ctl.restart_required)
        self.assertEqual(ctl.resume_programmed_rpm, 0)

    def test_operator_override_ranges(self):
        # Feed per tooth 20-150% on any tool (23 Dec 2026); RPM override 20-120%.
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.set_overrides(20, 150)
        self.assertEqual(ctl.target_rpm, 2700)
        with self.assertRaises(ValueError):
            ctl.set_overrides(19, 100)
        with self.assertRaises(ValueError):
            ctl.set_overrides(100, 151)
        with self.assertRaises(ValueError):
            ctl.set_overrides(121, 100)

    def test_cut_feed_clamps_at_150(self):
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.set_overrides(120, 150)
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 28800, 14400.0)  # shaft at 120% of programmed
        ctl.last_frame_monotonic = module.time.monotonic()
        self.assertEqual(ctl.status()["cut_feed_percent"], 150.0)

    def test_tool_change_overrides_apply_to_next_tool_only(self):
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.set_overrides(100, 140)
        ctl.force_stop("M5 at tool change")                  # tool change stops the spindle
        self.assertEqual(ctl.previous_chip_load_override_percent, 140)
        self.assertEqual(ctl.continue_overrides(), {"source": "next_start", "spindle_percent": 100.0, "chip_percent": 100.0})
        ctl.set_continue_overrides(100, 125)                 # chosen in the Resume dialog
        self.assertEqual(ctl.status()["continue_overrides"]["chip_percent"], 125)
        ctl.start_rpm(15000)                                 # next stage M3
        self.assertEqual(ctl.chip_load_override_percent, 125)
        ctl.force_stop("M5 at next tool change")
        ctl.start_rpm(15000)                                 # nothing chosen: back to 100%
        self.assertEqual(ctl.chip_load_override_percent, 100)

    def test_cancel_clears_a_pending_next_tool_override(self):
        ctl = self.controller()
        ctl.set_continue_overrides(110, 130)
        ctl.force_stop("cancel")
        ctl.start_rpm(15000)
        self.assertEqual((ctl.spindle_override_percent, ctl.chip_load_override_percent), (100, 100))

    def test_ordinary_pause_change_survives_restore(self):
        # Previously the saved values overwrote a change made during the pause.
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.set_overrides(105, 110)
        ctl.force_stop("pause", preserve_resume=True)
        self.assertEqual(ctl.continue_overrides()["source"], "restore")
        ctl.set_continue_overrides(100, 135)
        ctl.start_rpm(12000)
        self.assertEqual((ctl.spindle_override_percent, ctl.chip_load_override_percent), (100, 135))

    def test_running_pause_change_applies_live(self):
        ctl = self.controller()
        ctl.start_rpm(12000)
        ctl.set_continue_overrides(110, 120)
        self.assertEqual(ctl.continue_overrides()["source"], "running")
        self.assertEqual(ctl.target_rpm, 13200)

    def test_manual_spindle_records_target_without_energizing_pwm(self):
        ctl = self.controller()
        ctl.set_spindle_mode("manual")
        ctl.start_rpm(15000)
        self.assertEqual(ctl.spindle_mode, "manual")
        self.assertEqual(ctl.target_rpm, 15000)
        self.assertEqual(ctl.pwm.pulse_us, 1000)
        self.assertEqual(ctl.status()["state"], "manual")

    def test_wait_status_parent_is_created(self):
        with tempfile.TemporaryDirectory() as root:
            adapter = object.__new__(module.CNCSpindle)
            adapter.controller = self.controller()
            adapter.wait_status_path = Path(root) / "missing" / "status.json"
            adapter._publish_wait_status()
            self.assertTrue(adapter.wait_status_path.is_file())

    def test_wait_status_publishes_programmed_rpm_and_override(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            adapter = object.__new__(module.CNCSpindle)
            adapter.controller = self.controller()
            adapter.controller.programmed_rpm = 15000.0
            adapter.controller.spindle_override_percent = 105.0
            adapter.controller._update_target()
            adapter.wait_status_path = Path(root) / "status.json"
            adapter._publish_wait_status()
            payload = json.loads(adapter.wait_status_path.read_text())
            self.assertEqual(payload["programmed_rpm"], 15000.0)
            self.assertEqual(payload["spindle_override_percent"], 105.0)
            self.assertEqual(payload["target_rpm"], 15750.0)

    def endpoint_adapter(self, job_state="standby"):
        adapter = object.__new__(module.CNCSpindle)
        adapter.controller = self.controller()
        adapter.lock = asyncio.Lock()
        adapter.klippy_context = {"job_state": job_state}
        adapter.telemetry_log_path = Path("telemetry.csv")
        adapter._publish_wait_status = lambda: None

        async def refresh():
            return None

        adapter._refresh_klippy_context = refresh
        return adapter

    def test_stop_endpoint_returns_status_after_stopping(self):
        adapter = self.endpoint_adapter()
        adapter.controller.start_rpm(12000)
        result = asyncio.run(adapter._stop(object()))
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(result["pwm_us"], 1000.0)

    def test_pause_endpoint_returns_status_for_paused_job(self):
        adapter = self.endpoint_adapter("paused")
        adapter.controller.start_rpm(12000)
        result = asyncio.run(adapter._pause_spindle(object()))
        self.assertEqual(result["state"], "stopped")
        self.assertTrue(result["restart_required"])

    def test_force_job_stop_clears_target_and_commands_stop_pulse(self):
        adapter = self.endpoint_adapter("paused")
        adapter.controller.start_rpm(15000)
        asyncio.run(adapter.force_job_stop("resume failed"))
        self.assertEqual(adapter.controller.pwm.pulse_us, 1000)
        self.assertEqual(adapter.controller.target_rpm, 0)
        self.assertFalse(adapter.controller.restart_required)

    def test_cancelled_job_state_forces_stop_even_without_cancel_macro(self):
        adapter = object.__new__(module.CNCSpindle)
        adapter.controller = self.controller()
        adapter.controller.start_rpm(15000)
        adapter.lock = asyncio.Lock()
        adapter._publish_wait_status = lambda: None
        adapter.klippy_apis = types.SimpleNamespace(query_objects=AsyncMock(return_value={
            "print_stats": {"filename": "job.gcode", "state": "cancelled"},
            "virtual_sdcard": {"file_position": 123, "file_size": 456},
            "gcode_move": {"speed_factor": 1.0},
            "save_variables": {"variables": {"cnc_run_speed": 100.0}},
            "gcode_macro CNC_SPINDLE_FEED_MODE": {"cutting": 0},
        }))
        asyncio.run(adapter._refresh_klippy_context())
        self.assertEqual(adapter.controller.pwm.pulse_us, 1000)
        self.assertEqual(adapter.controller.target_rpm, 0)

    def test_blocked_klipper_gcode_never_freezes_control_loop(self):
        # Klipper's G-code queue is busy while CNC_SPINDLE_SET waits for RPM. The
        # control loop must keep ticking PWM and publishing status meanwhile.
        async def scenario():
            adapter = object.__new__(module.CNCSpindle)
            adapter.controller = self.controller(); adapter.controller.start_rpm(16000)
            adapter.settings = types.SimpleNamespace(feed_update_interval_s=0.0, telemetry_log_interval_s=1e9)
            adapter.next_context_at = adapter.next_feed_at = adapter.next_log_at = 0.0
            adapter.last_feed_percent = 100.0
            adapter.klippy_context = {"manual_feed_percent": 100.0, "effective_feed_percent": 100.0, "feed_mode": "cut", "job_state": "printing"}
            adapter._log_telemetry = lambda: None
            published = []
            adapter._publish_wait_status = lambda: published.append(1)
            never = asyncio.Event()
            async def blocked(*_a, **_k): await never.wait()
            adapter.klippy_apis = types.SimpleNamespace(run_gcode=blocked, query_objects=blocked)
            for _ in range(5):
                await asyncio.wait_for(adapter._control_step(), 0.5)
            self.assertEqual(len(published), 5)
            self.assertEqual(len([t for t in adapter._klippy_tasks.values() if not t.done()]), 2, "one pending request per kind, not a pile-up")
            for t in adapter._klippy_tasks.values(): t.cancel()
        asyncio.run(scenario())

    def test_battery_sag_warning_from_rising_unloaded_throttle(self):
        ctl = self.controller()
        ctl.start_rpm(16000)
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 32000, 16000.0)   # locked at target
        ctl.unloaded = True
        original = module.feedback_step
        module.feedback_step = lambda *a: 0.0   # hold PWM fixed for the test
        self.addCleanup(setattr, module, "feedback_step", original)
        t = 1000.0
        def tick(pwm):
            nonlocal t
            t += 1.0; ctl.last_frame_monotonic = t; ctl.pwm.pulse_us = pwm
            ctl.tick(t)
        for _ in range(4): tick(1915)
        self.assertEqual(ctl.sag_baseline_us, 1915)
        for _ in range(3): tick(1950)
        self.assertIsNone(ctl.sag_warning, "needs to persist")
        for _ in range(4): tick(1950)
        self.assertIn("Battery may be getting low", ctl.sag_warning); self.assertIn("Battery", ctl.status()["warning"])
        ctl.unloaded = False
        for _ in range(3): tick(1990)   # cutting load raises throttle too: never a new baseline
        self.assertEqual(ctl.sag_baseline_us, 1915)
        ctl.force_stop("tool change"); ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0)
        ctl.start_rpm(16000)
        self.assertIsNone(ctl.sag_baseline_us); self.assertIsNone(ctl.sag_warning)

    def test_start_without_telemetry_names_the_battery(self):
        ctl = self.controller(); ctl.last_frame_monotonic = None
        with self.assertRaisesRegex(RuntimeError, "battery"):
            ctl.start_rpm(16000)

    def test_raised_throttle_without_rotation_rearms_at_stop_pulse(self):
        # Battery pulled while running left 1915 us; ESC will not arm at high throttle.
        ctl = self.controller(); ctl.start_rpm(16000); ctl.pwm.pulse_us = 1915
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0.0)   # powered again, not turning
        ctl.last_frame_monotonic = module.time.monotonic()
        ctl.target_rpm = 0; ctl.programmed_rpm = 0   # simulate a fresh start request
        ctl.start_rpm(16000)
        self.assertEqual(ctl.pwm.pulse_us, 1000, "stop pulse first so the ESC can arm")
        t = module.time.monotonic()
        ctl.last_frame_monotonic = t + 0.5; ctl.tick(t + 0.5); self.assertEqual(ctl.pwm.pulse_us, 1000)
        ctl.last_frame_monotonic = t + 1.2; ctl.tick(t + 1.2); self.assertGreater(ctl.pwm.pulse_us, 1100, "then spin up from the startup pulse")

    def test_turning_shaft_inherits_throttle(self):
        ctl = self.controller(); ctl.start_rpm(16000); ctl.pwm.pulse_us = 1915
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 32000, 16000.0); ctl.last_frame_monotonic = module.time.monotonic()
        ctl.start_rpm(15000)
        self.assertEqual(ctl.pwm.pulse_us, 1915)

    def test_paused_job_losing_telemetry_stops_spindle_and_keeps_rpm(self):
        async def scenario():
            adapter = object.__new__(module.CNCSpindle)
            adapter.controller = self.controller(); adapter.controller.start_rpm(16000); adapter.controller.pwm.pulse_us = 1915
            adapter.controller.last_frame_monotonic = module.time.monotonic() - 10   # battery removed 10 s ago
            adapter.settings = types.SimpleNamespace(feed_update_interval_s=1e9, telemetry_log_interval_s=1e9)
            adapter.next_context_at = adapter.next_feed_at = adapter.next_log_at = 1e18
            adapter.klippy_context = {"job_state": "paused", "feed_mode": "travel"}
            adapter._publish_wait_status = lambda: None
            await adapter._control_step()
            self.assertEqual(adapter.controller.pwm.pulse_us, 1000)
            self.assertTrue(adapter.controller.restart_required); self.assertEqual(adapter.controller.resume_programmed_rpm, 16000)
        asyncio.run(scenario())

    def test_printing_job_losing_telemetry_keeps_output(self):
        async def scenario():
            adapter = object.__new__(module.CNCSpindle)
            adapter.controller = self.controller(); adapter.controller.start_rpm(16000); adapter.controller.pwm.pulse_us = 1915
            adapter.controller.arm_until = None   # spin-up long finished
            adapter.controller.last_frame_monotonic = module.time.monotonic() - 10
            adapter.settings = types.SimpleNamespace(feed_update_interval_s=1e9, telemetry_log_interval_s=1e9)
            adapter.next_context_at = adapter.next_feed_at = adapter.next_log_at = 1e18
            adapter.klippy_context = {"job_state": "printing", "feed_mode": "cut"}
            adapter._publish_wait_status = lambda: None
            adapter.klippy_apis = types.SimpleNamespace(run_gcode=AsyncMock())
            await adapter._control_step()
            self.assertEqual(adapter.controller.pwm.pulse_us, 1915, "never cut output while cutting")
        asyncio.run(scenario())

    def test_stall_after_reaching_speed_requests_pause(self):
        ctl = self.controller(); ctl.start_rpm(16000)
        original = module.feedback_step; module.feedback_step = lambda *a: 0.0
        self.addCleanup(setattr, module, "feedback_step", original)
        t = 5000.0
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 32000, 16000.0); ctl.last_frame_monotonic = t; ctl.tick(t)
        self.assertTrue(ctl.reached_target)
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0.0)
        for dt in (1.0, 2.0, 3.0):
            ctl.last_frame_monotonic = t + dt; reason = ctl.tick(t + dt)
        self.assertIn("stalled", reason or ""); self.assertIn("stalled", ctl.warning)

    def test_spin_up_from_rest_is_not_a_stall(self):
        ctl = self.controller(); ctl.start_rpm(16000)
        t = 7000.0
        for dt in range(5):
            ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0.0); ctl.last_frame_monotonic = t + dt
            self.assertIsNone(ctl.tick(t + dt))


if __name__ == "__main__":
    unittest.main()
