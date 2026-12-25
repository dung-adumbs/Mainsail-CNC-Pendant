"""Joined-job rules for the Fusion add-in, using real 0.16 post output."""
import importlib, os, pathlib, subprocess, sys, tempfile, types, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
package = types.ModuleType('combine_fixture'); package.__path__ = [str(ROOT / 'fusion-addin/CncOutbox')]; sys.modules['combine_fixture'] = package
combine = importlib.import_module('combine_fixture.combine')

def real_stage():
    with tempfile.TemporaryDirectory() as folder:
        out = pathlib.Path(folder) / 'stage.gcode'
        subprocess.run(['node', 'tests/test-fusion-post.cjs'], cwd=ROOT, check=True, capture_output=True, env={**os.environ, 'CNC_FIXTURE_OUTPUT': str(out)})
        return out.read_bytes()

class CombineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = real_stage()
    def stages(self, n=3):
        return [{'data': self.stage, 'tool': {'number': i + 1, 'description': f'Tool "{i}";x'}, 'setup': 'S'} for i in range(n)]
    def test_real_post_output_joins(self):
        text = combine.combine(self.stages(), {'document': 'Doc', 'setup': 'S', 'memo': 'm', 'id': 'b'}).decode()
        self.assertEqual(text.count('CNC_TOOL_CHANGE STAGE='), 2)
        self.assertNotIn('"0"', text.split('CNC_TOOL_CHANGE')[0].split('RESPOND MSG=')[-1][:-2], 'quotes are stripped from messages')
        tc = [l for l in text.splitlines() if l.startswith('CNC_TOOL_CHANGE')]
        self.assertEqual(tc[0], 'CNC_TOOL_CHANGE STAGE=2 TOOL=2 CLEARANCE=5.000')
        self.assertIn('Spindle starts at 12000 RPM after Resume', text)
    def test_single_stage_has_no_tool_change(self):
        text = combine.combine(self.stages(1), {'document': 'Doc'}).decode()
        self.assertNotIn('CNC_TOOL_CHANGE', text); self.assertIn('M117 Job complete', text)
    def test_old_post_rejected(self):
        old = self.stage.replace(b'Mainsail-CNC-Pendant 0.16', b'Mainsail-CNC-Pendant 0.14')
        with self.assertRaisesRegex(ValueError, 'older post'):
            combine.combine([{'data': old, 'tool': {'number': 1}}], {})
    def test_not_retracted_rejected(self):
        lines = self.stage.decode().splitlines()
        i = max(n for n, l in enumerate(lines) if l.startswith('G1') and 'Z' in l)
        lines[i] = 'G1 Z-1.000 F180.0'
        with self.assertRaisesRegex(ValueError, 'retracted'):
            combine.combine([{'data': '\n'.join(lines).encode(), 'tool': {'number': 1}}], {})
    def test_mixed_planes_rejected(self):
        other = self.stage.replace(b'CNC_TRAVEL_PLANE_WORK_Z_MM: 5.000', b'CNC_TRAVEL_PLANE_WORK_Z_MM: 9.000')
        with self.assertRaisesRegex(ValueError, 'retracted|travel planes'):
            combine.combine([{'data': self.stage, 'tool': {'number': 1}}, {'data': other, 'tool': {'number': 2}}], {})

    def test_joined_job_passes_pi_scanner_and_spindle_starts_before_cutting(self):
        sys.path.insert(0, str(ROOT / 'moonraker'))
        from cnc_gcode_scan import scan_file
        data = combine.combine(self.stages(3), {'document': 'Doc', 'setup': 'S'})
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'job.gcode'; path.write_bytes(data)
            model = scan_file(path)
        self.assertEqual(model.issues, []); self.assertEqual(model.tool_changes, 2); self.assertEqual(len(model.sections), 3)
        lines = data.decode().splitlines()
        for i, line in enumerate(lines):
            if line.startswith('CNC_TOOL_CHANGE'):
                after = [l for l in lines[i + 1:] if l and not l.startswith(';')]
                first_m3 = next(n for n, l in enumerate(after) if l.startswith('M3 S'))
                cutting = next(n for n, l in enumerate(after) if l == 'CNC_SPINDLE_FEED_MODE CUT=1')
                self.assertLess(first_m3, cutting, 'spindle command precedes every cutting move after a tool change')

if __name__ == '__main__':
    unittest.main()
