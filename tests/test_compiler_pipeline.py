import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "compiler_pipeline.py"
FIXTURE = ROOT / "tests" / "fixtures" / "valid_basic.c"

class CompilerPipelineTests(unittest.TestCase):
    def run_pipeline(self, *args):
        return subprocess.run(
            [sys.executable, str(PIPELINE), str(FIXTURE), *args],
            cwd=ROOT, text=True, capture_output=True, check=False, timeout=20,
        )

    def test_o0_emits_raw_tac(self):
        result = self.run_pipeline("-O0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("function", result.stdout)
        self.assertIn("return", result.stdout)

    def test_o1_preserves_non_escaped_fixture_locals_across_calls(self):
        result = self.run_pipeline("-O1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mask = 63", result.stdout)
        self.assertNotIn("t7 = mask >= 10", result.stdout)
        self.assertNotIn("t8 = ratio != 0.5", result.stdout)
        self.assertNotIn("t9 = t7 && t8", result.stdout)
        self.assertNotIn("ifFalse t9 goto", result.stdout)

    def test_o1_emits_function_type_metadata_and_accepts_llp64_profile(self):
        result = self.run_pipeline("-O1", "--target-abi", "llp64")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# return-type int", result.stdout)
        self.assertIn("# parameter int n", result.stdout)

    def test_o1_rejects_unknown_target_abi(self):
        result = self.run_pipeline("-O1", "--target-abi", "ilp32")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stderr)

    def test_o1_differentially_validates_real_fixture(self):
        result = self.run_pipeline("-O1", "--target-abi", "llp64", "--validate", "--report")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Differential validation PASSED (1 case(s))", result.stderr)

    def test_o1_native_validates_real_fixture(self):
        result = self.run_pipeline(
            "-O1", "--target-abi", "llp64", "--native-validate", "--report"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Native validation PASSED (1 case(s))", result.stderr)

    def test_native_validate_requires_optimization(self):
        result = self.run_pipeline("-O0", "--native-validate")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires -O1", result.stderr)

    def test_validate_requires_optimization(self):
        result = self.run_pipeline("-O0", "--validate")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires -O1", result.stderr)

    def test_o1_runs_optimizer_and_reports_blocks(self):
        result = self.run_pipeline("-O1", "--blocks", "--report")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("function", result.stdout)
        self.assertIn("Basic blocks and CFG successors", result.stderr)
        self.assertIn("TAC instructions:", result.stderr)

if __name__ == "__main__":
    unittest.main()
