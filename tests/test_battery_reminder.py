"""Spindle battery reminder: Klipper module timing/LED/signal, and Pi signal off/on."""
import importlib.util, sys, types, unittest, tempfile, json, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cnc_battery_reminder", ROOT / "klipper" / "cnc_battery_reminder.py")
br = importlib.util.module_from_spec(spec); spec.loader.exec_module(br)


class Reactor:
    NOW, NEVER = 0.0, 9e9
    def __init__(self): self.t = 1000.0; self.timers = []
    def monotonic(self): return self.t
    def register_timer(self, cb): self.timers.append(cb); return cb
    def update_timer(self, timer, when): pass


class Gcode:
    def __init__(self): self.scripts, self.raw, self.cmds = [], [], {}
    def register_command(self, name, fn, desc=None): self.cmds[name] = fn
    def run_script(self, s): self.scripts.append(s)
    def respond_raw(self, s): self.raw.append(s)


class Led:
    def __init__(self): self.white = 0.7
    def get_status(self, t): return {"color_data": [[0, 0, 0, self.white]]}


class Webhooks:
    def __init__(self): self.calls = []
    def call_remote_method(self, name, **kw): self.calls.append((name, kw))


class Printer:
    def __init__(self, objs): self.objs = objs; self.reactor = Reactor()
    def get_reactor(self): return self.reactor
    def lookup_object(self, name, default=KeyError):
        if name in self.objs: return self.objs[name]
        if default is KeyError: raise KeyError(name)
        return default
    def register_event_handler(self, *a): pass


class Config:
    def __init__(self, printer, values): self.p, self.v = printer, values
    def get_printer(self): return self.p
    def get(self, k, d=None): return self.v.get(k, d)
    def getfloat(self, k, d=None, **kw): return float(self.v.get(k, d))
    def getboolean(self, k, d=None): return self.v.get(k, d)


class Gcmd:
    def __init__(self): self.info = []
    def get_float(self, k, d, **kw): return d
    def respond_info(self, s): self.info.append(s)


class ReminderTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.path = self.dir / "s.json"
        self.gcode, self.led, self.hooks = Gcode(), Led(), Webhooks()
        self.printer = Printer({"gcode": self.gcode, "led work_lights": self.led, "webhooks": self.hooks})
        self.r = br.CNCBatteryReminder(Config(self.printer, {"status_path": str(self.path)}))
        self.r.led = self.led

    def write(self, **kw):
        base = {"updated": time.time(), "state": "stopped", "target_rpm": 0, "actual_rpm": 0, "stale": False, "signal_off": False}
        base.update(kw); self.path.write_text(json.dumps(base))

    def tick(self, seconds):
        self.printer.reactor.t += seconds
        self.r._check(self.printer.reactor.t)

    def test_fires_after_15_minutes_idle_with_battery(self):
        self.write(); self.tick(1)
        self.tick(14 * 60); self.assertFalse(self.r.active)
        self.tick(61); self.assertTrue(self.r.active)
        self.assertTrue(any("battery still connected" in m for m in self.gcode.raw))
        self.assertIn(("cnc_spindle_signal", {"on": False}), self.hooks.calls)

    def test_spindle_running_or_unplugged_resets(self):
        self.write(); self.tick(1); self.tick(10 * 60)
        self.write(target_rpm=12000, actual_rpm=12000, state="running"); self.tick(1)
        self.assertIsNone(self.r.idle_since)
        self.write(); self.tick(1); self.tick(10 * 60); self.assertFalse(self.r.active)
        self.write(stale=True); self.tick(1); self.assertIsNone(self.r.idle_since)

    def test_snooze_gives_15_more_minutes_and_restores_signal(self):
        self.write(); self.tick(1); self.tick(16 * 60); self.assertTrue(self.r.active)
        self.write(signal_off=True)
        self.r.cmd_snooze(Gcmd())
        self.assertFalse(self.r.active)
        self.assertEqual(self.hooks.calls[-1], ("cnc_spindle_signal", {"on": True}))
        self.write(); self.tick(14 * 60); self.assertFalse(self.r.active)
        self.tick(61); self.assertTrue(self.r.active)

    def test_unplug_while_signal_off_probes_then_clears(self):
        self.write(); self.tick(1); self.tick(16 * 60); self.assertTrue(self.r.active)
        self.write(stale=True, signal_off=True); self.tick(1)          # telemetry stopped
        self.assertEqual(self.hooks.calls[-1], ("cnc_spindle_signal", {"on": True}))
        self.assertTrue(self.r.active)                                  # still probing
        self.write(stale=True); self.tick(7)                             # nothing came back: unplugged
        self.assertFalse(self.r.active)

    def test_probe_finds_battery_still_connected(self):
        self.write(); self.tick(1); self.tick(16 * 60)
        self.write(stale=True, signal_off=True); self.tick(1)
        self.write(); self.tick(7)                                       # telemetry back with signal on
        self.assertTrue(self.r.active)
        self.assertEqual(self.hooks.calls[-1], ("cnc_spindle_signal", {"on": False}))

    def test_flash_pattern_restores_brightness(self):
        self.write(); self.tick(1); self.tick(16 * 60)
        t = self.printer.reactor.t
        for _ in range(7): t = self.r._flash(t)
        whites = [s.split("WHITE=")[1].split()[0] for s in self.gcode.scripts]
        self.assertEqual(whites[:7], ["0.000", "0.700", "0.000", "0.700", "0.000", "0.700", "0.700"])
        self.write(target_rpm=10000, state="acquiring"); self.tick(1)
        self.assertEqual(self.gcode.scripts[-1], "SET_LED LED=work_lights WHITE=0.700 SYNC=0")


