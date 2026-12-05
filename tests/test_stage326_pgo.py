import unittest
from diagnosis.stage326_pgo import analyze_profile_guided_optimization
class Stage326Tests(unittest.TestCase):
 def tac(self):
  return "function inc:\n# parameter int x\nt1 = x + 1\nreturn t1\nend function inc\nfunction main:\nparam 4\nt2 = call inc, 1\nreturn t2\nend function main\n"
 def hot_profile(self):
  return {"schema":"stage326-v1","function_counts":{"main":1000,"inc":1000},"block_counts":{},"call_counts":{"main->inc":900}}
 def test_hot_call_site_gets_adaptive_inline_candidate(self):
  r=analyze_profile_guided_optimization(self.tac(),self.hot_profile(),thresholds={"benchmark_repetitions":2,"benchmark_samples":2})
  self.assertTrue(r["ok"]);self.assertTrue(r["adaptive_inlining"]["candidates"][0]["hot"]);self.assertTrue(r["adaptive_inlining"]["verified_candidate_returned"])
 def test_cold_call_site_is_not_inlined(self):
  p=self.hot_profile();p["call_counts"]["main->inc"]=2
  r=analyze_profile_guided_optimization(self.tac(),p,thresholds={"benchmark_repetitions":1,"benchmark_samples":1})
  self.assertFalse(r["adaptive_inlining"]["verified_candidate_returned"]);self.assertEqual(r["candidate_tac"],self.tac())
 def test_unknown_profile_function_rejected(self):
  p=self.hot_profile();p["function_counts"]["missing"]=5
  with self.assertRaises(ValueError):analyze_profile_guided_optimization(self.tac(),p)
 def test_negative_counter_rejected(self):
  p=self.hot_profile();p["call_counts"]["main->inc"]=-1
  with self.assertRaises(ValueError):analyze_profile_guided_optimization(self.tac(),p)
 def test_analysis_does_not_modify_source(self):
  r=analyze_profile_guided_optimization(self.tac(),self.hot_profile(),thresholds={"benchmark_repetitions":1,"benchmark_samples":1})
  self.assertFalse(r["source_modified"])
if __name__=="__main__":unittest.main()
