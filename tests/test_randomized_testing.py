import shutil
import unittest

from compiler.randomized_testing import generate_programs, run_randomized_differential
from compiler_pipeline import DEFAULT_COMPILER


NATIVE_COMPILER = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


class RandomizedGeneratorTests(unittest.TestCase):
    def test_same_seed_generates_identical_programs(self):
        first = generate_programs(seed=7351, count=12)
        second = generate_programs(seed=7351, count=12)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 12)

    def test_generator_covers_for_while_and_do_while(self):
        programs = generate_programs(seed=7351, count=9)
        sources = "\n".join(program.source for program in programs)
        self.assertIn("for (int i", sources)
        self.assertIn("while (i < limit)", sources)
        self.assertIn("do {", sources)

    def test_generator_keeps_divisors_and_loop_bounds_safe(self):
        programs = generate_programs(seed=20261205, count=30)
        for program in programs:
            self.assertRegex(program.source, r"int limit = [1-5];")
            self.assertNotRegex(program.source, r"/\\s*0\\b")
            self.assertIn("return value % 100;", program.source)


@unittest.skipUnless(NATIVE_COMPILER, "GCC or Clang is required for randomized native validation")
class RandomizedNativeDifferentialTests(unittest.TestCase):
    def test_seeded_programs_match_native_raw_and_optimized_tac(self):
        report = run_randomized_differential(
            seed=7351,
            count=6,
            source_compiler=DEFAULT_COMPILER,
            target_abi="lp64",
            native_compiler=NATIVE_COMPILER,
        )
        self.assertTrue(
            report.passed,
            "\n".join(
                f"case {case.index}: {case.reason}\n{case.source}"
                for case in report.cases if not case.passed
            ),
        )
        self.assertEqual(report.passed_count, 6)
        self.assertEqual(report.failed_count, 0)


if __name__ == "__main__":
    unittest.main()
