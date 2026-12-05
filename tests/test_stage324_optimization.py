import unittest
from diagnosis.stage324_optimization import analyze_advanced_tac,sparse_conditional_constant_propagation,memory_aware_gvn
class Stage324Tests(unittest.TestCase):
 def test_sccp_prunes_infeasible_branch(self):
  t="function main:\nt1 = 2 + 3\nif t1 goto Lyes\ngoto Lno\nLyes:\nreturn 1\nLno:\nreturn 0\nend function main\n";r=sparse_conditional_constant_propagation(t)
  self.assertTrue(r["converged"]);self.assertIn("Lyes",r["executable_blocks"]);self.assertNotIn("Lno",r["executable_blocks"])
 def test_gvn_commutative(self):
  self.assertEqual(memory_aware_gvn("function main:\nt1 = a + b\nt2 = b + a\nreturn t2\nend function main\n")["count"],1)
 def test_call_invalidates_gvn(self):
  t="function main:\nt1 = a + b\nt3 = call mutate, 0\nt2 = b + a\nreturn t2\nend function main\n";self.assertEqual(memory_aware_gvn(t)["count"],0)
 def test_analysis_is_non_mutating(self):
  r=analyze_advanced_tac("function main:\nt1 = 2 + 3\nreturn t1\nend function main\n");self.assertFalse(r["source_modified"]);self.assertTrue(r["ok"])
if __name__=="__main__":unittest.main()
