"""Integration tests for parsing, AST construction, semantic checks, and TAC."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PARSER = ROOT / "compiler" / "build" / "parser"
FIXTURES = ROOT / "tests" / "fixtures"

class ParserTests(unittest.TestCase):
    def run_parser(self, source, *args):
        return subprocess.run([str(PARSER), *args, "-"], input=source.encode(),
            capture_output=True, check=False, cwd=ROOT)

    def test_valid_fixture_parses_and_checks(self):
        source = (FIXTURES / "valid_basic.c").read_text(encoding="utf-8")
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"analysis successful", result.stdout)

    def test_missing_semicolon_is_rejected(self):
        result = self.run_parser("int main(void) { int value = 4 return value; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SYN100", result.stderr)

    def test_recovers_and_reports_multiple_statement_errors(self):
        source = "int main(void) { int first = ; int second = ; return 0; }"
        result = self.run_parser(source)
        self.assertNotEqual(result.returncode, 0)
        diagnostics = result.stderr.decode(errors="replace")
        self.assertGreaterEqual(diagnostics.count("SYN100"), 2, diagnostics)

    def test_empty_translation_unit_is_accepted(self):
        result = self.run_parser("")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_ast_json_contains_function_and_declaration(self):
        result = self.run_parser("int main(void) { int count = 3; return count; }", "--ast")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b'"kind": "translation_unit"', result.stdout)
        self.assertIn(b'"kind": "function"', result.stdout)
        self.assertIn(b'"kind": "declaration"', result.stdout)
        self.assertIn(b'"text": "count"', result.stdout)

    def test_tac_emits_arithmetic_and_return(self):
        result = self.run_parser("int main(void) { int a = 2; int b = 3; int c; c = a + b * 4; return c; }", "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertIn("# Three-address code (TAC)", output)
        self.assertIn("t1 = b * 4", output)
        self.assertIn("t2 = a + t1", output)
        self.assertIn("c = t2", output)
        self.assertIn("return c", output)

    def test_tac_emits_if_labels(self):
        result = self.run_parser("int main(void) { int x = 1; if (x) x = x + 1; else x = 0; return x; }", "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertIn("ifFalse x goto L_else_", output)
        self.assertIn("L_end_", output)

    def test_undeclared_variable_is_semantic_error(self):
        result = self.run_parser("int main(void) { missing = 2; return 0; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM002", result.stderr)

    def test_same_scope_redeclaration_is_semantic_error(self):
        result = self.run_parser("int main(void) { int value; int value; return 0; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM001", result.stderr)

    def test_incompatible_return_type_is_semantic_error(self):
        result = self.run_parser('int main(void) { return "not an integer"; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM008", result.stderr)


    def test_function_call_argument_count_is_checked(self):
        source = "int add(int left, int right) { return left + right; } int main(void) { return add(1); }"
        result = self.run_parser(source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM011", result.stderr)

    def test_function_call_argument_types_are_checked(self):
        source = 'int take(int value) { return value; } int main(void) { return take("wrong"); }'
        result = self.run_parser(source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM012", result.stderr)

    def test_valid_function_call_signature_is_accepted(self):
        source = "int add(int left, int right) { return left + right; } int main(void) { return add(2, 3); }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_uninitialized_local_read_is_reported_as_warning(self):
        source = "int main(void) { int value; return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_assignment_initializes_local_variable(self):
        source = "int main(void) { int value; value = 7; return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)


    def test_if_without_else_does_not_definitely_initialize(self):
        source = "int main(int flag) { int value; if (flag) { value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_if_else_initializes_on_both_paths(self):
        source = "int main(int flag) { int value; if (flag) { value = 10; } else { value = 20; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_if_else_initialization_missing_on_one_path_warns(self):
        source = "int main(int flag) { int value; if (flag) { value = 10; } else { value = 20; } if (flag) { value = 30; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)
        source = "int main(int flag) { int value; if (flag) { value = 10; } else { } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_constant_true_if_initializes_variable(self):
        source = "int main(void) { int value; if (1) { value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_constant_false_if_does_not_initialize_variable(self):
        source = "int main(void) { int value; if (0) { value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_while_body_assignment_is_not_assumed_to_execute(self):
        source = "int main(int flag) { int value; while (flag) { value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)


    def test_do_while_body_assignment_is_definite(self):
        source = "int main(int flag) { int value; do { value = 10; } while (flag); return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_do_while_break_before_assignment_keeps_warning(self):
        source = "int main(int flag) { int value; do { if (flag) break; value = 10; } while (flag); return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_do_while_nested_break_does_not_count_as_outer_break(self):
        source = "int main(int flag) { int value; do { while (flag) { break; } value = 10; } while (flag); return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_while_condition_side_effect_initializes_before_exit(self):
        source = "int main(void) { int value; while ((value = 1)) { break; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_for_body_assignment_is_not_assumed_to_execute(self):
        source = "int main(int flag) { int value; for (; flag; ) { value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_for_initializer_assignment_is_definite_after_loop(self):
        source = "int main(int flag) { int value; for (value = 10; flag; value++) { } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_for_initializer_declaration_is_scoped_to_loop(self):
        source = "int main(void) { for (int index = 0; index < 2; index++) { } return index; }"
        result = self.run_parser(source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM002", result.stderr)

    def test_for_initializer_variable_is_visible_inside_loop(self):
        source = "int main(void) { for (int index = 0; index < 2; index++) { int copy = index; } return 0; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM002", result.stderr)

    def test_for_loop_with_all_optional_clauses_empty_builds_tac(self):
        source = "int main(void) { for (;;) { break; } return 0; }"
        result = self.run_parser(source, "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertIn("# Three-address code (TAC)", output)
        self.assertIn("# break", output)


    def test_cfg_return_branch_does_not_leak_uninitialized_path(self):
        source = "int main(int flag) { int value; if (flag) { value = 10; } else { return 0; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_cfg_return_before_assignment_makes_later_path_safe(self):
        source = "int main(int flag) { int value; if (flag) return 0; value = 10; return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_cfg_break_path_before_assignment_is_reported(self):
        source = "int main(int flag) { int value; while (1) { if (flag) break; value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_cfg_assignment_before_unconditional_break_is_definite(self):
        source = "int main(void) { int value; while (1) { value = 10; break; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_cfg_for_loop_break_path_is_merged_with_loop_iterations(self):
        source = "int main(int flag) { int value; for (;;) { if (flag) break; value = 10; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_cfg_continue_path_reaches_do_while_condition(self):
        source = "int main(int flag) { int value; do { if (flag) continue; value = 10; } while (0); return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_cfg_nested_loop_break_does_not_exit_outer_loop(self):
        source = "int main(void) { int value; while (1) { while (1) { break; } value = 10; break; } return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_cfg_short_circuit_rhs_assignment_is_not_definite(self):
        source = "int main(int flag) { int value; flag && (value = 10); return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"SEM013", result.stderr)

    def test_cfg_unreachable_read_after_return_is_ignored(self):
        source = "int main(void) { int value; return 0; return value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_cfg_global_variables_start_initialized(self):
        source = "int global_value; int main(void) { return global_value; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"SEM013", result.stderr)

    def test_break_outside_loop_is_semantic_error(self):
        result = self.run_parser("int main(void) { break; return 0; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM009", result.stderr)

    def test_continue_outside_loop_is_semantic_error(self):
        result = self.run_parser("int main(void) { continue; return 0; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SEM010", result.stderr)

    def test_break_and_continue_inside_nested_loops_are_valid(self):
        source = "int main(void) { int i = 0; while (i < 3) { if (i) break; else continue; } return 0; }"
        result = self.run_parser(source)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_nested_scope_can_shadow_outer_variable(self):
        result = self.run_parser("int main(void) { int value; { int value; value = 2; } return 0; }")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


    def test_tac_resolves_while_break_and_continue_targets(self):
        source = "int main(void) { int i = 0; while (i < 5) { if (i) break; else continue; } return i; }"
        result = self.run_parser(source, "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertNotIn("target resolution pending", output)
        self.assertRegex(output, r"goto L_end_while_\d+ # break")
        self.assertRegex(output, r"goto L_while_\d+ # continue")

    def test_tac_resolves_do_while_continue_to_condition(self):
        source = "int main(void) { int i = 0; do { i++; continue; } while (i < 5); return i; }"
        result = self.run_parser(source, "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertRegex(output, r"goto L_do_condition_\d+ # continue")
        self.assertRegex(output, r"L_do_condition_\d+:")

    def test_tac_resolves_for_continue_to_step_expression(self):
        source = "int main(void) { int i = 0; for (i = 0; i < 5; i++) { if (i) continue; break; } return i; }"
        result = self.run_parser(source, "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertRegex(output, r"goto L_for_step_\d+ # continue")
        self.assertRegex(output, r"goto L_end_for_\d+ # break")

    def test_tac_nested_loops_use_nearest_loop_targets(self):
        source = "int main(void) { int i = 0; int j = 0; while (i < 3) { for (j = 0; j < 2; j++) { break; } continue; } return 0; }"
        result = self.run_parser(source, "--tac")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        output = result.stdout.decode()
        self.assertRegex(output, r"goto L_end_for_\d+ # break")
        self.assertRegex(output, r"goto L_while_\d+ # continue")
        self.assertNotIn("target resolution pending", output)


if __name__ == "__main__":
    unittest.main()
