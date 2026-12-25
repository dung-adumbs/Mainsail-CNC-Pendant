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

THREE_D = {"stop_us": "1500", "minimum_run_us": "1520", "startup_us": "1633",
           "maximum_run_us": "2260", "bidirectional": "true"}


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
        self.assertEqual(self.pwm.pulse_us, 2260)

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
        with self.assertRaises(ValueError): ctl.hold_direct_pwm(2300)
        ctl.hold_direct_pwm(1700)
        self.assertEqual(self.pwm.pulse_us, 1700)

    def test_status_reports_neutral(self):
        status = self.controller().status()
        self.assertEqual(status["stop_pulse_us"], 1500)
        self.assertEqual(status["maximum_pulse_us"], 2260)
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


if __name__ == "__main__":
    unittest.main()
