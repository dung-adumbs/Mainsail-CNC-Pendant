import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "cnc_spindle_wait_test", ROOT / "klipper" / "cnc_spindle_wait.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FakeGCode:
    def register_command(self, *_args, **_kwargs):
        return None


class FakePrinter:
    def __init__(self):
        self.gcode = FakeGCode()

    def get_reactor(self):
        return object()

    def lookup_object(self, name):
        if name == "gcode":
            return self.gcode
        raise KeyError(name)


class FakeConfig:
    def __init__(self, status_path=None):
        self.printer = FakePrinter()
        self.status_path = status_path

    def get_printer(self):
        return self.printer

    def get(self, _name, default):
        return default if self.status_path is None else self.status_path

    def getfloat(self, _name, default, **_kwargs):
        return default


class SpindleWaitPathTest(unittest.TestCase):
    def test_default_uses_boot_safe_printer_comms_directory(self):
        bridge = MODULE.CNCSpindleWait(FakeConfig())
        normalized = bridge.status_path.replace("\\", "/")
        self.assertTrue(normalized.endswith("/printer_data/comms/cnc-spindle-status.json"))
        self.assertNotIn("/run/user/", normalized)

    def test_explicit_status_path_is_preserved(self):
        bridge = MODULE.CNCSpindleWait(FakeConfig("/custom/status.json"))
        self.assertEqual(bridge.status_path, "/custom/status.json")


