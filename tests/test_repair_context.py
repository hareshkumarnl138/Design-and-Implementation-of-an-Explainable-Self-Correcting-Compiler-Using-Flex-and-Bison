import unittest

from backend.app import app
from diagnosis.repair_context import (
    context_candidate_names, explain_repair, visible_declarations,
)
from diagnosis.repair_ranking import generate_repair_candidates


class ContextAwareRepairTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_only_visible_declarations_are_candidates(self):
        source = (
            "int main(void) {\n"
            "  int total = 7;\n"
            "  return totla;\n"
            "}\n"
        )
        self.assertEqual(context_candidate_names(source, 3, 10, "totla"), ["total"])

    def test_out_of_scope_declaration_is_not_a_candidate(self):
        source = (
            "int main(void) {\n"
            "  { int total = 7; }\n"
            "  return totla;\n"
            "}\n"
        )
        self.assertEqual(context_candidate_names(source, 3, 10, "totla"), [])
        candidates = generate_repair_candidates(source)
        self.assertFalse(any("FIX003" in item.rule for item in candidates))

    def test_shadowed_name_resolves_to_nearest_scope(self):
        source = (
            "int main(void) {\n"
            "  int value = 1;\n"
            "  {\n"
            "    int value = 2;\n"
            "    return valye;\n"
            "  }\n"
            "}\n"
        )
        visible = visible_declarations(source, 5, 12)
        values = [item for item in visible if item.name == "value"]
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0].scope_depth, 2)
        self.assertEqual(context_candidate_names(source, 5, 12, "valye"), ["value"])

    def test_comment_and_string_braces_do_not_change_scope(self):
        source = (
            'int main(void) {\n'
            '  int total = 1;\n'
            '  // } fake block close\n'
            '  char *text = "{ not a scope }";\n'
            '  return totla;\n'
            '}\n'
        )
        self.assertEqual(context_candidate_names(source, 5, 10, "totla"), ["total"])

    def test_explanation_includes_diff_and_does_not_claim_semantic_proof(self):
        result = explain_repair(
            "int main(void) { return totla; }",
            "int main(void) { return total; }",
            rule="FIX003", explanation="Use visible declaration total.",
            compiler_validated=True, tac_generated=True, confidence_score=0.91,
        )
        self.assertIn("-int main", result["unified_diff"])
        self.assertEqual(result["semantic_preservation"]["status"], "not_proven")
        self.assertEqual(result["confidence_kind"], "heuristic_score_not_probability")

    def test_explain_api_returns_candidate_audit_records(self):
        source = "int main(void) { int total = 1; return totla; }"
        response = self.client.post("/api/repair/explain", json={"source": source})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["candidate_explanations"])
        self.assertIn("unified_diff", data["candidate_explanations"][0])
        self.assertFalse("semantic preservation is not claimed" in data["audit_note"])


if __name__ == "__main__":
    unittest.main()
