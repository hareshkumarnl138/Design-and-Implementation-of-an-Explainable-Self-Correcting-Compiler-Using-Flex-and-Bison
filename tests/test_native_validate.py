import shutil
import tempfile
import unittest
from pathlib import Path

from compiler.native_validate import NativeValidationError, compare_native
from compiler_pipeline import DEFAULT_COMPILER, ROOT, compile_to_tac
from compiler.tac_optimizer import optimize_tac

NATIVE_COMPILER = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


@unittest.skipUnless(NATIVE_COMPILER, "GCC or Clang is required for native validation tests")
class NativeValidationTests(unittest.TestCase):
    def test_repository_fixture_matches_native_raw_and_optimized_tac(self):
        source = ROOT / "tests" / "fixtures" / "valid_basic.c"
        raw = compile_to_tac(str(source), DEFAULT_COMPILER)
        optimized, _ = optimize_tac(raw, target_abi="llp64")
        report = compare_native(
            source, raw, optimized, target_abi="llp64",
            native_compiler=NATIVE_COMPILER,
        )
        self.assertTrue(report.passed, [case.reason for case in report.cases])
        case = report.cases[0]
        self.assertEqual(case.native.stdout, "factorial(5) = 120\\n")
        self.assertEqual(case.native.exit_code, 0)
        self.assertTrue(case.raw_matches_native)
        self.assertTrue(case.optimized_matches_native)

    def test_scalar_main_arguments_are_passed_to_native_and_tac_equally(self):
        with tempfile.TemporaryDirectory(prefix="native-main-args-") as directory:
            source = Path(directory) / "main_args.c"
            source.write_text(
                '#include <stdio.h>\\n'
                'int main(int flag) {\\n'
                '    printf("flag=%d\\\\n", flag);\\n'
                '    return flag;\\n'
                '}\\n',
                encoding="utf-8",
            )
            raw = compile_to_tac(str(source), DEFAULT_COMPILER)
            optimized, _ = optimize_tac(raw, target_abi="llp64")
            report = compare_native(
                source, raw, optimized, target_abi="llp64",
                cases=[[0], [7], [42]], native_compiler=NATIVE_COMPILER,
            )
            self.assertTrue(report.passed, [case.reason for case in report.cases])
            self.assertEqual(
                [case.native.stdout for case in report.cases],
                ["flag=0\\n", "flag=7\\n", "flag=42\\n"],
            )
            self.assertEqual([case.native.exit_code for case in report.cases], [0, 7, 42])

    def test_native_comparison_detects_optimized_tac_mismatch(self):
        source = ROOT / "tests" / "fixtures" / "valid_basic.c"
        raw = compile_to_tac(str(source), DEFAULT_COMPILER)
        optimized, _ = optimize_tac(raw, target_abi="llp64")
        deliberately_wrong = optimized.replace("return 0", "return 1")
        self.assertNotEqual(optimized, deliberately_wrong)
        report = compare_native(
            source, raw, deliberately_wrong, target_abi="llp64",
            native_compiler=NATIVE_COMPILER,
        )
        self.assertFalse(report.passed)
        self.assertTrue(report.cases[0].raw_matches_native)
        self.assertFalse(report.cases[0].optimized_matches_native)

    def test_native_compilation_errors_are_not_reported_as_a_pass(self):
        source = ROOT / "tests" / "fixtures" / "valid_basic.c"
        raw = compile_to_tac(str(source), DEFAULT_COMPILER)
        optimized, _ = optimize_tac(raw, target_abi="llp64")
        with tempfile.TemporaryDirectory(prefix="native-invalid-") as directory:
            invalid = Path(directory) / "invalid.c"
            invalid.write_text("int main(void) { return ; }", encoding="utf-8")
            with self.assertRaises(NativeValidationError):
                compare_native(
                    invalid, raw, optimized, target_abi="llp64",
                    native_compiler=NATIVE_COMPILER,
                )


if __name__ == "__main__":
    unittest.main()
