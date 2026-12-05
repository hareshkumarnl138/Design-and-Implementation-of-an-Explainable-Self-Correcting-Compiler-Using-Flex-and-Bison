import unittest
from diagnosis.interprocedural_memory import analyze_project_memory

class InterproceduralMemoryTests(unittest.TestCase):
    def test_propagates_callee_global_effects(self):
        files={"a.c":"int shared; int writer(){ shared = 9; return 0; }",
               "b.c":"int shared; int reader(){ return shared; }"}
        tac={"a.c":"# declare int shared\nfunction writer:\nshared = 9\nreturn 0\nend function writer\n",
             "b.c":"# declare int shared\nfunction reader:\nt1 = shared\nreturn t1\nend function reader\n"}
        r=analyze_project_memory(files,tac)
        self.assertIn("shared",r["functions"]["a.c:writer"]["transitive_effects"]["writes"])
        self.assertIn("shared",r["functions"]["b.c:reader"]["transitive_effects"]["reads"])
    def test_points_to_records_address_escape(self):
        r=analyze_project_memory({},{"main.c":"function main:\nt1 = &local\nreturn 0\nend function main\n"})
        self.assertIn("local",r["interprocedural_points_to"]["escaped_objects"])
    def test_direct_pointer_assignment_resolves_indirect_target(self):
        tac={"main.c":"function main:\np = &local\nt1 = *p\nreturn t1\nend function main\n"}
        r=analyze_project_memory({},tac)
        points=r["functions"]["main.c:main"]["points_to"]
        self.assertEqual(points["pointer_targets"]["p"],["local"])
        self.assertIn("local",points["indirect_targets"])
    def test_unknown_external_call_clobbers_globals(self):
        r=analyze_project_memory({},{"main.c":"# declare int shared\nfunction main:\nt1 = call external, 0\nreturn t1\nend function main\n"})
        event=r["functions"]["main.c:main"]["events"][0]
        self.assertIn("shared",event["writes"])
        self.assertIsNotNone(event["unknown_memory_version"])
    def test_pure_scalar_candidate_is_advisory(self):
        r=analyze_project_memory({},{"main.c":"function main:\nt1 = 4 + 5\nreturn t1\nend function main\n"})
        self.assertEqual(r["candidate_count"],1)
        self.assertFalse(r["global_code_motion_candidates"][0]["transformation_applied"])
    def test_memory_dependent_expression_not_candidate(self):
        r=analyze_project_memory({},{"main.c":"# declare int shared\nfunction main:\nt1 = shared + 5\nreturn t1\nend function main\n"})
        self.assertEqual(r["candidate_count"],0)

if __name__=="__main__":unittest.main()
