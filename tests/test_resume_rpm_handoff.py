import configparser
import hashlib
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class ResumeRpmHandoffTests(unittest.TestCase):
 def test_cancel_always_calls_spindle_stop_macro(self):
  cfg=configparser.RawConfigParser();cfg.read(ROOT/'examples'/'lowrider-v4'/'cnc_macros.cfg')
  self.assertEqual(cfg.get('gcode_macro _CLIENT_VARIABLE','variable_user_cancel_macro').strip('"'), 'M5')
 def test_ordered_resume_prefers_saved_rpm_then_verified_gate_rpm(self):
  cfg=configparser.RawConfigParser();cfg.read(ROOT/'examples'/'lowrider-v4'/'cnc_macros.cfg')
  body=cfg.get('gcode_macro CNC_RESUME_ORDERED','gcode')
  self.assertIn("saved_rpm = printer['gcode_macro M3'].last_rpm|float",body)
  self.assertIn('saved_rpm if saved_rpm >= 3000 else gate.resume_rpm|float',body)
  self.assertLess(body.index('CNC_SPINDLE_SET TARGET={spindle_rpm}'),body.index('G1 Z{safe_z}'))
  self.assertIn('VARIABLE=resume_rpm VALUE=0.0',body)
 def test_preflight_state_declares_verified_resume_rpm(self):
  cfg=configparser.RawConfigParser();cfg.read(ROOT/'examples'/'lowrider-v4'/'cnc_preflight_guard.cfg')
  self.assertEqual(cfg.getfloat('gcode_macro _CNC_PREFLIGHT_STATE','variable_resume_rpm'),0.0)
 def test_review_profile_matches_changed_loaded_macro_body(self):
  text=(ROOT/'examples'/'lowrider-v4'/'cnc_macros.cfg').read_text()
  section=text.split('[gcode_macro CNC_RESUME_ORDERED]',1)[1].split('\n[',1)[0]
  lines=section.splitlines();start=next(i for i,line in enumerate(lines) if line.strip()=='gcode:')
  # Klipper preserves a blank line for comments while trimming indentation.
  loaded='\n'.join(['']+[('' if line.lstrip().startswith('#') else line.strip()) for line in lines[start+1:]]).rstrip()
  profile=json.loads((ROOT/'examples'/'lowrider-v4'/'cnc_preflight_profile.json').read_text())
  self.assertEqual(hashlib.sha256(loaded.encode()).hexdigest(),profile['macro_sha256']['gcode_macro CNC_RESUME_ORDERED'])

if __name__=='__main__':unittest.main()
