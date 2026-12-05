import unittest
from diagnosis.ssa_analysis import build_ssa,eliminate_proven_dead_tac
class SSAAnalysisTests(unittest.TestCase):
 def test_join_creates_phi_node(self):
  tac="function main:\nifFalse flag goto L_else\nx = 1\ngoto L_join\nL_else:\nx = 2\nL_join:\nreturn x\nend function main\n"
  r=build_ssa(tac);self.assertGreaterEqual(r["phi_node_count"],1)
 def test_cfg_path_edges_retained(self):
  tac="function main:\nifFalse c goto L1\nreturn 1\nL1:\nreturn 0\nend function main\n"
  self.assertTrue(build_ssa(tac)["functions"]["main"]["path_edges"])
 def test_unused_pure_temp_removed(self):
  tac="function main:\nt1 = 2 + 3\nt2 = 4 + 5\nreturn t2\nend function main\n"
  out,a=eliminate_proven_dead_tac(tac);self.assertNotIn("t1 =",out);self.assertIn("t2 =",out);self.assertEqual(a["removed_count"],1)
 def test_call_result_preserved(self):
  tac="function main:\nt1 = call notify, 0\nreturn\nend function main\n"
  out,a=eliminate_proven_dead_tac(tac);self.assertIn("call notify",out);self.assertEqual(a["removed_count"],0)
if __name__=="__main__":unittest.main()
