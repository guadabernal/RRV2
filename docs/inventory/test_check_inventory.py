"""Offline checker regression tests. No private configuration or hardware."""
import copy
import json
from pathlib import Path
import unittest
from check_inventory import validate


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads(Path(__file__).with_name("recorded-fleet.json").read_text())

    def test_recorded_unknowns_are_explicit(self):
        errors, unknown = validate(self.record)
        self.assertEqual(errors, [])
        self.assertEqual(len(unknown), 8)

    def test_missing_field_and_unexpected_secret_field_fail(self):
        del self.record["robots"][0]["board"]
        self.record["robots"][1]["token"] = "do-not-print-me"
        errors, _ = validate(self.record)
        self.assertEqual(len(errors), 2)
        self.assertNotIn("do-not-print-me", str(errors))

    def test_unknown_without_reason_fails(self):
        del self.record["robots"][0]["calibration_revision"]["unknown_reason"]
        self.assertTrue(validate(self.record)[0])

    def test_duplicate_identity_fails(self):
        self.record["robots"][1]["identity"] = copy.deepcopy(self.record["robots"][0]["identity"])
        self.assertTrue(validate(self.record)[0])

    def test_bad_identity_and_blank_evidence_fail(self):
        self.record["robots"][0]["identity"]["value"] = "not-a-chip-id"
        self.record["robots"][1]["board"]["source"] = " "
        self.assertEqual(len(validate(self.record)[0]), 2)

    def test_malformed_shapes_do_not_crash(self):
        for malformed in (None, [], {}, {"schema_version": 1, "evidence": "recorded_only", "robots": [None]}):
            self.assertTrue(validate(malformed)[0])


if __name__ == "__main__":
    unittest.main()