sys.modules.setdefault("termios", types.SimpleNamespace())
package = types.ModuleType("moonraker.components"); package.__path__ = []
sys.modules.setdefault("moonraker", types.ModuleType("moonraker")); sys.modules.setdefault("moonraker.components", package)
common = types.ModuleType("moonraker.common"); common.RequestType = types.SimpleNamespace(GET="GET", POST="POST")
sys.modules.setdefault("moonraker.common", common)
spec2 = importlib.util.spec_from_file_location("moonraker.components.cnc_spindle_sig", ROOT / "moonraker" / "cnc_spindle.py")
cs = importlib.util.module_from_spec(spec2); sys.modules[spec2.name] = cs; spec2.loader.exec_module(cs)


class Cfg:
    def __init__(self, v): self.v = v
    def get(self, k, d=None): return self.v.get(k, d)


class SignalTest(unittest.TestCase):
    def setUp(self):
        self.settings = cs.Settings.from_config(Cfg({"stop_us": "1500", "minimum_run_us": "1514", "startup_us": "1633",
            "maximum_run_us": "2186", "bidirectional": "true", "pulse_scale": "1.0027", "reverse_min_us": "826", "reverse_near_us": "1486"}))
        d = Path(tempfile.mkdtemp())
        for n in ("enable", "period", "duty_cycle"): (d / n).write_text("0")
        self.pwm = cs.HardwarePwm(self.settings); self.pwm.path = d; self.pwm.open_at_stop(); self.dir = d
        self.ctl = cs.SpindleController(self.settings, self.pwm, types.SimpleNamespace(read_available=lambda: []))
        self.ctl.ready = True; self.ctl.latest = cs.TelemetryFrame(35, 24, 0, 0, 0, 0); self.ctl.last_frame_monotonic = cs.time.monotonic()

    def test_off_only_when_idle_and_on_at_neutral(self):
        self.assertTrue(self.ctl.set_signal(False))
        self.assertEqual((self.dir / "enable").read_text(), "0")
        self.assertTrue(self.ctl.status()["signal_off"])
        self.assertTrue(self.ctl.set_signal(True))
        self.assertEqual((self.dir / "enable").read_text(), "1")
        self.assertEqual(int((self.dir / "duty_cycle").read_text()), self.pwm._duty_ns(1500))
        self.ctl.start_rpm(10000)
        self.assertFalse(self.ctl.set_signal(False))      # never while running
        self.assertEqual((self.dir / "enable").read_text(), "1")

    def test_start_restores_signal_and_rearms_first(self):
        self.ctl.set_signal(False)
        self.ctl.start_rpm(15000)
        self.assertEqual((self.dir / "enable").read_text(), "1")
        self.assertEqual(self.pwm.pulse_us, 1500)
        self.assertIsNotNone(self.ctl.arm_until)
        t = cs.time.monotonic()
        self.ctl.last_frame_monotonic = t + 2.1
        self.ctl.tick(t + 2.1)
        self.assertTrue(1633 <= self.pwm.pulse_us < 1650)   # spin-up begins only after the re-arm hold


if __name__ == "__main__":
    unittest.main()
