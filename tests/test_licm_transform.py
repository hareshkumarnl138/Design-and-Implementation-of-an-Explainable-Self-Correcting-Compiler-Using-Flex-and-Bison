import unittest
from diagnosis.licm_transform import alias_classify, transform_licm
from compiler.tac_vm import compare_tac

class LicmTransformTests(unittest.TestCase):
    def test_creates_preheader_and_hoists_invariant(self):
        tac="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        r=transform_licm(tac)
        self.assertTrue(r["transformed"])
        self.assertEqual(r["transformation_count"],1)
        self.assertIn("L_licm_main_1:",r["tac"])
        self.assertIn("t1 = 4 + 5",r["tac"].split("L_head:")[0])
    def test_rejects_loop_with_call(self):
        tac="function main:\ni = 0\nL_head:\nt1 = 4 + 5\nt2 = call work, 0\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        self.assertFalse(transform_licm(tac)["transformed"])
    def test_alias_scan_marks_indirect_access(self):
        r=alias_classify("function main:\nt1 = *ptr\nreturn t1\nend function main\n")
        self.assertTrue(r["unknown_alias_present"])
    def test_raw_and_transformed_tac_match(self):
        raw="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
        moved=transform_licm(raw)["tac"]
        result=compare_tac(raw,moved,cases=[[]])
        self.assertTrue(result.passed, result)
    def test_no_candidate_is_noop(self):
        tac="function main:\ni = 0\nL_head:\ni = i + 1\nif i < 3 goto L_head\nreturn i\nend function main\n"
        self.assertFalse(transform_licm(tac)["transformed"])

if __name__=="__main__": unittest.main()
