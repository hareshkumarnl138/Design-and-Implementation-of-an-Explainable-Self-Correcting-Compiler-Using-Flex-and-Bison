import unittest

from compiler.fault_injection import (
    classify_diagnostics, fault_detected, generate_fault_cases,
    valid_seed_program,
)


class FaultInjectionTests(unittest.TestCase):
    def test_seed_program_is_stable_and_has_one_main(self):
        source = valid_seed_program()
        self.assertEqual(source, valid_seed_program())
        self.assertEqual(source.count("int main(void)"), 1)
        self.assertIn("return counter;", source)

    def test_fault_cases_are_deterministic_and_unique(self):
        first = generate_fault_cases()
        second = generate_fault_cases()
        self.assertEqual(first, second)
        self.assertEqual(
            [case.name for case in first],
            ["missing_semicolon", "identifier_typo",
             "duplicate_declaration", "break_outside_loop"],
        )
        self.assertEqual(len({case.name for case in first}), len(first))

    def test_fault_cases_cover_syntax_and_semantic_categories(self):
        cases = generate_fault_cases()
        self.assertEqual(
            {case.category for case in cases}, {"syntax", "semantic"}
        )
        self.assertEqual(
            {case.expected_code for case in cases},
            {"SYN", "SEM001", "SEM002", "SEM009"},
        )

    def test_semantic_faults_without_safe_edits_are_manual_review(self):
        cases = {case.name: case for case in generate_fault_cases()}
        self.assertTrue(cases["missing_semicolon"].automatically_repairable)
        self.assertTrue(cases["identifier_typo"].automatically_repairable)
        self.assertFalse(cases["duplicate_declaration"].automatically_repairable)
        self.assertFalse(cases["break_outside_loop"].automatically_repairable)

    def test_diagnostic_codes_are_extracted_and_matched(self):
        stderr = (
            "-:2:5: error[SYN100]: syntax error\n"
            "-:3:5: error[SEM002]: undeclared identifier 'counte'\n"
        )
        self.assertEqual(
            classify_diagnostics(stderr), ["SEM002", "SYN100"]
        )
        cases = {case.name: case for case in generate_fault_cases()}
        self.assertTrue(fault_detected(cases["missing_semicolon"], stderr))
        self.assertTrue(fault_detected(cases["identifier_typo"], stderr))
        self.assertFalse(fault_detected(cases["duplicate_declaration"], stderr))


if __name__ == "__main__":
    unittest.main()
