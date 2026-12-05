import unittest
from diagnosis.advanced_optimization import analyze_tac_loops, analyze_advanced_project
class AdvancedOptimizationTests(unittest.TestCase):
    def test_detects_loop_and_invariant_scalar_candidate(self):
        tac="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        r=analyze_tac_loops(tac);self.assertGreaterEqual(r["loop_count"],1);self.assertGreaterEqual(r["licm_candidate_count"],1)
    def test_rejects_loop_with_call(self):
        tac="function main:\nL_head:\nt1 = call work, 0\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        self.assertEqual(analyze_tac_loops(tac)["licm_candidate_count"],0)
    def test_never_applies_code_motion(self):
        tac="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        self.assertFalse(analyze_tac_loops(tac)["transformations_applied"])
    def test_interprocedural_memory_summary_is_exposed(self):
        files={"unit.c":"int shared; int read_value(){ return shared; } int write_value(){ shared = 7; return 0; }"}
        r=analyze_advanced_project(files);self.assertIn("memory_dependence",r)
        self.assertIn("unit.c:read_value",r["memory_dependence"]["function_summaries"])
        self.assertFalse(r["optimization_applied"])
if __name__=="__main__":unittest.main()
