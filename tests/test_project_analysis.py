import unittest

from backend.app import app
from diagnosis.project_analysis import (
    analyze_project, analyze_and_repair_project,
    generate_project_repair_candidates,
)


PROJECT = {
    "src/main.c": (
        '#include "math.h"\n'
        "int main(void) { return ad(4, 5); }\n"
    ),
    "src/math.c": (
        '#include "math.h"\n'
        "int add(int left, int right) { return left + right; }\n"
    ),
    "src/math.h": (
        '#include "math.h"\n'
        "int add(int left, int right);\n"
    ),
}


class ProjectAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_resolves_cross_file_function_calls_and_dependencies(self):
        report = analyze_project(PROJECT)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["files_received"], 3)
        self.assertEqual(report["translation_units_analyzed"], 2)
        self.assertEqual(report["function_count"], 2)
        self.assertEqual(len(report["dependency_edges"]), 0)  # typo is unresolved
        self.assertEqual(report["include_edges"][0]["to"], "src/math.h")
        self.assertEqual(report["calls"][0]["name"], "ad")

    def test_resolved_cross_file_call_creates_dependency_edge(self):
        files = {
            "main.c": "int main(void) { return add(1, 2); }",
            "math.c": "int add(int a, int b) { return a + b; }",
        }
        report = analyze_project(files)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(len(report["dependency_edges"]), 1)
        self.assertIn("math.c:add", report["dependency_edges"][0]["to"])
        self.assertEqual(report["callers_by_function"]["add"], ["main.c:main"])

    def test_unique_same_arity_function_typo_produces_project_repair(self):
        candidates = generate_project_repair_candidates(PROJECT)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["original"], "ad")
        self.assertEqual(candidates[0]["replacement"], "add")
        self.assertIn("return add(4, 5);", candidates[0]["source"])

    def test_project_repair_is_reanalyzed_without_mutating_original(self):
        original = dict(PROJECT)
        result = analyze_and_repair_project(PROJECT)
        self.assertEqual(result["eligible_repair_count"], 1)
        proposal = result["repair_candidates"][0]
        self.assertTrue(proposal["verification"]["eligible"])
        self.assertTrue(proposal["verification"]["target_call_resolved"])
        self.assertFalse(result["automatic_changes_applied"])
        self.assertEqual(PROJECT, original)
        self.assertIn("return ad(4, 5);", PROJECT["src/main.c"])

    def test_cross_file_argument_count_mismatch_is_reported(self):
        files = {
            "main.c": "int main(void) { return combine(1); }",
            "math.c": "int combine(int a, int b) { return a + b; }",
        }
        report = analyze_project(files)
        issue_codes = [item["code"] for item in report["issues"]]
        self.assertIn("PRJ002", issue_codes)

    def test_duplicate_function_definitions_across_files_are_reported(self):
        files = {
            "one.c": "int shared(void) { return 1; }",
            "two.c": "int shared(void) { return 2; }",
        }
        report = analyze_project(files)
        self.assertIn("PRJ001", [item["code"] for item in report["issues"]])

    def test_include_cycles_are_detected(self):
        files = {
            "main.c": '#include "a.h"\nint main(void) { return 0; }',
            "a.h": '#include "b.h"\n',
            "b.h": '#include "a.h"\n',
        }
        report = analyze_project(files)
        self.assertEqual(len(report["include_cycles"]), 1)

    def test_api_project_analyze_and_repair(self):
        analyzed = self.client.post("/api/project/analyze", json={"files": PROJECT})
        self.assertEqual(analyzed.status_code, 200)
        self.assertEqual(analyzed.get_json()["translation_units_analyzed"], 2)
        repaired = self.client.post("/api/project/repair", json={"files": PROJECT})
        self.assertEqual(repaired.status_code, 200)
        self.assertEqual(repaired.get_json()["eligible_repair_count"], 1)

    def test_rejects_unsafe_paths_and_non_source_files(self):
        with self.assertRaises(ValueError):
            analyze_project({"../escape.c": "int main(void) { return 0; }"})
        with self.assertRaises(ValueError):
            analyze_project({"main.cpp": "int main() { return 0; }"})


if __name__ == "__main__":
    unittest.main()
