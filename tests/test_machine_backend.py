import os,shutil,tempfile,subprocess,unittest
from pathlib import Path
from compiler.machine_backend import lower_tac_to_mir,allocate_registers,emit_x86_64,CodegenError

class Stage329Tests(unittest.TestCase):
    def test_graph_colouring_and_interference(self):
        f=lower_tac_to_mir("function main:\nt1 = 4\nt2 = 3\nt3 = t1 + t2\nreturn t3\nend function main")[0]
        a=allocate_registers(f)
        self.assertIn("t1",a.interference["t2"])
        self.assertNotEqual(a.locations["t1"],a.locations["t2"])
    def test_spill_slots_avoid_saved_register_area(self):
        f=lower_tac_to_mir("function main:\na = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\ng = a + b\nh = c + d\ni = e + f\nreturn g\nend function main")[0]
        a=allocate_registers(f)
        self.assertTrue(a.spills)
        self.assertTrue(all(offset>=36 for offset in a.spills.values()))
    def test_call_lowering_and_sysv_preserved_registers(self):
        t="function inc:\n# parameter int x\ny = x + 1\nreturn y\nend function inc\nfunction main:\nparam 41\nt1 = call inc, 1\nreturn t1\nend function main"
        fs=lower_tac_to_mir(t);asm=emit_x86_64(fs)
        self.assertIn("call inc",asm)
        self.assertIn("pushq %r12",asm)
        self.assertEqual(fs[1].instructions[0].args,["41"])
    def test_unresolved_call_rejected(self):
        with self.assertRaises(CodegenError):
            lower_tac_to_mir("function main:\nparam 1\nt = call missing, 1\nreturn t\nend function main")
    def test_argument_count_rejected(self):
        with self.assertRaises(CodegenError):
            lower_tac_to_mir("function f:\n# parameter int x\nreturn x\nend function f\nfunction main:\nt = call f, 0\nreturn t\nend function main")
    @unittest.skipIf(os.name == "nt", "Stage 3.29 emits the x86-64 System V ABI; native linking test requires a POSIX host")
    @unittest.skipUnless(shutil.which("gcc") or shutil.which("cc"),"native compiler unavailable")
    def test_multi_function_native_link_and_call(self):
        t="function add_one:\n# parameter int x\ny = x + 1\nreturn y\nend function add_one\nfunction twice:\n# parameter int x\nparam x\nt = call add_one, 1\nu = t + t\nreturn u\nend function twice\nfunction main:\nparam 20\nt = call twice, 1\nreturn t\nend function main"
        with tempfile.TemporaryDirectory() as d:
            s=Path(d)/"out.s";e=Path(d)/"out"
            s.write_text(emit_x86_64(lower_tac_to_mir(t)))
            p=subprocess.run([shutil.which("gcc") or shutil.which("cc"),str(s),"-o",str(e)],capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(subprocess.run([str(e)]).returncode,42)

if __name__=="__main__": unittest.main()
