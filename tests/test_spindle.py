import importlib.util,pathlib,sys,types,unittest
ROOT=pathlib.Path(__file__).parents[1];moonraker=types.ModuleType('moonraker');moonraker.__path__=[];components=types.ModuleType('moonraker.components');components.__path__=[];common=types.ModuleType('moonraker.common');common.RequestType=types.SimpleNamespace(GET='GET',POST='POST');termios=types.ModuleType('termios');termios.CS8=termios.CREAD=termios.CLOCAL=termios.B115200=termios.TCSANOW=termios.TCIFLUSH=0;sys.modules.update({'moonraker':moonraker,'moonraker.components':components,'moonraker.common':common,'termios':termios});spec=importlib.util.spec_from_file_location('moonraker.components.cnc_spindle',ROOT/'moonraker'/'cnc_spindle.py');module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
class SpindleTests(unittest.TestCase):
 def packet(self,temp=52,voltage=1575,current=812,mah=23,erpm100=112):
  data=bytearray([temp])+voltage.to_bytes(2,'big')+current.to_bytes(2,'big')+mah.to_bytes(2,'big')+erpm100.to_bytes(2,'big');return bytes(data+bytes([module.crc8(data)]))
 def test_feedback_is_bounded_and_respects_tolerance(self):
  self.assertEqual(module.feedback_step(50,10000,100),0)
  self.assertEqual(module.feedback_step(4000,10000,100),6)
  self.assertEqual(module.feedback_step(-4000,10000,100),-6)
  self.assertEqual(module.feedback_step(500,10000,100),2)
 def test_parser(self):
  frames=module.KissTelemetryParser(2).feed(b'bad'+self.packet());self.assertEqual(len(frames),1);frame=frames[0];self.assertEqual(frame.electrical_rpm,11200);self.assertEqual(frame.shaft_rpm,5600);self.assertEqual(frame.voltage_v,15.75);self.assertEqual(frame.current_raw_a,8.12)
if __name__=='__main__':unittest.main()
