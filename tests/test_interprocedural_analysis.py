import unittest

from backend.app import app
from diagnosis.interprocedural_analysis import (
    analyze_interprocedural_project,
    analyze_and_repair_interprocedural_project,
)


PROJECT = {
    "src/state.c": """
int balance = 0;
int read_balance(void) { return balance; }
void write_balance(void) { balance = 7; }
int relay(void) { write_balance(); return read_balance(); }
int main(void) { return relay(); }
""",
}


class InterproceduralAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_indexes_global_symbol_and_direct_effects(self):
        report = analyze_interprocedural_project(PROJECT)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["global_count"], 1)
        self.assertIn("balance", report["global_readers"])
        self.assertIn("balance", report["global_writers"])
        self.assertTrue(any(
            "read_balance" in key for key in report["global_readers"]["balance"]
        ))
        self.assertTrue(any(
            "write_balance" in key for key in report["global_writers"]["balance"]
        ))

    def test_fixed_point_propagates_effects_through_callers(self):
        report = analyze_interprocedural_project(PROJECT)
        relay = report["functions"]["src/state.c:relay"]
        main = report["functions"]["src/state.c:main"]
        self.assertIn("balance", relay["transitive_global_reads"])
        self.assertIn("balance", relay["transitive_global_writes"])
        self.assertIn("balance", main["transitive_global_reads"])
        self.assertIn("balance", main["transitive_global_writes"])
        self.assertTrue(report["summary_fixed_point_reached"])

    def test_global_write_to_read_dependency_is_reported(self):
        report = analyze_interprocedural_project(PROJECT)
        self.assertTrue(any(
            edge["global"] == "balance"
            and "write_balance" in edge["from_function"]
            and "read_balance" in edge["to_function"]
            for edge in report["global_dependency_edges"]
        ))

    def test_api_exposes_interprocedural_analysis_and_repair(self):
        analyzed = self.client.post("/api/project/dataflow", json={"files": PROJECT})
        self.assertEqual(analyzed.status_code, 200)
        self.assertEqual(analyzed.get_json()["global_count"], 1)
        repaired = self.client.post(
            "/api/project/repair/interprocedural", json={"files": PROJECT}
        )
        self.assertEqual(repaired.status_code, 200)
        self.assertFalse(repaired.get_json()["automatic_changes_applied"])

    def test_multiple_global_definitions_are_flagged_for_review(self):
        files = {
            "a.c": "int shared = 1; int read_a(void) { return shared; }",
            "b.c": "int shared = 2; int read_b(void) { return shared; }",
        }
        report = analyze_interprocedural_project(files)
        self.assertIn("IPR001", [item["code"] for item in report["issues"]])

    def test_project_repair_never_mutates_input_files(self):
        original = dict(PROJECT)
        result = analyze_and_repair_interprocedural_project(PROJECT)
        self.assertEqual(PROJECT, original)
        self.assertFalse(result["automatic_changes_applied"])


if __name__ == "__main__":
    unittest.main()
