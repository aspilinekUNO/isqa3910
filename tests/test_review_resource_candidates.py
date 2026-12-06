import tempfile
import unittest
from datetime import date
from pathlib import Path

from review_resource_candidates import (
    DuplicateApprovalError,
    assess_candidate_priority,
    content_supported_unmapped_paths,
    duplicate_approval_conflicts,
    filter_and_sort_candidates,
    is_privacy_flagged,
    load_review_state,
    prioritize_candidates,
    resolve_unmapped_tree_topic,
    save_review_state,
    summarize,
    validate_candidate_suggestions,
    validate_approval,
    validate_topics,
    validate_tree_paths,
    write_review_reports,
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

    def test_image_document_remains_blocked_until_separate_privacy_review(self):
        image_candidate = dict(self.candidate, document_type="md_images")
        self.assertTrue(is_privacy_flagged(image_candidate))
        with self.assertRaisesRegex(ValueError, "Privacy-flagged"):
            validate_approval(
                image_candidate,
                ["Students"],
                self.paths,
                self.paths,
                "mapped",
                {},
                [],
            )


class ReviewPrioritizationTests(unittest.TestCase):
    def setUp(self):
        self.reference_date = date(2026, 12, 5)
        self.unmapped_path = (
            "Students & Student Services > Attendance & Conduct > Attendance reporting"
        )
        self.unmapped_topics = {
            self.unmapped_path: {
                "label": "Attendance reporting",
                "resource_ids": [],
                "coverage": "needs_source_mapping",
            }
        }

    def candidate(self, candidate_id, **overrides):
        candidate = {
            "candidate_id": candidate_id,
            "candidate_types": ["forms"],
            "title": "Attendance Reporting Form",
            "source_url": "https://drive.google.com/file/d/example",
            "document_type": "md_drive",
            "evidence_excerpt": (
                "Use the attendance reporting form to submit daily attendance information."
            ),
            "suggested_topics": ["Attendance"],
            "suggested_tree_paths": [self.unmapped_path],
            "review_flags": [],
        }
        candidate.update(overrides)
        return candidate

    def test_specific_resource_and_content_supported_tree_gap_rank_high(self):
        candidate = self.candidate("CAND-FORM")
        assessment = assess_candidate_priority(
            candidate,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertEqual(assessment["tier"], "P1")
        self.assertEqual(assessment["unmapped_tree_paths"], [self.unmapped_path])

    def test_title_suggestion_without_document_evidence_does_not_fill_tree_gap(self):
        candidate = self.candidate(
            "CAND-WEAK",
            evidence_excerpt="Attendance is taken daily; visit the district resources page.",
        )
        supported = content_supported_unmapped_paths(candidate, self.unmapped_topics)
        assessment = assess_candidate_priority(
            candidate,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertEqual(supported, [])
        self.assertEqual(assessment["unmapped_tree_paths"], [])
        self.assertEqual(assessment["suggested_unmapped_tree_paths"], [self.unmapped_path])

    def test_unmapped_topic_filter_includes_suggestions_without_gap_bonus(self):
        suggested = self.candidate(
            "CAND-SUGGESTED",
            evidence_excerpt="Attendance is taken daily; visit the district resources page.",
        )
        without_suggestion = dict(
            suggested,
            candidate_id="CAND-NO-SUGGESTION",
            suggested_tree_paths=[],
        )
        priorities = prioritize_candidates(
            [suggested, without_suggestion],
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        selected = filter_and_sort_candidates(
            [suggested, without_suggestion],
            priorities,
            unmapped_tree_topic=self.unmapped_path,
        )
        self.assertEqual([item["candidate_id"] for item in selected], ["CAND-SUGGESTED"])
        self.assertEqual(
            priorities["CAND-SUGGESTED"]["score"],
            priorities["CAND-NO-SUGGESTION"]["score"] + 8,
        )

    def test_hub_and_outdated_resources_are_deprioritized(self):
        specific = self.candidate("CAND-SPECIFIC")
        hub = self.candidate(
            "CAND-HUB",
            candidate_types=["department_resources"],
            title="Attendance Resources Hub",
            source_url="https://www.mpsomaha.org/attendance-resources",
            suggested_tree_paths=[],
            evidence_excerpt="Find attendance resources and information for district families.",
        )
        outdated = self.candidate(
            "CAND-OLD",
            title="Attendance Reporting Form 2020-2021",
            review_flags=["dated_resource_may_be_outdated; verify_current_status"],
        )
        specific_assessment = assess_candidate_priority(
            specific, [], self.unmapped_topics, self.reference_date
        )
        hub_assessment = assess_candidate_priority(
            hub, [], self.unmapped_topics, self.reference_date
        )
        outdated_assessment = assess_candidate_priority(
            outdated, [], self.unmapped_topics, self.reference_date
        )
        self.assertGreater(specific_assessment["score"], hub_assessment["score"])
        self.assertTrue(outdated_assessment["outdated"])
        self.assertEqual(outdated_assessment["score"], specific_assessment["score"] - 20)

    def test_catalog_url_overlap_is_reported_and_penalized(self):
        candidate = self.candidate("CAND-DUP")
        catalog = [
            {
                "id": "CAT-1",
                "title": "Existing resource",
                "url": candidate["source_url"],
                "link_type": "direct_destination",
            }
        ]
        assessment = assess_candidate_priority(
            candidate,
            catalog,
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertTrue(assessment["catalog_overlap_reasons"])
        self.assertIn("overlaps existing catalog resource (-14)", assessment["reasons"])

    def test_board_policy_path_is_not_mistaken_for_a_staff_tool(self):
        board_policy = self.candidate(
            "CAND-POLICY",
            candidate_types=["policies", "staff_tools"],
            title="Payroll Deductions 403(b)",
            source_url="https://www.mpsomaha.org/board/policies/payroll-deductions",
            suggested_tree_paths=[],
        )
        assessment = assess_candidate_priority(
            board_policy,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertIn(
            "policy-like document (-4; policy collections are deprioritized)",
            assessment["reasons"],
        )

    def test_numbered_policy_like_google_document_is_not_a_staff_tool(self):
        policy_document = self.candidate(
            "CAND-NUMBERED-POLICY",
            candidate_types=["staff_tools"],
            title="4405.3 Payroll Deductions 403(b)",
            evidence_excerpt="Employees desiring to participate shall follow these requirements.",
            suggested_tree_paths=[],
        )
        assessment = assess_candidate_priority(
            policy_document,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertIn(
            "policy-like document (-4; policy collections are deprioritized)",
            assessment["reasons"],
        )
        self.assertNotIn("specific type staff_tools (+12)", assessment["reasons"])

    def test_priority_sorting_and_filters(self):
        high = self.candidate("CAND-A")
        manual = self.candidate(
            "CAND-B",
            candidate_types=["policies"],
            title="District Policy",
            source_url="https://www.mpsomaha.org/policy",
            evidence_excerpt="District policy information is available from the resource page.",
            suggested_topics=[],
            suggested_tree_paths=[],
            review_flags=["broad_topic_uncertain", "tree_placement_uncertain"],
        )
        candidates = [manual, high]
        priorities = prioritize_candidates(
            candidates,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        self.assertEqual(
            [item["candidate_id"] for item in filter_and_sort_candidates(candidates, priorities)],
            ["CAND-A", "CAND-B"],
        )
        self.assertEqual(
            [item["candidate_id"] for item in filter_and_sort_candidates(
                candidates, priorities, topic="Attendance"
            )],
            ["CAND-A"],
        )
        self.assertEqual(
            [item["candidate_id"] for item in filter_and_sort_candidates(
                candidates, priorities, unmapped_tree_topic=self.unmapped_path
            )],
            ["CAND-A"],
        )
        self.assertEqual(
            [item["candidate_id"] for item in filter_and_sort_candidates(
                candidates, priorities, resource_type="policies"
            )],
            ["CAND-B"],
        )
        self.assertEqual(
            [item["candidate_id"] for item in filter_and_sort_candidates(
                candidates, priorities, manual_classification=True
            )],
            ["CAND-B"],
        )
        self.assertEqual(
            resolve_unmapped_tree_topic("Attendance reporting", self.unmapped_topics),
            self.unmapped_path,
        )

    def test_report_generation_preserves_decisions_and_withholds_privacy_details(self):
        safe = self.candidate("CAND-SAFE")
        private = self.candidate(
            "CAND-PRIVATE",
            title="PRIVATE IMAGE SUBJECT",
            document_type="md_images",
            evidence_excerpt="Private image description must not be reported.",
        )
        candidates = [safe, private]
        priorities = prioritize_candidates(
            candidates,
            [],
            self.unmapped_topics,
            self.reference_date,
        )
        state = {
            "schema_version": "1.0",
            "decisions": {
                "CAND-SAFE": {
                    "status": "approved",
                    "candidate_id": "CAND-SAFE",
                    "source_provenance": {"source_url": safe["source_url"]},
                }
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            decision_path = root / "review_decisions.json"
            save_review_state(decision_path, state)
            before = decision_path.read_bytes()
            write_review_reports(
                candidates,
                priorities,
                self.reference_date,
                output_dir=root,
            )
            after = decision_path.read_bytes()
            priority_report = (root / "review_priority_report.md").read_text(
                encoding="utf-8"
            )
            questionable_report = (
                root / "review_questionable_candidates.md"
            ).read_text(encoding="utf-8")
        self.assertEqual(before, after)
        self.assertNotIn("PRIVATE IMAGE SUBJECT", priority_report)
        self.assertNotIn("PRIVATE IMAGE SUBJECT", questionable_report)
        self.assertIn("CAND-PRIVATE", questionable_report)
        self.assertIn("separate privacy-review process", questionable_report)


if __name__ == "__main__":
    unittest.main()