class SpindleWaitTimeoutTest(unittest.TestCase):
    def run_timeout(self, paused, status=None):
        import types
        scripts = []
        class Err(Exception): pass
        class Reactor:
            t = 0.0
            def monotonic(self): return self.t
            def pause(self, until): self.t = until + 1.0
        reactor = Reactor()
        printer = FakePrinter()
        printer.get_reactor = lambda: reactor
        objects = {"gcode": types.SimpleNamespace(register_command=lambda *a, **k: None, run_script_from_command=scripts.append),
                   "toolhead": types.SimpleNamespace(wait_moves=lambda: None),
                   "webhooks": types.SimpleNamespace(call_remote_method=lambda *a, **k: None),
                   "pause_resume": types.SimpleNamespace(is_paused=paused)}
        printer.lookup_object = objects.__getitem__
        path = "/nonexistent/status.json"
        if status is not None:
            import json, tempfile, time as _t
            handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
            json.dump({"updated": _t.time() + 60, **status}, handle); handle.close(); path = handle.name
        config = FakeConfig(path); config.printer = printer
        bridge = MODULE.CNCSpindleWait(config)
        gcmd = types.SimpleNamespace(get_float=lambda *a, **k: 16000.0, respond_info=lambda m: None, respond_raw=lambda m: None, error=Err)
        return bridge, gcmd, scripts, Err

    def test_timeout_while_printing_pauses(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False)
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, ["PAUSE_BASE"])

    def test_rejected_start_fails_fast_with_reason(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False, {"state": "stopped", "target_rpm": 0, "stale": True, "start_rejected": "No fresh spindle telemetry: check that the spindle battery is connected"})
        messages = []; gcmd.respond_raw = messages.append
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, ["PAUSE_BASE"]); self.assertIn("battery", messages[0])
        self.assertLess(bridge.reactor.t, 3.0, "fails at once, not after 30 s")

    def test_no_telemetry_fails_after_three_seconds(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False, {"state": "warning", "target_rpm": 16000, "stale": True})
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, ["PAUSE_BASE"]); self.assertLess(bridge.reactor.t, 6.0)

    def test_manual_mode_pauses_while_running_and_passes_at_resume(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False, {"state": "manual", "target_rpm": 16000, "stale": True})
        bridge.cmd_set(gcmd); self.assertEqual(scripts, ["PAUSE_BASE"])
        bridge, gcmd, scripts, _ = self.run_timeout(True, {"state": "manual", "target_rpm": 16000, "stale": True})
        bridge.cmd_set(gcmd); self.assertEqual(scripts, [])

    def test_full_throttle_with_stalled_shaft_is_not_accepted(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False, {"state": "adjusting", "target_rpm": 16000, "stale": False, "actual_rpm": 0, "pwm_us": 2000, "maximum_pulse_us": 2000})
        raw = []; gcmd.respond_raw = raw.append
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, ["PAUSE_BASE"]); self.assertFalse(any("Maximum spindle PWM" in m for m in raw))

    def test_weak_battery_saturation_still_accepted(self):
        bridge, gcmd, scripts, _ = self.run_timeout(False, {"state": "adjusting", "target_rpm": 16000, "stale": False, "actual_rpm": 13000, "pwm_us": 2000, "maximum_pulse_us": 2000})
        raw = []; gcmd.respond_raw = raw.append
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, []); self.assertTrue(any("Maximum spindle PWM" in m for m in raw))

    def test_timeout_during_resume_refuses(self):
        bridge, gcmd, scripts, Err = self.run_timeout(True)
        with self.assertRaises(Err):
            bridge.cmd_set(gcmd)
        self.assertEqual(scripts, [])

    # Field report 2026-12-19: with a 105% spindle override the controller held
    # 15,750 RPM, but the barrier waited for exactly 15,000 and timed out on Resume.
    def test_lock_at_override_adjusted_speed_is_accepted(self):
        bridge, gcmd, scripts, _ = self.run_timeout(True, {"state": "running", "programmed_rpm": 16000, "target_rpm": 16800, "spindle_override_percent": 105, "stale": False, "actual_rpm": 16790, "pwm_us": 1900, "maximum_pulse_us": 2000})
        info = []; gcmd.respond_info = info.append
        bridge.cmd_set(gcmd)
        self.assertEqual(scripts, [])
        self.assertTrue(info and "16790" in info[0] and "16800" in info[0] and "105%" in info[0])
        self.assertLess(bridge.reactor.t, 5.0, "locks promptly, no 30 s timeout")

    def test_programmed_speed_is_not_accepted_while_override_holds_higher(self):
        # Shaft at the bare G-code RPM but the controller is commanding 16,800: not locked.
        bridge, gcmd, scripts, Err = self.run_timeout(True, {"state": "running", "programmed_rpm": 16000, "target_rpm": 16800, "stale": False, "actual_rpm": 16000, "pwm_us": 1900, "maximum_pulse_us": 2000})
        with self.assertRaises(Err) as caught:
            bridge.cmd_set(gcmd)
        self.assertIn("16800", str(caught.exception)); self.assertIn("override", str(caught.exception))

    def test_status_from_a_different_request_is_not_accepted(self):
        bridge, gcmd, scripts, Err = self.run_timeout(True, {"state": "running", "programmed_rpm": 12000, "target_rpm": 16000, "stale": False, "actual_rpm": 16000, "pwm_us": 1900, "maximum_pulse_us": 2000})
        with self.assertRaises(Err):
            bridge.cmd_set(gcmd)

    def test_old_status_without_programmed_rpm_still_needs_exact_target(self):
        bridge, gcmd, scripts, _ = self.run_timeout(True, {"state": "running", "target_rpm": 16000, "stale": False, "actual_rpm": 16050, "pwm_us": 1900, "maximum_pulse_us": 2000})
        bridge.cmd_set(gcmd); self.assertEqual(scripts, [])
        bridge, gcmd, scripts, Err = self.run_timeout(True, {"state": "running", "target_rpm": 16800, "stale": False, "actual_rpm": 16800, "pwm_us": 1900, "maximum_pulse_us": 2000})
        with self.assertRaises(Err):
            bridge.cmd_set(gcmd)

    def test_saturation_uses_override_adjusted_target(self):
        # 16,800 commanded at full throttle: 8,000 RPM is under half and must fail.
        bridge, gcmd, scripts, Err = self.run_timeout(True, {"state": "adjusting", "programmed_rpm": 16000, "target_rpm": 16800, "stale": False, "actual_rpm": 8300, "pwm_us": 2000, "maximum_pulse_us": 2000})
        with self.assertRaises(Err):
            bridge.cmd_set(gcmd)


if __name__ == "__main__":
    unittest.main()
