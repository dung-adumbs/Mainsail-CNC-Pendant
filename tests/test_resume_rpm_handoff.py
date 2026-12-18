"""Rendered Klipper macro behaviour for pause, tool change and ordered resume."""
import configparser
import unittest
from pathlib import Path
import jinja2

ROOT = Path(__file__).resolve().parents[1]
cfg = configparser.RawConfigParser(); cfg.read(ROOT / 'examples' / 'lowrider-v4' / 'cnc_macros.cfg')
guard = configparser.RawConfigParser(); guard.read(ROOT / 'examples' / 'lowrider-v4' / 'cnc_preflight_guard.cfg')
env = jinja2.Environment(block_start_string='{%', block_end_string='%}', variable_start_string='{', variable_end_string='}')
def fail(message): raise ValueError(message)
def render(section, printer, **params):
    return env.from_string(cfg.get(section, 'gcode')).render(printer=printer, params=params, action_raise_error=fail)
def printer(tool_change=0, last_rpm=12000.0, z=5.0):
    return {'gcode_macro PAUSE_BASE': {'valid': True, 'machine_x': 10, 'machine_y': 20, 'work_z': 5.0, 'factor': 1.0, 'feed': 300, 'absolute': True, 'tool_change': tool_change},
            'gcode_macro M3': {'last_rpm': last_rpm}, 'pause_resume': {'is_paused': True},
            'toolhead': {'homed_axes': 'xyz', 'axis_maximum': {'z': 109}, 'axis_minimum': {'z': 0}},
            'gcode_move': {'position': {'x': 10, 'y': 20, 'z': 30}, 'gcode_position': {'x': 10, 'y': 20, 'z': z}, 'speed': 300, 'speed_factor': 1, 'absolute_coordinates': True},
            'virtual_sdcard': {'file_position': 100, 'file_size': 1000}}

class ResumeTests(unittest.TestCase):
    def test_cancel_always_calls_spindle_stop_macro(self):
        self.assertEqual(cfg.get('gcode_macro _CLIENT_VARIABLE', 'variable_user_cancel_macro').strip('"'), 'M5')
    def test_ordinary_pause_restarts_saved_rpm_before_any_motion(self):
        out = render('gcode_macro CNC_RESUME_ORDERED', printer())
        self.assertIn('CNC_SPINDLE_SET TARGET=12000.0', out)
        self.assertLess(out.index('CNC_SPINDLE_SET'), out.index('G1 Z'))
    def test_ordinary_pause_without_rpm_is_blocked(self):
        with self.assertRaisesRegex(ValueError, 'no saved spindle RPM'):
            render('gcode_macro CNC_RESUME_ORDERED', printer(last_rpm=0.0))
    def test_tool_change_returns_spindle_off_and_clears_flag(self):
        out = render('gcode_macro CNC_RESUME_ORDERED', printer(tool_change=1, last_rpm=0.0))
        self.assertNotIn('CNC_SPINDLE_SET', out)
        self.assertIn('G1 Z5.0 F120', out)
        self.assertIn('VARIABLE=tool_change VALUE=0', out)
    def test_pause_base_records_flag_only_for_tool_change(self):
        p = printer(); p['pause_resume']['is_paused'] = False
        self.assertIn('VARIABLE=tool_change VALUE=1', render('gcode_macro PAUSE_BASE', p, TOOL_CHANGE='1'))
        self.assertIn('VARIABLE=tool_change VALUE=0', render('gcode_macro PAUSE_BASE', p))
    def test_tool_change_stops_spindle_then_pauses_at_clearance(self):
        out = render('gcode_macro CNC_TOOL_CHANGE', printer(z=5.0), CLEARANCE='5.000')
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        self.assertEqual(lines, ['M400', 'M5', 'PAUSE_BASE TOOL_CHANGE=1'])
        with self.assertRaisesRegex(ValueError, 'below the travel plane'):
            render('gcode_macro CNC_TOOL_CHANGE', printer(z=1.0), CLEARANCE='5.000')
    def test_no_timer_or_rpm_handoff_variables_remain(self):
        state = dict(guard.items('gcode_macro _CNC_PREFLIGHT_STATE'))
        self.assertNotIn('variable_expires', state); self.assertNotIn('variable_resume_rpm', state)

if __name__ == '__main__':
    unittest.main()
