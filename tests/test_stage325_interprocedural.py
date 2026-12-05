import unittest
from diagnosis.stage325_interprocedural import analyze_interprocedural_optimization,inline_leaf_calls
class Stage325Tests(unittest.TestCase):
 def test_transitive_global_summary(self):
  t="# declare int global_count\nfunction write:\nglobal_count = 3\nreturn 0\nend function write\nfunction relay:\nt1 = call write, 0\nreturn t1\nend function relay\n"
  r=analyze_interprocedural_optimization(t);self.assertIn("global_count",r["functions"]["relay"]["transitive_global_writes"])
 def test_constant_specialization_candidate(self):
  t="function inc:\n# parameter int x\nt1 = x + 1\nreturn t1\nend function inc\nfunction main:\nparam 4\nt2 = call inc, 1\nreturn t2\nend function main\n"
  r=analyze_interprocedural_optimization(t);self.assertEqual(len(r["specialization_candidates"]),1)
 def test_leaf_inline_is_verified_or_fails_closed(self):
  t="function inc:\n# parameter int x\nt1 = x + 1\nreturn t1\nend function inc\nfunction main:\nparam 4\nt2 = call inc, 1\nreturn t2\nend function main\n"
  r=inline_leaf_calls(t);self.assertTrue(r["verified"],r["cases"]);self.assertTrue(r["changed"]);self.assertIn("__inl1_t1 = 4 + 1",r["candidate_tac"]);self.assertIn("t2 = __inl1_t1",r["candidate_tac"])
 def test_unsupported_nested_call_not_inline_candidate(self):
  t="function f:\n# parameter int x\nt1 = call other, 0\nreturn t1\nend function f\n"
  r=analyze_interprocedural_optimization(t);self.assertFalse(any(x["eligible"] for x in r["function_inlining_candidates"]))
if __name__=="__main__":unittest.main()
