import unittest
from backend.app import app
from diagnosis.program_slicing import analyze_program_slices
PROJECT={"src/main.c":"""
int global_count = 0;
int helper(int x) { int doubled = x * 2; return doubled; }
int main(void) { int input = 4; int unused = 99; int value = helper(input); global_count = value; return global_count; }
"""}
class ProgramSlicingTests(unittest.TestCase):
 def setUp(self): self.client=app.test_client()
 def test_dependency_graph(self):
  r=analyze_program_slices(PROJECT); self.assertTrue(r["ok"]); self.assertGreater(r["data_dependency_edge_count"],0)
 def test_interprocedural_edge(self):
  r=analyze_program_slices(PROJECT); self.assertTrue(any(e["to_function"]=="src/main.c:helper" for e in r["interprocedural_dependency_edges"]))
 def test_dead_code_advisory_only(self):
  r=analyze_program_slices(PROJECT); self.assertFalse(r["automatic_source_changes_applied"]); self.assertTrue(all(x["automatic_removal"] is False for x in r["dead_code_candidates"]))
 def test_api(self):
  response=self.client.post("/api/project/slicing",json={"files":PROJECT}); self.assertEqual(response.status_code,200)
if __name__=="__main__": unittest.main()
