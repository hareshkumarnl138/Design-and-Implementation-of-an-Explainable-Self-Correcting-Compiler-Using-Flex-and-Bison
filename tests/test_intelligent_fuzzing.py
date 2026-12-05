import unittest

from compiler.intelligent_fuzzing import (
    ast_kind_coverage, generate_grammar_programs, minimize_failing_source,
    select_novel_inputs,
)


class IntelligentFuzzingTests(unittest.TestCase):
    def test_grammar_generation_is_seeded_and_deterministic(self):
        self.assertEqual(generate_grammar_programs(31010, 12),
                         generate_grammar_programs(31010, 12))
        self.assertEqual(len(generate_grammar_programs(31010, 12)), 12)

    def test_generated_programs_contain_supported_c_constructs(self):
        programs = generate_grammar_programs(31010, 40)
        source = "\n".join(program.source for program in programs)
        self.assertIn("int main(void)", source)
        self.assertIn("if (", source)
        self.assertIn("while (", source)
        self.assertIn("do {", source)
        self.assertIn("for (", source)
        self.assertIn("return ", source)

    def test_generator_rejects_unbounded_case_counts(self):
        with self.assertRaises(ValueError):
            generate_grammar_programs(1, 0)
        with self.assertRaises(ValueError):
            generate_grammar_programs(1, 501)

    def test_ast_coverage_collects_nested_node_kinds(self):
        document = {
            "kind": "translation_unit",
            "children": [{"kind": "function", "children": [
                {"kind": "if", "children": [{"kind": "binary"}]}
            ]}],
        }
        self.assertEqual(ast_kind_coverage(document), {
            "translation_unit", "function", "if", "binary"
        })

    def test_feedback_selection_keeps_only_novel_features(self):
        programs = generate_grammar_programs(5, 3)
        selected, covered = select_novel_inputs(
            programs, [frozenset({"function"}), frozenset({"if"}),
                       frozenset({"function"})]
        )
        self.assertEqual([p.index for p in selected], [0, 1])
        self.assertEqual(covered, {"function", "if"})

    def test_minimizer_preserves_failure_predicate(self):
        source = "prefix\nBUG_MARKER\nsuffix\n"
        minimized = minimize_failing_source(
            source, lambda candidate: "BUG_MARKER" in candidate, max_attempts=80
        )
        self.assertIn("BUG_MARKER", minimized)
        self.assertLessEqual(len(minimized), len(source))


if __name__ == "__main__":
    unittest.main()
