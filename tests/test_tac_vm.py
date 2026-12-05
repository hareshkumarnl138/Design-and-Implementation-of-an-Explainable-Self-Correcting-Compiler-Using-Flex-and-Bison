import unittest

from compiler.tac_optimizer import optimize_tac
from compiler.tac_vm import UnsupportedTAC, compare_tac, execute_tac
from compiler_pipeline import DEFAULT_COMPILER, ROOT, compile_to_tac


class DifferentialValidationTests(unittest.TestCase):
    def test_raw_and_optimized_arithmetic_have_same_return_value(self):
        raw = (
            "function main:\n"
            "# return-type int\n"
            "# declare int value\n"
            "value = 5\n"
            "t1 = value * 4\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(raw)
        report = compare_tac(raw, optimized)
        self.assertTrue(report.passed, report.cases[0].reason)
        self.assertEqual(report.cases[0].raw.return_value, 20)
        self.assertEqual(report.cases[0].optimized.return_value, 20)

    def test_branch_inputs_compare_across_multiple_main_argument_cases(self):
        raw = (
            "function main:\n"
            "# return-type int\n"
            "# parameter int flag\n"
            "# declare int result\n"
            "ifFalse flag goto L_else\n"
            "result = 11\n"
            "goto L_end\n"
            "L_else:\n"
            "result = 22\n"
            "L_end:\n"
            "return result\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(raw)
        report = compare_tac(raw, optimized, cases=[[0], [1], [-1]])
        self.assertTrue(report.passed, [case.reason for case in report.cases])
        self.assertEqual(report.comparisons, 3)
        self.assertEqual(
            [case.raw.return_value for case in report.cases],
            [22, 11, 11],
        )

    def test_user_function_and_printf_output_are_compared(self):
        raw = (
            "function twice:\n"
            "# return-type int\n"
            "# parameter int value\n"
            "t1 = value * 2\n"
            "return t1\n"
            "end function twice\n"
            "function main:\n"
            "# return-type int\n"
            "param \"answer=%d\\n\"\n"
            "param 21\n"
            "t1 = call twice, 1\n"
            "param t1\n"
            "t2 = call printf, 2\n"
            "return t1\n"
            "end function main\n"
        )
        optimized, _ = optimize_tac(raw)
        report = compare_tac(raw, optimized)
        self.assertTrue(report.passed, report.cases[0].reason)
        self.assertEqual(report.cases[0].raw.stdout, "answer=42\n")
        self.assertEqual(report.cases[0].optimized.stdout, "answer=42\n")
        self.assertEqual(report.cases[0].raw.return_value, 42)

    def test_repository_fixture_matches_and_produces_expected_output(self):
        source = ROOT / "tests" / "fixtures" / "valid_basic.c"
        raw = compile_to_tac(str(source), DEFAULT_COMPILER)
        optimized, _ = optimize_tac(raw, target_abi="llp64")
        report = compare_tac(raw, optimized, target_abi="llp64")
        self.assertTrue(report.passed, report.cases[0].reason)
        self.assertEqual(report.cases[0].raw.stdout, "factorial(5) = 120\n")
        self.assertEqual(report.cases[0].optimized.stdout, "factorial(5) = 120\n")
        self.assertEqual(report.cases[0].raw.return_value, 0)

    def test_differential_report_detects_observable_mismatch(self):
        raw = "function main:\n# return-type int\nreturn 3\nend function main\n"
        wrong = "function main:\n# return-type int\nreturn 4\nend function main\n"
        report = compare_tac(raw, wrong)
        self.assertFalse(report.passed)
        self.assertIn("observable behavior differs", report.cases[0].reason)

    def test_unsupported_instruction_fails_closed(self):
        tac = (
            "function main:\n"
            "arr[0] = 7\n"
            "return 0\n"
            "end function main\n"
        )
        report = compare_tac(tac, tac)
        self.assertFalse(report.passed)
        self.assertIn("unsupported TAC instruction", report.cases[0].reason)

    def test_execute_tac_returns_captured_output_and_trace(self):
        tac = (
            "function main:\n"
            "# return-type int\n"
            "param \"ok\\n\"\n"
            "t1 = call printf, 1\n"
            "return 0\n"
            "end function main\n"
        )
        result = execute_tac(tac)
        self.assertEqual(result.stdout, "ok\n")
        self.assertEqual(result.return_value, 0)
        self.assertTrue(result.trace)


if __name__ == "__main__":
    unittest.main()
