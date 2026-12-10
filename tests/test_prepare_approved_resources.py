import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tree_tools.build_resource_candidates import (
    clean_document_body,
    stable_candidate_id,
)
from tree_tools.prepare_approved_resources import (
    _reliable_link_type_inference,
    _source_supported_structural_description,
    classify_publication_flags,
    extract_description,
    extract_staff_intent,
    prepare_approved_resources,
    render_report,
)


class PrepareApprovedResourcesTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.snapshot_root = self.root / "snapshot"
        self.relative_path = "contexts/staff/employee-safety-handbook.md"
        self.source_path = self.snapshot_root / self.relative_path
        self.source_path.parent.mkdir(parents=True)
        self.tree_path = (
            "Staff & Employee Services > Human Resources > Benefits and insurance"
        )
        self.title = "Employee Safety Handbook"
        self.url = "https://docs.google.com/document/d/handbook-id/view"
        self.raw_source = (
            '---\nurl: "{}"\ntitle: "{}"\n'
            'subdomain: "staff"\ntype: drive_file\n---\n'
            "# Employee Safety Handbook\n\n"
            "Employees must complete the annual safety training before the first day of work. "
            "This handbook explains the steps and required forms.\n"
        ).format(self.url, self.title)
        self.source_path.write_text(self.raw_source, encoding="utf-8")
        body = clean_document_body(self.raw_source, self.title)
        self.candidate_id = stable_candidate_id(
            self.url,
            self.title,
            hashlib.sha256(body.encode("utf-8")).hexdigest(),
            reserved_ids=set(),
        )
        self.candidate = {
            "candidate_id": self.candidate_id,
            "candidate_types": ["handbooks"],
            "title": self.title,
            "source_url": self.url,
            "source_partition": "staff",
            "document_type": "md_drive",
            "local_document_path": self.relative_path,
            "evidence_excerpt": "Employees must complete the annual safety training.",
            "suggested_topics": ["Staff"],
            "suggested_tree_paths": [self.tree_path],
            "review_flags": [],
        }
        provenance = {
            key: self.candidate[key]
            for key in (
                "title",
                "source_url",
                "source_partition",
                "document_type",
                "local_document_path",
            )
        }
        self.decision = {
            "candidate_id": self.candidate_id,
            "status": "approved",
            "source_provenance": provenance,
            "topics": ["Staff"],
            "tree_paths": [self.tree_path],
            "tree_mapping_status": "mapped",
            "link_type": "direct destination",
            "link_type_source": "reviewer confirmed",
            "access_note": "Access was checked.",
            "access_uncertain": False,
            "outdated_warning": False,
            "distinct_resource_confirmed": False,
        }
        self.decisions_document = {
            "schema_version": "1.0",
            "decisions": {self.candidate_id: self.decision},
        }
        self.candidates_document = {"schema_version": "1.0", "candidates": [self.candidate]}
        self.catalog_document = {"schema_version": "2.0", "resources": []}
        self.tree_document = {
            "schema_version": "2.0",
            "categories": [
                {
                    "label": "Staff & Employee Services",
                    "children": [
                        {
                            "label": "Human Resources",
                            "topics": [
                                {
                                    "label": "Benefits and insurance",
                                    "resource_ids": [],
                                    "coverage": "needs_source_mapping",
                                }
                            ],
                        }
                    ],
                }
            ],
        }

    def prepare(
        self,
        decisions_document=None,
        candidates_document=None,
        catalog_document=None,
    ):
        return prepare_approved_resources(
            self.decisions_document
            if decisions_document is None
            else decisions_document,
            self.candidates_document
            if candidates_document is None
            else candidates_document,
            self.catalog_document
            if catalog_document is None
            else catalog_document,
            self.tree_document,
            self.snapshot_root,
        )

    def test_extracts_source_supported_metadata_and_marks_inferences(self):
        prepared = self.prepare()
        record = prepared["records"][0]

        self.assertEqual(
            record["description"],
            "Employees must complete the annual safety training before the first day of work.",
        )
        self.assertEqual(record["resource_type"], "Handbook")
        self.assertEqual(record["source_type"], "linked_external_document")
        self.assertEqual(record["link_type"], "direct_destination")
        self.assertEqual(record["topics"], ["Staff"])
        self.assertEqual(record["information_tree_paths"], [self.tree_path])
        self.assertEqual(
            record["metadata_provenance"]["description"]["status"],
            "source_supported_extract",
        )
        self.assertEqual(
            record["metadata_provenance"]["keywords"]["status"],
            "inferred_suggestion",
        )
        self.assertTrue(record["staff_intent"].startswith("Employees must complete"))
        self.assertEqual(record["preparation_status"], "ready")

    def test_missing_source_metadata_is_blank_and_flagged(self):
        raw_source = (
            '---\nurl: "{}"\ntitle: "Safety Calendar"\n---\n'
            "# Safety Calendar\n\n| Date | Event |\n| --- | --- |\n| 1 | Work |\n"
        ).format(self.url)
        self.source_path.write_text(raw_source, encoding="utf-8")
        body = clean_document_body(raw_source, "Safety Calendar")
        candidate = dict(self.candidate)
        candidate.update({
            "title": "Safety Calendar",
            "candidate_types": ["calendars"],
            "review_flags": [],
        })
        candidate["candidate_id"] = stable_candidate_id(
            self.url,
            candidate["title"],
            hashlib.sha256(body.encode("utf-8")).hexdigest(),
            reserved_ids=set(),
        )
        provenance = dict(self.decision["source_provenance"])
        provenance["title"] = candidate["title"]
        decision = dict(self.decision)
        decision.update({
            "candidate_id": candidate["candidate_id"],
            "source_provenance": provenance,
            "link_type": "uncertain link",
        })
        result = self.prepare(
            {"decisions": {candidate["candidate_id"]: decision}},
            {"candidates": [candidate]},
        )
        record = result["records"][0]

        self.assertEqual(record["description"], "")
        self.assertEqual(record["description_draft"], "Safety Calendar.")
        self.assertEqual(
            record["metadata_provenance"]["description_draft"]["status"],
            "source_title_draft",
        )
        self.assertIn("source_supported_description_missing", record["preparation_flags"])
        self.assertEqual(record["link_type"], "")
        self.assertIn(
            "catalog_link_type_missing_or_uncertain",
            record["preparation_flags"],
        )
        self.assertEqual(record["preparation_status"], "needs_review")
        report = render_report(result)
        self.assertIn("Preparation flag categories", report)
        self.assertIn("Deterministic drafts for reviewer confirmation", report)
        self.assertEqual(
            result["summary"]["hold_category_counts"][
                "privacy_duplicate_source_integrity"
            ],
            0,
        )

    def test_staff_intent_extracts_explicit_policy_actions(self):
        candidate = {"title": "Staff payroll policy"}
        cases = (
            "Each teacher shall register the certificate with the District.",
            "Employees may participate in payroll deductions for savings bonds.",
            "Employees shall pay their share through payroll deduction.",
            "Employees desiring to participate in the plan shall complete enrollment.",
        )
        for sentence in cases:
            with self.subTest(sentence=sentence):
                intent, status = extract_staff_intent(
                    candidate,
                    sentence,
                    ["Staff"],
                )
                self.assertEqual(intent, sentence)
                self.assertEqual(status, "source_supported_extract")

    def test_missing_review_fields_get_conservative_suggestions_only(self):
        decisions = copy.deepcopy(self.decisions_document)
        decision = decisions["decisions"][self.candidate_id]
        for field in (
            "link_type",
            "link_type_source",
            "access_uncertain",
            "access_note",
            "outdated_warning",
        ):
            decision.pop(field, None)
        original_decision = copy.deepcopy(decision)

        prepared = self.prepare(decisions_document=decisions)
        record = prepared["records"][0]
        suggestions = record["review_metadata_suggestions"]

        self.assertEqual(record["link_type"], "direct_destination")
        self.assertIsNone(record["access_uncertain"])
        self.assertEqual(record["preparation_status"], "needs_review")
        self.assertEqual(
            record["metadata_provenance"]["link_type"]["status"],
            "inferred_from_url_and_document_type",
        )
        self.assertIn("review_outdated_status_missing", record["publication_blockers"])
        self.assertIn("review_link_type_missing", record["publication_warnings"])
        self.assertEqual(suggestions["link_type"]["value"], "direct_destination")
        self.assertTrue(suggestions["access"]["access_uncertain"])
        self.assertIn("not a saved reviewer decision", suggestions["access"]["basis"])
        self.assertIsNone(suggestions["outdated_warning"]["value"])
        self.assertIn("mechanical_metadata", record["hold_classification"])
        self.assertEqual(
            decisions["decisions"][self.candidate_id],
            original_decision,
        )

    def test_optional_flags_are_warnings_but_unresolved_mappings_still_block(self):
        blockers, warnings = classify_publication_flags(
            [
                "access_unverified",
                "staff_intent_not_supported_by_source",
                "search_keywords_missing",
                "cas_handbook_missing_academics_topic",
            ]
        )

        self.assertEqual(blockers, [])
        self.assertEqual(
            warnings,
            [
                "access_unverified",
                "cas_handbook_missing_academics_topic",
                "search_keywords_missing",
                "staff_intent_not_supported_by_source",
            ],
        )
        blockers, warnings = classify_publication_flags(
            [
                "tasc_registration_mapped_to_absence_reporting",
            ],
            {"verification_state": "access_restricted"},
        )
        self.assertEqual(
            blockers,
            ["tasc_registration_mapped_to_absence_reporting"],
        )
        self.assertEqual(warnings, ["url_verification_access_restricted"])

    def test_structural_descriptions_use_only_verified_document_content(self):
        cas = _source_supported_structural_description(
            {"title": "2025 CAS Handbook for students"},
            "Creativity, Activity, Service (CAS) Handbook for students. "
            "International Baccalaureate Diploma Program, Millard North High School.",
        )
        handbook = _source_supported_structural_description(
            {"title": "2026-27 Millard North HS Student & Parent Handbook"},
            "Millard North High School 2026 - 2027 Student & Parent Guide",
        )
        calendar = _source_supported_structural_description(
            {"title": "2026-2027 District Fine Arts Calendar - Fall 2026 Dates"},
            "| School | Ensemble(s)/Groups Performing/Showcasing | "
            "Location of Performance | Date of Performance(s) | Time |",
        )
        benefits = _source_supported_structural_description(
            {"title": "Voluntary Supplemental Health Benefits Slides"},
            "Aetna Supplemental Health Plans Accident Critical Illness "
            "Hospital Indemnity",
        )
        choir = _source_supported_structural_description(
            {"title": "KMS Show Choir Handbook 26/27"},
            "Vision for the Kiewit Show Choirs program.",
        )
        unsupported = _source_supported_structural_description(
            {"title": "Unrelated resource"},
            "A generic document with no relevant headings.",
        )

        self.assertEqual(
            cas,
            "Student handbook for the Creativity, Activity, Service (CAS) component "
            "of the International Baccalaureate Diploma Program at Millard North "
            "High School.",
        )
        self.assertEqual(
            handbook,
            "Student and parent guide for Millard North High School.",
        )
        self.assertEqual(choir, "Handbook for the Kiewit Show Choir program.")
        self.assertEqual(
            calendar,
            "District fine arts performance calendar listing schools, ensembles, "
            "locations, dates, and times.",
        )
        self.assertEqual(
            benefits,
            "Slides describe Aetna supplemental health plans for accident, critical "
            "illness, and hospital indemnity coverage.",
        )
        self.assertEqual(unsupported, "")

    def test_description_extraction_skips_promotional_introductions(self):
        description = extract_description(
            "Enjoy a performance of our students' incredible talent! "
            "This calendar lists the current semester schedule of fine arts events "
            "at our high schools.",
            "Millard Fine Arts Performance Calendars",
        )

        self.assertEqual(
            description,
            "This calendar lists the current semester schedule of fine arts events "
            "at our high schools.",
        )

    def test_title_only_hub_guess_does_not_clear_link_type_hold(self):
        inferred_type, basis = _reliable_link_type_inference(
            {
                "title": "Staff Resources",
                "source_url": "https://www.mpsomaha.org/staff/resources",
                "document_type": "md_page",
            },
            [],
        )

        self.assertEqual(inferred_type, "")
        self.assertIn("not independently verified", basis)

    def test_source_with_sensitive_identifier_field_is_excluded(self):
        raw_source = self.raw_source + "\n| LAST 4 SSN | Hours | Rate |\n"
        self.source_path.write_text(raw_source, encoding="utf-8")
        body = clean_document_body(raw_source, self.title)
        candidate = dict(self.candidate)
        candidate["candidate_id"] = stable_candidate_id(
            self.url,
            self.title,
            hashlib.sha256(body.encode("utf-8")).hexdigest(),
            reserved_ids=set(),
        )
        decision = copy.deepcopy(self.decision)
        decision["candidate_id"] = candidate["candidate_id"]
        decisions = {
            "schema_version": "1.0",
            "decisions": {candidate["candidate_id"]: decision},
        }

        prepared = self.prepare(
            decisions,
            {"schema_version": "1.0", "candidates": [candidate]},
        )

        self.assertEqual(prepared["records"], [])
        self.assertEqual(prepared["summary"]["privacy_excluded"], 1)
        self.assertIn(
            "source_document_privacy_or_sensitive_information_flagged",
            prepared["blocked_records"][0]["reasons"],
        )

    def test_verification_warnings_preserve_conservative_http_interpretation(self):
        verification = {
            "results": [
                {
                    "candidate_id": self.candidate_id,
                    "original_url": self.url,
                    "final_url": self.url,
                    "verification_state": "access_restricted",
                    "http_status": 403,
                    "content_type": "text/html",
                    "destination_reachable": False,
                    "authentication_or_sharing_may_be_required": True,
                    "response_kind": "error_page",
                    "resource_identity_verified": False,
                    "verification_timestamp": "2026-12-06T00:00:00+00:00",
                }
            ]
        }

        prepared = prepare_approved_resources(
            self.decisions_document,
            self.candidates_document,
            self.catalog_document,
            self.tree_document,
            self.snapshot_root,
            verification,
        )
        record = prepared["records"][0]

        self.assertEqual(
            record["link_verification"]["verification_state"],
            "access_restricted",
        )
        self.assertIn(
            "does not prove the resource is missing or broken",
            record["link_verification"]["interpretation"],
        )
        self.assertEqual(record["preparation_status"], "ready")

    def test_google_viewer_http_200_does_not_clear_saved_access_uncertainty(self):
        decisions = copy.deepcopy(self.decisions_document)
        decision = decisions["decisions"][self.candidate_id]
        decision["access_uncertain"] = True
        decision["access_note"] = "Google document access has not been verified."
        verification = {
            "results": [
                {
                    "candidate_id": self.candidate_id,
                    "original_url": self.url,
                    "final_url": self.url,
                    "verification_state": "inconclusive",
                    "http_status": 200,
                    "content_type": "text/html",
                    "destination_reachable": True,
                    "authentication_or_sharing_may_be_required": None,
                    "response_kind": "unknown",
                    "resource_identity_verified": False,
                    "verification_timestamp": "2026-12-06T00:00:00+00:00",
                }
            ]
        }

        prepared = prepare_approved_resources(
            decisions,
            self.candidates_document,
            self.catalog_document,
            self.tree_document,
            self.snapshot_root,
            verification,
        )
        record = prepared["records"][0]

        self.assertTrue(record["access_uncertain"])
        self.assertEqual(
            record["link_verification"]["verification_state"],
            "inconclusive",
        )
        self.assertFalse(record["link_verification"]["resource_identity_verified"])
        self.assertIn(
            "document access and identity remain unverified",
            record["link_verification"]["interpretation"],
        )

    def test_reviewed_source_metadata_and_manual_verification_clear_holds_separately(self):
        decisions = copy.deepcopy(self.decisions_document)
        decision = decisions["decisions"][self.candidate_id]
        decision["link_type"] = "uncertain link"
        baseline = self.prepare(decisions_document=decisions)
        self.assertEqual(baseline["records"][0]["preparation_status"], "needs_review")

        description = (
            "Employees must complete the annual safety training before the first day of work."
        )
        decision.update({
            "link_type": "direct destination",
            "reviewed_catalog_metadata": {
                "description": {
                    "value": description,
                    "source_excerpt": description,
                },
                "keywords": {
                    "values": ["employees", "safety", "training"],
                },
            },
            "manual_verification": {
                "url": self.url,
                "expected_resource_confirmed": True,
                "verified_on": "2026-12-06",
                "sign_in_required": False,
            },
            "access_uncertain": False,
            "access_note": "Manually confirmed; sign-in was not required.",
            "outdated_warning": False,
        })
        verification = {
            "results": [{
                "candidate_id": self.candidate_id,
                "original_url": self.url,
                "final_url": self.url,
                "verification_state": "access_restricted",
                "http_status": 403,
                "content_type": "text/html",
                "destination_reachable": False,
                "authentication_or_sharing_may_be_required": True,
                "response_kind": "error_page",
                "resource_identity_verified": False,
                "verification_timestamp": "2026-12-06T00:00:00+00:00",
            }]
        }
        prepared = prepare_approved_resources(
            decisions,
            self.candidates_document,
            self.catalog_document,
            self.tree_document,
            self.snapshot_root,
            verification,
        )
        record = prepared["records"][0]

        self.assertEqual(record["preparation_status"], "ready")
        self.assertEqual(record["description"], description)
        self.assertEqual(record["keywords"], ["employees", "safety", "training"])
        self.assertEqual(
            record["metadata_provenance"]["description"]["status"],
            "reviewer_confirmed_source_backed",
        )
        self.assertTrue(record["manual_verification"]["expected_resource_confirmed"])
        self.assertEqual(
            record["automated_link_verification"]["verification_state"],
            "access_restricted",
        )
        self.assertEqual(
            record["link_verification"]["verification_state"],
            "access_restricted",
        )

    def test_reviewed_description_requires_source_evidence(self):
        decisions = copy.deepcopy(self.decisions_document)
        decisions["decisions"][self.candidate_id]["reviewed_catalog_metadata"] = {
            "description": {
                "value": "A made-up description.",
                "source_excerpt": "This phrase is absent from the source.",
            }
        }

        prepared = self.prepare(decisions_document=decisions)

        self.assertEqual(prepared["records"], [])
        self.assertEqual(len(prepared["blocked_records"]), 1)
        self.assertIn(
            "Description evidence must appear in the parsed source document.",
            prepared["blocked_records"][0]["reasons"][0],
        )

    def test_exact_url_duplicate_is_blocked_and_near_title_is_flagged(self):
        exact_catalog = {
            "resources": [
                {
                    "id": "CAT-001",
                    "title": "Existing employee handbook",
                    "url": "https://DOCS.GOOGLE.COM/document/d/handbook-id/view/",
                }
            ]
        }
        exact = self.prepare(catalog_document=exact_catalog)
        self.assertEqual(exact["records"][0]["preparation_status"], "blocked")
        self.assertIn(
            "exact_url_duplicate",
            exact["records"][0]["preparation_flags"],
        )

        near_catalog = {
            "resources": [
                {
                    "id": "CAT-002",
                    "title": "Employee Safety Handbooks",
                    "url": "https://example.test/other",
                }
            ]
        }
        near = self.prepare(catalog_document=near_catalog)
        record = near["records"][0]
        self.assertEqual(record["preparation_status"], "needs_review")
        self.assertIn("near_duplicate_title", record["preparation_flags"])

    def test_existing_catalog_id_is_reported_as_duplicate_not_source_id_mismatch(self):
        catalog = {
            "resources": [{
                "id": self.candidate_id,
                "title": self.title,
                "url": self.url,
            }]
        }

        prepared = self.prepare(catalog_document=catalog)

        self.assertEqual(prepared["blocked_records"], [])
        self.assertEqual(prepared["records"][0]["preparation_status"], "blocked")
        self.assertIn(
            "resource_id_already_exists_in_catalog",
            prepared["records"][0]["preparation_flags"],
        )
        self.assertIn("exact_url_duplicate", prepared["records"][0]["preparation_flags"])

    def test_privacy_flagged_approval_is_excluded_without_leaking_title(self):
        private_candidate = dict(self.candidate)
        private_candidate["title"] = "Student Photo Handbook"
        private_candidate["review_flags"] = ["possible_student_photos"]
        private_decision = copy.deepcopy(self.decision)
        private_decision["source_provenance"]["title"] = private_candidate["title"]
        decisions = {
            "schema_version": "1.0",
            "decisions": {self.candidate_id: private_decision},
        }
        candidates = {"candidates": [private_candidate]}

        prepared = self.prepare(decisions, candidates)
        rendered = json.dumps(prepared)

        self.assertEqual(prepared["records"], [])
        self.assertEqual(prepared["summary"]["privacy_excluded"], 1)
        self.assertNotIn(private_candidate["title"], rendered)
        self.assertIn("candidate_privacy_flagged", rendered)
        self.assertNotIn("Student Photo Handbook", render_report(prepared))

    def test_only_approved_records_are_prepared_and_inputs_are_unchanged(self):
        pending_candidate = dict(self.candidate)
        pending_candidate["candidate_id"] = "CAND-" + "0" * 64
        candidates = {
            "schema_version": "1.0",
            "candidates": [self.candidate, pending_candidate],
        }
        decisions = copy.deepcopy(self.decisions_document)
        decisions["decisions"][pending_candidate["candidate_id"]] = {
            "candidate_id": pending_candidate["candidate_id"],
            "status": "pending",
        }
        originals = copy.deepcopy(
            (decisions, candidates, self.catalog_document, self.tree_document)
        )

        prepared = self.prepare(decisions, candidates)

        self.assertEqual(
            [record["id"] for record in prepared["records"]],
            [self.candidate_id],
        )
        self.assertEqual(
            (decisions, candidates, self.catalog_document, self.tree_document),
            originals,
        )

    def test_mismatched_provenance_is_blocked(self):
        decisions = copy.deepcopy(self.decisions_document)
        decisions["decisions"][self.candidate_id]["source_provenance"]["source_url"] = (
            "https://example.test/wrong"
        )

        prepared = self.prepare(decisions_document=decisions)

        self.assertEqual(prepared["records"], [])
        self.assertIn("source provenance", prepared["blocked_records"][0]["reasons"][0])


if __name__ == "__main__":
    unittest.main()
