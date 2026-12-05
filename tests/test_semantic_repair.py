import unittest

from backend.app import app
from diagnosis.semantic_repair import (
    generate_semantic_candidates, rank_semantic_candidate,
    verify_regression_contract,
)


SOURCE = (
    "int main(int input) {\n"
    "    int result;\n"
    "    if (input > 0) {\n"
    "        result = input;\n"
    "    }\n"
    '    printf("%d\\n", result);\n'
    "    return 0;\n"
    "}\n"
)

REGRESSION_CASES = [
    {"args": [-1], "expected_stdout": "0\n", "expected_exit_code": 0},
    {"args": [0], "expected_stdout": "0\n", "expected_exit_code": 0},
    {"args": [3], "expected_stdout": "3\n", "expected_exit_code": 0},
]


class SemanticRepairTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_cfg_uninitialized_read_generates_initializer_candidate(self):
        candidates = generate_semantic_candidates(SOURCE)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].variable, "result")
        self.assertEqual(candidates[0].rule, "SEM-FIX-INIT")
        self.assertIn("int result = 0;", candidates[0].source)
        self.assertIn("requires_explicit_regression_contract", candidates[0].semantic_risk)

    def test_no_candidate_when_source_has_no_cfg_uninitialized_read(self):
        source = "int main(void) { int result = 2; return result; }"
        self.assertEqual(generate_semantic_candidates(source), [])

    def test_semantic_candidate_is_not_eligible_without_regression_contract(self):
        candidate = generate_semantic_candidates(SOURCE)[0]
        ranked = rank_semantic_candidate(candidate, None)
        self.assertTrue(ranked["compiler_validated"])
        self.assertFalse(ranked["eligible"])
        self.assertFalse(ranked["regression_verified"])

    def test_regression_contract_checks_native_raw_and_optimized_tac(self):
        candidate = generate_semantic_candidates(SOURCE)[0]
        report = verify_regression_contract(candidate.source, REGRESSION_CASES)
        self.assertTrue(report["verified"], report)
        self.assertEqual(report["passed"], 3)
        self.assertFalse(report["semantic_equivalence_to_original_claimed"])

    def test_api_requires_explicit_regression_contract(self):
        response = self.client.post("/api/repair/semantic", json={"source": SOURCE})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.get_json()["source_preserved"])

    def test_api_selects_only_regression_verified_candidate(self):
        response = self.client.post(
            "/api/repair/semantic",
            json={"source": SOURCE, "regression_cases": REGRESSION_CASES},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["safe_to_apply"])
        self.assertEqual(data["eligible_count"], 1)
        self.assertEqual(data["selected_candidate_id"], data["candidates"][0]["candidate_id"])
        self.assertIn("int result = 0;", data["recommended_source"])
        self.assertFalse(data["semantic_equivalence_to_original_claimed"])


if __name__ == "__main__":
    unittest.main()
