import unittest
from compiler.robustness import generate_mutations, generate_stress_inputs, recovery_input

class RobustnessGeneratorTests(unittest.TestCase):
    def test_stress_generation_is_deterministic(self):
        self.assertEqual(generate_stress_inputs(39039, 12),
                         generate_stress_inputs(39039, 12))

    def test_stress_generation_covers_all_input_shapes(self):
        categories = {case.category for case in generate_stress_inputs(39039, 12)}
        self.assertEqual(categories, {
            "nested_expression", "declaration_volume", "long_identifier", "function_volume"
        })

    def test_mutation_generation_is_deterministic(self):
        self.assertEqual(generate_mutations(39039, 16),
                         generate_mutations(39039, 16))

    def test_mutation_generation_has_valid_and_invalid_variants(self):
        cases = generate_mutations(39039, 16)
        self.assertTrue(any(not case.expected_success for case in cases))
        self.assertTrue(any(case.expected_success for case in cases))
        self.assertTrue(all(case.category.startswith("mutation:") for case in cases))

    def test_generators_reject_unbounded_case_counts(self):
        with self.assertRaises(ValueError):
            generate_stress_inputs(1, 0)
        with self.assertRaises(ValueError):
            generate_mutations(1, 501)

    def test_recovery_case_requires_multiple_diagnostics(self):
        case = recovery_input()
        self.assertFalse(case.expected_success)
        self.assertEqual(case.expected_diagnostics, 2)
        self.assertEqual(case.category, "parser_recovery")

if __name__ == "__main__":
    unittest.main()
