import unittest
from diagnosis.memory_ssa import build_memory_ssa, analyze_memory_dependence

class MemorySSATests(unittest.TestCase):
    def test_global_write_advances_memory_version(self):
        tac="# declare int shared\nfunction main:\nshared = 4\nt1 = shared + 1\nreturn t1\nend function main\n"
        r=build_memory_ssa(tac)["functions"]["main"]
        self.assertEqual([x["version"] for x in r["chains"]["shared"]],[0,1])
    def test_read_after_write_dependency_is_reported(self):
        tac="# declare int shared\nfunction main:\nshared = 4\nt1 = shared + 1\nreturn t1\nend function main\n"
        r=analyze_memory_dependence(tac)
        self.assertEqual(r["dependence_edge_count"],1)
        self.assertEqual(r["dependence_edges"][0]["kind"],"memory_def_use")
    def test_unknown_pointer_or_call_effect_is_clobber(self):
        tac="# declare int shared\nfunction main:\nt1 = call mutate, 0\nreturn t1\nend function main\n"
        r=build_memory_ssa(tac)["functions"]["main"]
        self.assertTrue(r["unknown_alias_effects_present"])
    def test_no_memory_event_for_pure_local_arithmetic(self):
        tac="# declare int shared\nfunction main:\nt1 = 4 + 5\nreturn t1\nend function main\n"
        r=build_memory_ssa(tac)["functions"]["main"]
        self.assertEqual(r["events"],[])
if __name__=="__main__":unittest.main()
