"""AM32 3D (bidirectional) mode: neutral 1500 us, forward 1500-2260 us, never reverse."""
import sys, types, unittest, importlib.util, tempfile
from pathlib import Path

sys.modules.setdefault("termios", types.SimpleNamespace())
package = types.ModuleType("moonraker.components"); package.__path__ = []
sys.modules.setdefault("moonraker", types.ModuleType("moonraker"))
sys.modules.setdefault("moonraker.components", package)
common = types.ModuleType("moonraker.common")
common.RequestType = types.SimpleNamespace(GET="GET", POST="POST")
sys.modules.setdefault("moonraker.common", common)
path = Path(__file__).resolve().parents[1] / "moonraker" / "cnc_spindle.py"
spec = importlib.util.spec_from_file_location("moonraker.components.cnc_spindle_3d", path)
module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module
spec.loader.exec_module(module)

THREE_D = {"stop_us": "1500", "minimum_run_us": "1512", "startup_us": "1633",
           "maximum_run_us": "2190", "bidirectional": "true", "pulse_scale": "1.0",
           "reverse_min_us": "830", "reverse_near_us": "1488", "reverse_max_s": "10"}


class Config:
    def __init__(self, values): self.values = values
    def get(self, key, default=None): return self.values.get(key, default)


class Telemetry:
    def read_available(self): return []


def pwm_for(settings):
    tmp = Path(tempfile.mkdtemp())
    for name in ("enable", "period", "duty_cycle"): (tmp / name).write_text("0")
    pwm = module.HardwarePwm(settings); pwm.path = tmp
    pwm.open_at_stop()
    return pwm, tmp


class Esc3dTest(unittest.TestCase):
    def setUp(self):
        self.settings = module.Settings.from_config(Config(THREE_D))
        self.pwm, self.dir = pwm_for(self.settings)

    def controller(self):
        ctl = module.SpindleController(self.settings, self.pwm, Telemetry())
        ctl.ready = True
        ctl.latest = module.TelemetryFrame(35, 24, 0, 0, 0, 0)
        ctl.last_frame_monotonic = module.time.monotonic()
        return ctl

    def test_boots_at_neutral(self):
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertEqual(int((self.dir / "duty_cycle").read_text()), self.pwm._duty_ns(1500))

    def test_never_commands_reverse(self):
        for request in (0, 750, 1000, 1200, 1499):
            self.pwm.set_pulse(request)
            self.assertEqual(self.pwm.pulse_us, 1500, request)
        self.pwm.set_pulse(3000)
        self.assertEqual(self.pwm.pulse_us, 2190)

    def test_start_and_stop(self):
        ctl = self.controller()
        ctl.start_rpm(15000)
        self.assertEqual(self.pwm.pulse_us, 1633)
        ctl.force_stop("M5")
        self.assertEqual(self.pwm.pulse_us, 1500)
        ctl.start_rpm(10000); ctl.force_stop("pause", preserve_resume=True)
        self.assertEqual(self.pwm.pulse_us, 1500)

    def test_direct_pwm_bounds(self):
        ctl = self.controller()
        with self.assertRaises(ValueError): ctl.hold_direct_pwm(1200)
        with self.assertRaises(ValueError): ctl.hold_direct_pwm(1510)
        ctl.hold_direct_pwm(1512)
        ctl.force_stop("x")
        with self.assertRaises(ValueError): ctl.hold_direct_pwm(2195)
        ctl.hold_direct_pwm(1700)
        self.assertEqual(self.pwm.pulse_us, 1700)

    def test_status_reports_neutral(self):
        status = self.controller().status()
        self.assertEqual(status["stop_pulse_us"], 1500)
        self.assertEqual(status["maximum_pulse_us"], 2190)
        self.assertTrue(status["reverse_enabled"])
        self.assertEqual(status["reverse_min_pulse_us"], 830)
        self.assertTrue(status["esc_bidirectional"])

    def test_validation(self):
        bad = dict(THREE_D, bidirectional="false")
        with self.assertRaises(ValueError): module.Settings.from_config(Config(bad))
        bad = dict(THREE_D, minimum_run_us="1505")
        with self.assertRaises(ValueError): module.Settings.from_config(Config(bad))
        bad = dict(THREE_D, stop_us="1000")
        with self.assertRaises(ValueError): module.Settings.from_config(Config(bad))
        normal = module.Settings.from_config(Config({}))
        self.assertEqual((normal.stop_us, normal.bidirectional), (1000, False))


