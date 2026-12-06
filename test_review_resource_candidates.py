import tempfile
import unittest
from pathlib import Path

from review_resource_candidates import (
    DuplicateApprovalError,
    duplicate_approval_conflicts,
    is_privacy_flagged,
    load_review_state,
    save_review_state,
    summarize,
    validate_candidate_suggestions,
    validate_approval,
    validate_topics,
    validate_tree_paths,
)


class ReviewPersistenceTests(unittest.TestCase):
    def test_decisions_round_trip_without_losing_provenance(self):
        state = {
            "schema_version": "1.0",
            "decisions": {
                "CAND-001": {
                    "status": "approved",
                    "candidate_id": "CAND-001",
                    "source_provenance": {
                        "title": "School Handbook",
                        "source_url": "https://example.test/handbook",
                        "source_partition": "school-a",
                        "document_type": "md_pdf",
                        "local_document_path": "contexts/school-a/handbook.md",
                    },
                    "topics": ["Students"],
                    "tree_paths": ["Policies > Forms > Handbooks"],
                }
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review_decisions.json"
            save_review_state(path, state)
            restored = load_review_state(path)
        self.assertEqual(restored, state)


class ReviewValidationTests(unittest.TestCase):
    def setUp(self):
        self.candidate = {
            "candidate_id": "CAND-001",
            "title": "School Handbook",
            "source_url": "https://example.test/handbook",
            "source_partition": "school-a",
            "document_type": "md_pdf",
            "local_document_path": "contexts/school-a/handbook.md",
            "review_flags": [],
        }
        self.paths = ["Policies > Forms > Handbooks"]

    def test_invalid_topics_and_general_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_topics(["General"])
        with self.assertRaises(ValueError):
            validate_topics(["Students", "Unknown"])
        self.assertEqual(validate_topics(["Students", "Families"]), ["Students", "Families"])

    def test_tree_paths_must_exist_in_the_information_tree(self):
        self.assertEqual(
            validate_tree_paths(self.paths, self.paths),
            self.paths,
        )
        with self.assertRaises(ValueError):
            validate_tree_paths(["Policies > New Branch > New Topic"], self.paths)

    def test_candidate_suggestions_are_validated_before_display(self):
        candidate = {
            "suggested_topics": ["General"],
            "suggested_tree_paths": ["Policies > Invented > Branch"],
        }
        with self.assertRaises(ValueError):
            validate_candidate_suggestions([candidate], self.paths)

    def test_approval_without_tree_path_requires_mapping_status(self):
        with self.assertRaises(ValueError):
            validate_approval(
                self.candidate,
                ["Students"],
                [],
                self.paths,
                "",
                {},
                [],
            )
        validate_approval(
            self.candidate,
            ["Students"],
            [],
            self.paths,
            "needs_source_mapping",
            {},
            [],
        )

    def test_duplicate_url_requires_distinct_confirmation(self):
        catalog = [
            {
                "id": "CAT-1",
                "title": "Existing handbook",
                "url": "https://EXAMPLE.test/handbook/",
            }
        ]
        conflicts = duplicate_approval_conflicts(self.candidate, {}, catalog)
        self.assertEqual(len(conflicts["catalog_matches"]), 1)
        with self.assertRaises(DuplicateApprovalError):
            validate_approval(
                self.candidate,
                ["Students"],
                self.paths,
                self.paths,
                "mapped",
                {},
                catalog,
            )
        validate_approval(
            self.candidate,
            ["Students"],
            self.paths,
            self.paths,
            "mapped",
            {},
            catalog,
            confirm_distinct=True,
        )

    def test_same_candidate_cannot_be_approved_twice(self):
        decisions = {
            "CAND-001": {
                "status": "approved",
                "source_provenance": {"source_url": self.candidate["source_url"]},
            }
        }
        with self.assertRaises(DuplicateApprovalError):
            validate_approval(
                self.candidate,
                ["Students"],
                self.paths,
                self.paths,
                "mapped",
                decisions,
                [],
                confirm_distinct=True,
            )

    def test_prior_approval_with_same_url_requires_distinct_confirmation(self):
        decisions = {
            "CAND-OLD": {
                "status": "approved",
                "source_provenance": {
                    "title": "Another resource",
                    "source_url": "https://EXAMPLE.test/handbook/",
                },
            }
        }
        conflicts = duplicate_approval_conflicts(
            self.candidate,
            decisions,
            [],
        )
        self.assertEqual(len(conflicts["approved_url_matches"]), 1)
        with self.assertRaises(DuplicateApprovalError):
            validate_approval(
                self.candidate,
                ["Students"],
                self.paths,
                self.paths,
                "mapped",
                decisions,
                [],
            )
        validate_approval(
            self.candidate,
            ["Students"],
            self.paths,
            self.paths,
            "mapped",
            decisions,
            [],
            confirm_distinct=True,
        )

    def test_privacy_flagged_candidate_is_not_approvable_or_counted_as_pending(self):
        private_candidate = dict(self.candidate)
        private_candidate["review_flags"] = ["possible_student_photos"]
        self.assertTrue(is_privacy_flagged(private_candidate))
        with self.assertRaises(ValueError):
            validate_approval(
                private_candidate,
                ["Students"],
                self.paths,
                self.paths,
                "mapped",
                {},
                [],
            )
        counts = summarize([private_candidate], {})
        self.assertEqual(counts["privacy_blocked"], 1)
        self.assertEqual(counts["pending"], 0)


if __name__ == "__main__":
    unittest.main()
