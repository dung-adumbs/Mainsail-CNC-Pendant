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


if __name__ == "__main__":
    unittest.main()
