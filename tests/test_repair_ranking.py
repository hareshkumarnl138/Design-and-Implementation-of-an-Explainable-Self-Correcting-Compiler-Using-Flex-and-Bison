import unittest

from backend.app import app
from diagnosis.repair_ranking import (
    CONFIDENCE_THRESHOLD, MINIMUM_RANKING_MARGIN,
    generate_repair_candidates, validate_and_rank_candidates,
)


class RepairRankingTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_generates_candidate_for_missing_semicolon(self):
        source = "int main(void) {\n int total = 1\n return total;\n}\n"
        candidates = generate_repair_candidates(source)
        self.assertTrue(candidates)
        self.assertTrue(any("FIX001" in item.rule for item in candidates))
        self.assertTrue(any("int total = 1;" in item.source for item in candidates))

    def test_generates_multiple_candidates_for_ambiguous_identifier(self):
        source = (
            "int main(void) {\n"
            " int cat = 1;\n"
            " int car = 2;\n"
            " return cap;\n"
            "}\n"
        )
        candidates = generate_repair_candidates(source)
        self.assertGreaterEqual(len(candidates), 2)
        self.assertEqual(
            {item.source.split("return ", 1)[1].split(";", 1)[0]
             for item in candidates}, {"cat", "car"}
        )

    def test_candidate_ids_are_deterministic(self):
        source = "int main(void) { int total = 1; return totla; }"
        first = generate_repair_candidates(source)
        second = generate_repair_candidates(source)
        self.assertEqual(
            [item.candidate_id for item in first],
            [item.candidate_id for item in second],
        )

    def test_candidate_limit_is_enforced(self):
        with self.assertRaises(ValueError):
            generate_repair_candidates("int main(void) { return 0; }", 0)

    def test_unique_valid_repair_can_clear_confidence_threshold(self):
        source = "int main(void) { int total = 1; return totla; }"
        result = validate_and_rank_candidates(source)
        self.assertEqual(result["eligible_count"], 1)
        self.assertTrue(result["safe_to_apply"])
        self.assertGreaterEqual(
            result["candidates"][0]["confidence_score"], CONFIDENCE_THRESHOLD
        )
        self.assertEqual(result["recommended_source"],
                         "int main(void) { int total = 1; return total; }")

    def test_ambiguous_equal_candidates_require_manual_selection(self):
        source = (
            "int main(void) {\n"
            " int cat = 1;\n"
            " int car = 2;\n"
            " return cap;\n"
            "}\n"
        )
        result = validate_and_rank_candidates(source)
        self.assertEqual(result["eligible_count"], 2)
        self.assertFalse(result["safe_to_apply"])
        self.assertEqual(result["recommended_source"], source)
        self.assertLess(result["ranking_margin"], MINIMUM_RANKING_MARGIN)

    def test_api_returns_ranked_candidates_without_mutating_original(self):
        source = "int main(void) { int total = 1; return totla; }"
        response = self.client.post("/api/repair/ranked", json={"source": source})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["source"], source)
        self.assertTrue(data["candidates"])
        self.assertIn("confidence_threshold", data)
        self.assertIn("selected_candidate_id", data)

    def test_api_keeps_ambiguous_repair_unselected(self):
        source = (
            "int main(void) {\n"
            " int cat = 1;\n"
            " int car = 2;\n"
            " return cap;\n"
            "}\n"
        )
        response = self.client.post("/api/repair/ranked", json={"source": source})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertFalse(data["safe_to_apply"])
        self.assertEqual(data["recommended_source"], source)


if __name__ == "__main__":
    unittest.main()
