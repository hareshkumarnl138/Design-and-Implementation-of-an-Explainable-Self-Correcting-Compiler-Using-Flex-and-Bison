import unittest

from compiler.tac_optimizer import build_basic_blocks, optimize_tac


class TacOptimizerTests(unittest.TestCase):
    def test_builds_blocks_and_branch_successors(self):
        tac = [
            "function main:",
            "ifFalse x goto L_else_1",
            "x = 1",
            "goto L_end_2",
            "L_else_1:",
            "x = 2",
            "L_end_2:",
            "return x",
            "end function main",
        ]
        blocks = build_basic_blocks(tac)
        by_name = {block.name: block for block in blocks}
        self.assertIn("L_else_1", by_name)
        self.assertIn("L_end_2", by_name)
        self.assertIn("L_else_1", by_name["B1"].successors)

    def test_constant_folding_and_propagation(self):
        source = "# TAC\nfunction main:\nt1 = 2 + 3\nt2 = t1 * 4\nx = t2\nreturn x\nend function main\n"
        optimized, _ = optimize_tac(source)
        self.assertIn("x = 20", optimized)
        self.assertNotIn("t1 =", optimized)
        self.assertNotIn("t2 =", optimized)

    def test_preserves_side_effects_and_branch_targets(self):
        source = "function main:\nparam x\ncall print, 1\ngoto L1\nL1:\nreturn\nend function main\n"
        optimized, blocks = optimize_tac(source)
        self.assertIn("param x", optimized)
        self.assertIn("call print, 1", optimized)
        self.assertIn("goto L1", optimized)
        self.assertTrue(any(b.name == "L1" for b in blocks))


    def test_global_constant_propagation_crosses_basic_blocks(self):
        source = (
            "function main:\\n"
            "x = 5\\n"
            "goto L1\\n"
            "L1:\\n"
            "t1 = x + 2\\n"
            "return t1\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 7", optimized)
        self.assertNotIn("t1 =", optimized)

    def test_global_constant_meet_keeps_values_equal_on_all_branches(self):
        source = (
            "function main:\\n"
            "ifFalse condition goto L_else\\n"
            "x = 7\\n"
            "goto L_join\\n"
            "L_else:\\n"
            "x = 7\\n"
            "L_join:\\n"
            "t1 = x + 1\\n"
            "return t1\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 8", optimized)

    def test_global_constant_meet_drops_different_branch_values(self):
        source = (
            "function main:\\n"
            "ifFalse condition goto L_else\\n"
            "x = 7\\n"
            "goto L_join\\n"
            "L_else:\\n"
            "x = 9\\n"
            "L_join:\\n"
            "t1 = x + 1\\n"
            "return t1\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("t1 = x + 1", optimized)
        self.assertIn("return t1", optimized)

    def test_constant_branch_prunes_unreachable_block(self):
        source = (
            "function main:\\n"
            "x = 4\\n"
            "ifFalse x goto L_taken\\n"
            "x = 5\\n"
            "goto L_join\\n"
            "L_taken:\\n"
            "x = 10\\n"
            "L_join:\\n"
            "return x\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertNotIn("x = 5", optimized)
        self.assertIn("return 10", optimized)

    def test_global_dead_temporary_elimination_crosses_blocks(self):
        source = (
            "function main:\\n"
            "t1 = 2 + 3\\n"
            "goto L1\\n"
            "L1:\\n"
            "x = t1\\n"
            "return x\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertNotIn("t1 =", optimized)
        self.assertIn("return 5", optimized)

    def test_unused_call_result_is_preserved_for_side_effects(self):
        source = "function main:\\nt1 = call notify, 0\\nreturn\\nend function main\\n"
        optimized, _ = optimize_tac(source)
        self.assertIn("t1 = call notify, 0", optimized)

    def test_constants_do_not_flow_between_functions(self):
        source = (
            "function first:\\nx = 12\\nreturn x\\nend function first\\n"
            "function second:\\nreturn x\\nend function second\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return x", optimized)
        self.assertIn("return 12", optimized)

    def test_goto_with_break_comment_is_a_cfg_terminator(self):
        blocks = build_basic_blocks([
            "function main:",
            "goto L_end # break",
            "x = 1",
            "L_end:",
            "return",
            "end function main",
        ])
        by_name = {block.name: block for block in blocks}
        first = next(block for block in blocks if "function main:" in block.instructions)
        self.assertEqual(first.successors, ["L_end"])
        self.assertIn("x = 1", by_name[next(
            block.name for block in blocks if "x = 1" in block.instructions
        )].instructions)

    def test_global_optimizer_converges_on_loop_back_edges(self):
        source = (
            "function main:\\n"
            "x = 1\\n"
            "L_loop:\\n"
            "t1 = x\\n"
            "x = x + 1\\n"
            "if x goto L_loop\\n"
            "return t1\\n"
            "end function main\\n"
        )
        optimized, blocks = optimize_tac(source)
        self.assertIn("L_loop:", optimized)
        self.assertIn("return", optimized)
        self.assertTrue(blocks)

    def test_does_not_fold_division_by_zero(self):
        optimized, _ = optimize_tac("function main:\nt1 = 4 / 0\nreturn t1\nend function main\n")
        self.assertIn("t1 = 4 / 0", optimized)


if __name__ == "__main__":
    unittest.main()
