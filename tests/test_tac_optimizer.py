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
            "function main:\n"
            "x = 5\n"
            "goto L1\n"
            "L1:\n"
            "t1 = x + 2\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 7", optimized)
        self.assertNotIn("t1 =", optimized)

    def test_global_constant_meet_keeps_values_equal_on_all_branches(self):
        source = (
            "function main:\n"
            "ifFalse condition goto L_else\n"
            "x = 7\n"
            "goto L_join\n"
            "L_else:\n"
            "x = 7\n"
            "L_join:\n"
            "t1 = x + 1\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 8", optimized)

    def test_global_constant_meet_drops_different_branch_values(self):
        source = (
            "function main:\n"
            "ifFalse condition goto L_else\n"
            "x = 7\n"
            "goto L_join\n"
            "L_else:\n"
            "x = 9\n"
            "L_join:\n"
            "t1 = x + 1\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("t1 = x + 1", optimized)
        self.assertIn("return t1", optimized)

    def test_constant_branch_prunes_unreachable_block(self):
        source = (
            "function main:\n"
            "x = 0\n"
            "ifFalse x goto L_taken\n"
            "x = 5\n"
            "goto L_join\n"
            "L_taken:\n"
            "x = 10\n"
            "L_join:\n"
            "return x\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertNotIn("x = 5", optimized)
        self.assertIn("return 10", optimized)

    def test_global_dead_temporary_elimination_crosses_blocks(self):
        source = (
            "function main:\n"
            "t1 = 2 + 3\n"
            "goto L1\n"
            "L1:\n"
            "x = t1\n"
            "return x\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertNotIn("t1 =", optimized)
        self.assertIn("return 5", optimized)

    def test_unused_call_result_is_preserved_for_side_effects(self):
        source = "function main:\nt1 = call notify, 0\nreturn\nend function main\n"
        optimized, _ = optimize_tac(source)
        self.assertIn("t1 = call notify, 0", optimized)

    def test_constants_do_not_flow_between_functions(self):
        source = (
            "function first:\nx = 12\nreturn x\nend function first\n"
            "function second:\nreturn x\nend function second\n"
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
            "function main:\n"
            "x = 1\n"
            "L_loop:\n"
            "t1 = x\n"
            "x = x + 1\n"
            "if x goto L_loop\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, blocks = optimize_tac(source)
        self.assertIn("L_loop:", optimized)
        self.assertIn("return", optimized)
        self.assertTrue(blocks)

    def test_scientific_notation_float_suffix_is_folded(self):
        source = (
            "function main:\n"
            "ratio = 3.14e-2f\n"
            "t1 = ratio != 0.5\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 1", optimized)

    def test_hexadecimal_octal_and_bitwise_and_are_folded(self):
        source = (
            "function main:\n"
            "mask = 0xFF & 077\n"
            "t1 = mask >> 1\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 31", optimized)

    def test_bitwise_or_xor_and_shift_operators_are_folded(self):
        source = (
            "function main:\n"
            "t1 = 0x0F | 0x30\n"
            "t2 = t1 ^ 0x0F\n"
            "t3 = t2 << 1\n"
            "return t3\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 96", optimized)

    def test_logical_binary_and_unary_operators_are_folded(self):
        source = (
            "function main:\n"
            "t1 = 0 || 077\n"
            "t2 = !0\n"
            "t3 = t1 && t2\n"
            "t4 = ~0\n"
            "return t3 - t4\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 2", optimized)

    def test_c_integer_division_and_remainder_truncate_toward_zero(self):
        source = (
            "function main:\n"
            "t1 = -7 / 3\n"
            "t2 = -7 % 3\n"
            "t3 = t1 + t2\n"
            "return t3\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return -3", optimized)

    def test_long_integer_suffix_is_not_treated_as_float(self):
        source = (
            "function main:\n"
            "t1 = 5L + 2ULL\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 7", optimized)

    def test_constants_are_not_substituted_inside_string_literals(self):
        source = (
            "function main:\n"
            "x = 5\n"
            'param "x=%d"\n'
            "return x\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn('param "x=%d"', optimized)
        self.assertIn("return 5", optimized)

    def test_scientific_float_condition_prunes_branch(self):
        source = (
            "function main:\n"
            "ratio = 3.14e-2f\n"
            "ifFalse ratio goto L_else\n"
            "return 1\n"
            "L_else:\n"
            "return 0\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 1", optimized)
        self.assertNotIn("L_else:", optimized)
        self.assertNotIn("return 0", optimized)


    def test_call_preserves_non_escaped_local_scalar_constants(self):
        source = (
            "function main:\\n"
            "# declare int local\\n"
            "local = 5\\n"
            "param local\\n"
            "t1 = call consume, 1\\n"
            "t2 = local + 2\\n"
            "return t2\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("param 5", optimized)
        self.assertIn("return 7", optimized)
        self.assertNotIn("local + 2", optimized)

    def test_call_invalidates_global_constant_but_preserves_local(self):
        source = (
            "# declare int shared\\n"
            "function main:\\n"
            "# declare int local\\n"
            "local = 5\\n"
            "shared = 8\\n"
            "t1 = call update_global, 0\\n"
            "t2 = local + 1\\n"
            "t3 = shared + 1\\n"
            "return t2 + t3\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("local = 5", optimized)
        self.assertIn("return 6 + t3", optimized)
        self.assertIn("t3 = shared + 1", optimized)

    def test_call_invalidates_address_escaped_local_constant(self):
        source = (
            "function main:\\n"
            "# declare int local\\n"
            "local = 5\\n"
            "t1 = &local\\n"
            "param t1\\n"
            "t2 = call mutate, 1\\n"
            "t3 = local + 1\\n"
            "return t3\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("t1 = &local", optimized)
        self.assertIn("t3 = local + 1", optimized)
        self.assertIn("return t3", optimized)

    def test_plain_call_preserves_unescaped_local_constants(self):
        source = (
            "function main:\\n"
            "# declare int local\\n"
            "local = 11\\n"
            "call notify, 0\\n"
            "return local + 1\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 12", optimized)

    def test_bitwise_and_does_not_mark_operand_as_address_escaped(self):
        source = (
            "function main:\\n"
            "# declare int left\\n"
            "# declare int right\\n"
            "left = 7\\n"
            "right = 3\\n"
            "t1 = left & right\\n"
            "call notify, 0\\n"
            "return t1\\n"
            "end function main\\n"
        )
        optimized, _ = optimize_tac(source)
        self.assertIn("return 3", optimized)

    def test_does_not_fold_division_by_zero(self):
        optimized, _ = optimize_tac("function main:\nt1 = 4 / 0\nreturn t1\nend function main\n")
        self.assertIn("t1 = 4 / 0", optimized)


if __name__ == "__main__":
    unittest.main()
