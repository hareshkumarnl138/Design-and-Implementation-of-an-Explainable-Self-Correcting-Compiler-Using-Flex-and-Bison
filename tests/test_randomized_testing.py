import shutil
import unittest
from compiler.randomized_testing import (
    generate_advanced_programs, generate_programs, run_randomized_differential,
)
from compiler_pipeline import DEFAULT_COMPILER

NATIVE_COMPILER = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

class RandomizedGeneratorTests(unittest.TestCase):
    def test_same_seed_generates_identical_programs(self):
        self.assertEqual(generate_programs(7351, 12), generate_programs(7351, 12))
        self.assertEqual(len(generate_programs(7351, 12)), 12)

    def test_generator_covers_for_while_and_do_while(self):
        sources = "\n".join(p.source for p in generate_programs(7351, 9))
        self.assertIn("for (int i", sources)
        self.assertIn("while (i < limit)", sources)
        self.assertIn("do {", sources)

    def test_generator_keeps_divisors_and_loop_bounds_safe(self):
        for program in generate_programs(20261205, 30):
            self.assertRegex(program.source, r"int limit = [1-5];")
            self.assertNotRegex(program.source, r"/\s*0\b")
            self.assertIn("return value % 100;", program.source)

    def test_advanced_generator_is_reproducible_and_covers_profiles(self):
        first = generate_advanced_programs(8128, 12)
        self.assertEqual(first, generate_advanced_programs(8128, 12))
        self.assertEqual({p.profile for p in first}, {
            "nested_control", "integer_boundaries", "function_calls", "branch_expressions"
        })

    def test_advanced_profiles_contain_expected_constructs(self):
        by_profile = {p.profile: p.source for p in generate_advanced_programs(99, 4)}
        self.assertIn("while (j <", by_profile["nested_control"])
        self.assertIn("int combine(", by_profile["function_calls"])
        self.assertIn("2147483647", by_profile["integer_boundaries"])
        self.assertIn("if (value > 20)", by_profile["branch_expressions"])

    def test_advanced_generator_avoids_zero_divisors_and_unbounded_loops(self):
        for p in generate_advanced_programs(20261205, 40):
            self.assertNotRegex(p.source, r"/\s*0\b")
            self.assertNotIn("while (1)", p.source)
            self.assertNotIn("for (;;)", p.source)

    def test_generator_rejects_invalid_case_counts(self):
        with self.assertRaises(ValueError):
            generate_advanced_programs(1, 0)
        with self.assertRaises(ValueError):
            generate_advanced_programs(1, 501)

@unittest.skipUnless(NATIVE_COMPILER, "GCC or Clang is required")
class RandomizedNativeDifferentialTests(unittest.TestCase):
    def test_seeded_programs_match_native_raw_and_optimized_tac(self):
        report = run_randomized_differential(
            seed=7351, count=6, source_compiler=DEFAULT_COMPILER,
            target_abi="lp64", native_compiler=NATIVE_COMPILER,
        )
        self.assertTrue(report.passed, "\n".join(
            f"case {c.index}: {c.reason}\n{c.source}" for c in report.cases if not c.passed
        ))
        self.assertEqual((report.passed_count, report.failed_count), (6, 0))

    def test_advanced_programs_match_native_raw_and_optimized_tac(self):
        report = run_randomized_differential(
            seed=8128, count=8, source_compiler=DEFAULT_COMPILER,
            target_abi="lp64", native_compiler=NATIVE_COMPILER, advanced=True,
        )
        self.assertTrue(report.passed, "\n".join(
            f"case {c.index} [{c.profile}]: {c.reason}\n{c.source}"
            for c in report.cases if not c.passed
        ))
        self.assertEqual((report.passed_count, report.failed_count), (8, 0))

if __name__ == "__main__":
    unittest.main()
