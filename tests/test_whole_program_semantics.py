import unittest

from backend.app import app
from diagnosis.whole_program_semantics import analyze_whole_program_semantics

PROJECT = {
    "src/state.c": """
int state = 0;
int read_state(void) { return state; }
void update_state(void) { state = state + 1; }
int relay(void) { update_state(); return read_state(); }
int pure_add(int a, int b) { return a + b; }
int main(void) { if (state > 0) { update_state(); } return relay(); }
"""
}


class WholeProgramSemanticsTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_propagates_global_effects_through_call_graph(self):
        report = analyze_whole_program_semantics(PROJECT)
        self.assertTrue(report["ok"])
        main = report["functions"]["src/state.c:main"]
        self.assertIn("state", main["may_read_globals"])
        self.assertIn("state", main["may_write_globals"])

    def test_classifies_global_side_effects(self):
        report = analyze_whole_program_semantics(PROJECT)
        self.assertEqual(
            report["functions"]["src/state.c:update_state"]["side_effect_class"],
            "writes_global_state",
        )
        self.assertEqual(
            report["functions"]["src/state.c:read_state"]["side_effect_class"],
            "reads_global_state",
        )

    def test_control_flow_counts_branches(self):
        report = analyze_whole_program_semantics(PROJECT)
        self.assertGreaterEqual(
            report["functions"]["src/state.c:main"]["control_flow"]["branch_count"], 1
        )

    def test_recursive_components_are_reported(self):
        files = {"rec.c": "int recurse(int n) { if (n) return recurse(n-1); return 0; }"}
        report = analyze_whole_program_semantics(files)
        self.assertTrue(any(any("recurse" in key for key in group)
                            for group in report["recursive_components"]))

    def test_pure_function_optimization_is_advisory(self):
        report = analyze_whole_program_semantics(PROJECT)
        self.assertTrue(any(
            item["function"] == "src/state.c:pure_add"
            and item["opportunity"] == "pure_function_optimization_candidate"
            for item in report["optimization_recommendations"]
        ))
        self.assertFalse(report["optimization_applied"])

    def test_api_endpoint(self):
        response = self.client.post("/api/project/semantics", json={"files": PROJECT})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["optimization_applied"])

    def test_original_sources_are_not_modified(self):
        before = dict(PROJECT)
        analyze_whole_program_semantics(PROJECT)
        self.assertEqual(PROJECT, before)


if __name__ == "__main__":
    unittest.main()
