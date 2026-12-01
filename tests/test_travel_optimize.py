import importlib.util, pathlib, tempfile, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('travel',ROOT/'moonraker/cnc_travel_optimize.py');travel=importlib.util.module_from_spec(spec);spec.loader.exec_module(travel)
HEADER='; CNC_PENDANT_OPTIMIZER: V1\n; CNC_POST_VERSION: Test 0.5\n; CNC_TRAVEL_CLEARANCE_MM: 5\nG90\nG21\n'
PROGRAM=HEADER+'''; CNC_MOVE: UNKNOWN
G1 X0 Y0 Z10 F100
; CNC_MOVE: TRAVEL_XY
G1 X10 Y0 Z10 F100
; CNC_MOVE: PLUNGE
G1 Z-1 F75
; CNC_MOVE: CUT
G1 X20 F200
; CNC_MOVE: RETRACT_Z
G1 Z10 F100
; CNC_MOVE: TRAVEL_XY
G1 Y10 F100
; CNC_MOVE: CUT
G1 X25 F200
'''
class Travel(unittest.TestCase):
 def run_program(self,s=PROGRAM):return travel.optimize_bytes(s.encode(),3000,180)
 def test_only_proven_travel_feeds_change(self):
  result,report=self.run_program();text=result.decode();self.assertEqual(report['changed_moves'],3)
  self.assertIn('G1 X10 Y0 Z10 F3000',text);self.assertIn('G1 Z10 F180',text)
  self.assertIn('G1 Z-1 F75',text);self.assertIn('G1 X20 F200',text);self.assertIn('G1 X25 F200',text)
  self.assertIn('CNC_SPINDLE_FEED_MODE CUT=0\n; CNC_MOVE: UNKNOWN',text)
  self.assertIn('CNC_SPINDLE_FEED_MODE CUT=1\n; CNC_MOVE: PLUNGE',text)
  self.assertGreaterEqual(report['feed_mode_changes'],4)
  before=[line.rsplit(' F',1)[0] for line in PROGRAM.splitlines() if line.startswith('G1')]
  after=[line.rsplit(' F',1)[0] for line in text.splitlines() if line.startswith('G1')];self.assertEqual(before,after)
 def test_legacy_and_future_headers_rejected(self):
  for s in [PROGRAM.replace(travel.HEADER,''),PROGRAM.replace('OPTIMIZER: V1','OPTIMIZER: V2')]:
   with self.assertRaises(ValueError):self.run_program(s)
 def test_no_inherited_feed_or_mode(self):
  for old,new in [('G90','G91'),('G21','G20'),('G1 X20 F200','G1 X20')]:
   with self.assertRaises(ValueError):self.run_program(PROGRAM.replace(old,new))
 def test_bad_marker_geometry_rejected(self):
  for old,new in [('G1 X10 Y0 Z10 F100','G1 X10 Y0 Z4 F100'),('G1 Z10 F100','G1 X30 Z10 F100'),('G1 Z10 F100','G1 Z-2 F100')]:
   with self.assertRaises(ValueError):self.run_program(PROGRAM.replace(old,new))
 def test_markers_do_not_leak(self):
  for old,new in [('; CNC_MOVE: CUT\nG1 X20','G1 X20'),('; CNC_MOVE: CUT\nG1 X20','; CNC_MOVE: CUT\n; note\nG1 X20')]:
   with self.assertRaises(ValueError):self.run_program(PROGRAM.replace(old,new))
 def test_pause_invalidates_coordinate_knowledge(self):
  result,report=self.run_program(PROGRAM.replace('; CNC_MOVE: RETRACT_Z','PAUSE_BASE\n; CNC_MOVE: RETRACT_Z'))
  self.assertIn('G1 Z10 F100',result.decode());self.assertEqual(report['changed_moves'],1)
 def test_xy_after_pause_keeps_feed_until_height_reestablished(self):
  program=PROGRAM+'PAUSE_BASE\n; CNC_MOVE: TRAVEL_XY\nG1 X100 Y100 F100\n; CNC_MOVE: TRAVEL_XY\nG1 X110 Y100 F100\n; CNC_MOVE: POSITION_Z\nG1 Z10 F100\n; CNC_MOVE: TRAVEL_XY\nG1 X120 Y100 F100\n'
  result,report=self.run_program(program);text=result.decode()
  self.assertIn('G1 X100 Y100 F100',text);self.assertIn('G1 X110 Y100 F100',text)
  self.assertIn('G1 X120 Y100 F3000',text);self.assertEqual(report['changed_moves'],4)
 def test_explicit_same_tool_pause_preserves_planned_coordinates(self):
  program=PROGRAM.replace('; CNC_MOVE: RETRACT_Z','; CNC_PAUSE: SAME_TOOL_RETURN\nPAUSE_BASE\n; CNC_MOVE: RETRACT_Z')
  result,report=self.run_program(program);self.assertEqual(report['changed_moves'],3)
  self.assertIn('G1 Z10 F180',result.decode())
 def test_stock_relative_negative_plane(self):
  header=HEADER.replace('CNC_TRAVEL_CLEARANCE_MM: 5','CNC_TRAVEL_CLEARANCE_MM: -5\n; CNC_STOCK_TOP_WORK_Z_MM: -10\n; CNC_TRAVEL_OFFSET_MM: 5')
  self.assertTrue(travel.inspect_header(header)['compatible'])
  self.assertFalse(travel.inspect_header(header.replace('OFFSET_MM: 5','OFFSET_MM: 6'))['compatible'])
 def test_vertical_travel_boundaries(self):
  base=PROGRAM.replace('; CNC_TRAVEL_CLEARANCE_MM: 5','; CNC_TRAVEL_CLEARANCE_MM: 5\n; CNC_STOCK_TOP_WORK_Z_MM: 0\n; CNC_TRAVEL_OFFSET_MM: 5')
  extra='; CNC_MOVE: TRAVEL_Z\nG1 Z5 F180\n'
  result,_=self.run_program(base+extra);self.assertIn(b'G1 Z5 F180',result)
  with self.assertRaises(ValueError):self.run_program(base+extra.replace('Z5','Z4'))
  result,_=self.run_program(base+'; CNC_MOVE: TRAVEL_Z\nG1 Z20 F100\n');self.assertIn(b'G1 Z20 F180',result)
 def test_reoptimization_rejected(self):
  result,_=self.run_program()
  with self.assertRaises(ValueError):travel.optimize_bytes(result,3000,180)
 def test_nonfinite_rates_rejected(self):
  for rate in [float('nan'),float('inf'),0,-1,120001]:
   with self.assertRaises(ValueError):travel.optimize_bytes(PROGRAM.encode(),rate,180)
 def test_unknown_start_preserved(self):
  result,_=self.run_program();self.assertIn('G1 X0 Y0 Z10 F100',result.decode())
 def test_header_original_not_modified(self):
  original=PROGRAM.encode();result,report=self.run_program();self.assertEqual(original,PROGRAM.encode());self.assertNotEqual(report['source_sha256'],report['output_sha256']);self.assertIn(b'CNC_OPTIMIZED:',result)
 def test_streaming_file_matches_byte_optimizer(self):
  expected,expected_report=self.run_program()
  with tempfile.TemporaryDirectory() as folder:
   source=pathlib.Path(folder)/'source.gcode';target=pathlib.Path(folder)/'target.gcode';source.write_bytes(PROGRAM.encode())
   report=travel.optimize_file(source,3000,180,target)
   self.assertEqual(target.read_bytes(),expected);self.assertEqual(report,expected_report)
 def test_streaming_preview_writes_nothing(self):
  with tempfile.TemporaryDirectory() as folder:
   source=pathlib.Path(folder)/'source.gcode';source.write_bytes(PROGRAM.encode())
   report=travel.optimize_file(source,3000,180)
   self.assertEqual(report['source_sha256'],__import__('hashlib').sha256(PROGRAM.encode()).hexdigest())
   self.assertEqual([p.name for p in pathlib.Path(folder).iterdir()],['source.gcode'])
if __name__=='__main__':unittest.main()
