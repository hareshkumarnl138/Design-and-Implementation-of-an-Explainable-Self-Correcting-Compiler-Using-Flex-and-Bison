import shutil,tempfile,subprocess,unittest
from pathlib import Path
from compiler.machine_backend import lower_tac_to_mir,allocate_registers,emit_x86_64,CodegenError
class Stage328Tests(unittest.TestCase):
 def test_mir_and_register_allocation(self):
  f=lower_tac_to_mir("function main:\nt1 = 4\nt2 = t1 + 3\nreturn t2\nend function main")[0];a=allocate_registers(f)
  self.assertIn("t2",a.locations);self.assertIn("addl",emit_x86_64([f]))
 def test_branch_lowering(self):
  t="function main:\nt1 = 1\nif t1 goto L1\nreturn 0\nL1:\nreturn 7\nend function main"
  self.assertIn("jne .main_L1",emit_x86_64(lower_tac_to_mir(t)))
 def test_calls_rejected(self):
  with self.assertRaises(CodegenError):lower_tac_to_mir("function main:\nt1 = call f, 0\nreturn t1\nend function main")
 @unittest.skipUnless(shutil.which("gcc") or shutil.which("cc"),"native compiler unavailable")
 def test_native_binary(self):
  t="function main:\nt1 = 40\nt2 = t1 + 2\nreturn t2\nend function main"
  with tempfile.TemporaryDirectory() as d:
   s=Path(d)/"out.s";e=Path(d)/"out";s.write_text(emit_x86_64(lower_tac_to_mir(t)))
   p=subprocess.run([shutil.which("gcc") or shutil.which("cc"),str(s),"-o",str(e)],capture_output=True,text=True)
   self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(subprocess.run([str(e)]).returncode,42)
if __name__=="__main__":unittest.main()