class ReverseTest(Esc3dTest):
    def frame(self, ctl, rpm, t):
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, rpm * 2, rpm), t)

    def test_reverse_only_through_its_own_call(self):
        ctl = self.controller()
        ctl.start_rpm(10000)
        ctl.pwm.set_pulse(900)              # the normal path can never go below neutral
        self.assertEqual(self.pwm.pulse_us, 1500)
        ctl.force_stop("M5")

    def test_reverse_from_rest_times_out_to_neutral_then_coasts(self):
        ctl = self.controller(); t = module.time.monotonic()
        ctl.request_reverse(1200, 2.0)
        self.assertEqual((ctl.state, self.pwm.pulse_us), ("reverse", 1200))
        self.frame(ctl, 3000, t + 1); ctl.last_frame_monotonic = t + 1
        ctl.tick(t + 1.0)
        self.assertEqual(self.pwm.pulse_us, 1200)
        ctl.tick(t + 2.1)
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertEqual(ctl.coasting_from, "reverse")
        with self.assertRaises(RuntimeError): ctl.start_rpm(10000)   # no forward while coasting back
        for k, rpm in enumerate((2000, 900, 0)):
            self.frame(ctl, rpm, t + 2.2 + k * 0.1)
        ctl.tick(t + 2.6)
        self.assertIsNone(ctl.coasting_from)
        ctl.start_rpm(10000)
        self.assertEqual(self.pwm.pulse_us, 1633)

    def test_reverse_while_running_forward_waits_for_coast(self):
        ctl = self.controller(); t = module.time.monotonic()
        ctl.start_rpm(15000)
        for k, rpm in enumerate((3000, 6000, 9000)): self.frame(ctl, rpm, t + 0.1 * (k + 1))
        ctl.request_reverse(1000, 3.0)
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertEqual(ctl.state, "coasting")
        ctl.tick(t + 0.4)
        self.assertEqual(self.pwm.pulse_us, 1500)      # still turning: no reverse yet
        r = 9000
        for k in range(1, 40):
            r = max(0, r - 1200); self.frame(ctl, r, t + 0.3 + 0.1 * k)
        ctl.tick(t + 0.3 + 0.1 * 39)
        self.assertEqual(self.pwm.pulse_us, 1000)
        self.assertEqual(ctl.state, "reverse")

    def test_stop_during_reverse(self):
        ctl = self.controller()
        ctl.request_reverse(1100, 5)
        ctl.force_stop("operator")
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertEqual(ctl.coasting_from, "reverse")

    def test_reverse_limits(self):
        ctl = self.controller()
        with self.assertRaises(ValueError): ctl.request_reverse(820, 2)
        with self.assertRaises(ValueError): ctl.request_reverse(1490, 2)
        with self.assertRaises(ValueError): ctl.request_reverse(1100, 11)
        self.pwm.set_reverse_pulse(100)
        self.assertEqual(self.pwm.pulse_us, 830)
        self.pwm.set_reverse_pulse(1499)
        self.assertEqual(self.pwm.pulse_us, 1488)
        self.pwm.stop()
        ctl.request_reverse(1488, 1)
        self.assertEqual(self.pwm.pulse_us, 1488)

    def test_reverse_disabled_without_setting(self):
        settings = module.Settings.from_config(Config(dict(THREE_D, reverse_min_us="0")))
        pwm, _ = pwm_for(settings)
        with self.assertRaises(RuntimeError): pwm.set_reverse_pulse(1000)


class SpikeFilterTest(Esc3dTest):
    def test_rejects_startup_junk(self):
        ctl = self.controller(); t = module.time.monotonic()
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 2000), t)
        for k, junk in enumerate((22300, 68600, 65350, 144900)):
            ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, junk), t + 0.03 * (k + 1))
            self.assertEqual(ctl.latest.shaft_rpm, 2000)
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 2600), t + 0.2)
        self.assertEqual(ctl.latest.shaft_rpm, 2600)
        self.assertEqual(ctl.rejected_frames, 4)

    def test_accepts_real_change_once_repeated(self):
        ctl = self.controller(); t = module.time.monotonic()
        self.pwm.set_pulse(2000)
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 15000), t)
        for k in range(3):   # battery pulled under load: real drop to 4000 repeats
            ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 4000), t + 0.01 * (k + 1))
        self.assertEqual(ctl.latest.shaft_rpm, 4000)


    def test_repeated_junk_above_throttle_is_rejected(self):
        ctl = self.controller(); t = module.time.monotonic()
        self.pwm.set_pulse(1600)
        t += 1.0
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 3800), t)
        for k, junk in enumerate((20600, 24800, 24850, 24800)):
            ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, junk), t + 0.03 * (k + 1))
        self.assertEqual(ctl.latest.shaft_rpm, 3800)

    def test_coast_down_after_stop_is_accepted(self):
        ctl = self.controller(); t = module.time.monotonic()
        self.pwm.set_pulse(2190)
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 23500), t)
        self.pwm.stop()
        rpm = 23500
        for k in range(1, 60):
            rpm = max(0, rpm - 300)
            ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, rpm), t + 0.05 * k)
        self.assertEqual(ctl.latest.shaft_rpm, 5800)


class StartWatchdogTest(Esc3dTest):
    def test_retries_then_faults_without_climbing(self):
        ctl = self.controller(); t = module.time.monotonic()
        ctl.start_rpm(10000)
        ctl.spinup_since = t
        highest = 0
        moment = t
        for _ in range(300):                     # 15 s of a motor that never turns
            moment += 0.05
            ctl.last_frame_monotonic = moment
            reason = ctl.tick(moment)
            highest = max(highest, self.pwm.pulse_us)
            if ctl.fault: break
        self.assertEqual(ctl.fault, "start_failed")
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertEqual(reason, "Spindle did not start")
        self.assertLess(highest, 1633 + 200)     # never ran away towards full throttle

    def test_turning_clears_watchdog(self):
        ctl = self.controller(); t = module.time.monotonic()
        ctl.start_rpm(10000); ctl.spinup_since = t
        ctl.accept_frame(module.TelemetryFrame(35, 24, 0, 0, 0, 2000), t + 0.5)
        ctl.tick(t + 0.5)
        self.assertIsNone(ctl.spinup_since)
        ctl.last_frame_monotonic = t + 3.0
        ctl.tick(t + 3.0)
        self.assertIsNone(ctl.fault)


if __name__ == "__main__":
    unittest.main()
