import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tree_tools.publish_approved_resources import (
    PublishTransactionError,
    apply_publish_plan,
    build_publish_plan,
)


class PublishApprovedResourcesTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.tree_path = "Families > Family resources > Handbooks"
        self.candidate_id = "CAND-" + "A" * 64
        self.url = "https://www.mpsomaha.org/family/handbook"
        self.record = {
            "id": self.candidate_id,
            "title": "Family Handbook",
            "description": "A source-supported handbook description.",
            "url": self.url,
            "keywords": ["family", "handbook"],
            "staff_intent": "",
            "source": "MPS_Parsed_Content_2026-10-01",
            "source_type": "district_website",
            "link_type": "direct_destination",
            "access_note": "Access may require a public sharing link.",
            "access_uncertain": True,
            "resource_type": "Handbook",
            "topics": ["Families"],
            "information_tree_paths": [self.tree_path],
            "source_provenance": {
                "title": "Family Handbook",
                "source_url": self.url,
                "source_partition": "families",
                "document_type": "md_page",
                "local_document_path": "contexts/families/handbook.md",
            },
            "metadata_provenance": {
                "description": {"status": "source_supported_extract"}
            },
            "review_status": "approved",
            "preparation_status": "ready",
            "preparation_flags": ["access_unverified"],
        }
        self.decision = {
            "candidate_id": self.candidate_id,
            "status": "approved",
            "topics": ["Families"],
            "tree_paths": [self.tree_path],
            "reviewed_at": "2026-12-01T10:00:00Z",
            "access_uncertain": True,
        }
        self.decisions = {
            "schema_version": "1.0",
            "decisions": {self.candidate_id: self.decision},
        }
        self.prepared = {
            "schema_version": "1.0",
            "records": [self.record],
        }
        self.catalog = {"schema_version": "2.0", "resources": []}
        self.tree = {
            "schema_version": "2.0",
            "categories": [
                {
                    "label": "Families",
                    "children": [
                        {
                            "label": "Family resources",
                            "topics": [
                                {
                                    "label": "Handbooks",
                                    "resource_ids": [],
                                    "coverage": "needs_source_mapping",
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        self.verification = {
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
                    "verification_timestamp": "2026-12-06T10:00:00Z",
                    "resource_identity_verified": False,
                    "diagnostic_code": "google_viewer_content_not_verified",
                }
            ]
        }

    def plan(self, catalog=None, tree=None, decisions=None, prepared=None):
        return build_publish_plan(
            self.decisions if decisions is None else decisions,
            self.prepared if prepared is None else prepared,
            self.catalog if catalog is None else catalog,
            self.tree if tree is None else tree,
            self.verification,
        )

    def test_dry_run_proposes_changes_without_mutating_inputs(self):
        originals = copy.deepcopy(
            (self.decisions, self.prepared, self.catalog, self.tree)
        )

        plan = self.plan()

        self.assertEqual(plan["mode"], "dry_run")
        self.assertEqual(plan["summary"]["proposed_new_resources"], 1)
        self.assertEqual(plan["summary"]["tree_references_to_add"], 1)
        self.assertEqual(plan["actions"][0]["action"], "add_resource")
        self.assertEqual(
            (self.decisions, self.prepared, self.catalog, self.tree),
            originals,
        )
        self.assertEqual(
            plan["proposed_catalog_records"][0]["link_verification"]["verification_state"],
            "inconclusive",
        )
        self.assertIn(
            "url_verification_inconclusive",
            plan["proposed_catalog_records"][0]["verification_warnings"],
        )
        self.assertEqual(
            plan["proposed_catalog_records"][0]["review_metadata"]["saved_decision"][
                "reviewed_at"
            ],
            self.decision["reviewed_at"],
        )

    def test_needs_review_and_blocked_records_are_not_published(self):
        needs_review = copy.deepcopy(self.record)
        needs_review["id"] = "CAND-" + "B" * 64
        needs_review["preparation_status"] = "needs_review"
        needs_review["source_provenance"]["source_url"] = (
            "https://www.mpsomaha.org/family/other"
        )
        pending_decision = copy.deepcopy(self.decision)
        pending_decision["candidate_id"] = needs_review["id"]
        decisions = copy.deepcopy(self.decisions)
        decisions["decisions"][needs_review["id"]] = pending_decision
        prepared = copy.deepcopy(self.prepared)
        prepared["records"].append(needs_review)

        plan = self.plan(decisions=decisions, prepared=prepared)

        self.assertEqual(plan["summary"]["proposed_new_resources"], 1)
        skipped = {item["candidate_id"]: item["reason"] for item in plan["skipped"]}
        self.assertEqual(
            skipped[needs_review["id"]],
            "preparation_status_needs_review",
        )

    def test_missing_optional_keywords_do_not_prevent_publication(self):
        record = copy.deepcopy(self.record)
        record.pop("keywords")
        prepared = {"schema_version": "1.0", "records": [record]}

        plan = self.plan(prepared=prepared)

        self.assertEqual(plan["summary"]["proposed_new_resources"], 1)
        self.assertEqual(
            plan["proposed_catalog_records"][0]["keywords"],
            [],
        )

    def test_existing_url_and_id_duplicates_are_not_added_again(self):
        existing_catalog = {
            "resources": [
                {
                    "id": "OLD-001",
                    "title": "Legacy handbook",
                    "url": self.url.rstrip("/") + "/",
                }
            ]
        }
        plan = self.plan(catalog=existing_catalog)
        self.assertEqual(plan["proposed_catalog_records"], [])
        self.assertEqual(plan["skipped"][0]["reason"], "duplicate_catalog_url")

        already_published = copy.deepcopy(self.record)
        existing_catalog = {"resources": [already_published]}
        existing_tree = copy.deepcopy(self.tree)
        existing_tree["categories"][0]["children"][0]["topics"][0][
            "resource_ids"
        ].append(self.candidate_id)
        repeated_plan = self.plan(catalog=existing_catalog, tree=existing_tree)
        self.assertEqual(repeated_plan["proposed_catalog_records"], [])
        self.assertEqual(repeated_plan["actions"][0]["action"], "already_published")
        self.assertEqual(repeated_plan["tree_references_to_add"], [])

    def test_existing_duplicate_url_groups_are_preserved(self):
        legacy_records = [
            {"id": "OLD-A", "title": "Legacy A", "url": "https://example.org/hub"},
            {"id": "OLD-B", "title": "Legacy B", "url": "https://example.org/hub/"},
        ]
        catalog = {"schema_version": "2.0", "resources": legacy_records}

        plan = self.plan(catalog=catalog)

        self.assertEqual(plan["summary"]["preexisting_duplicate_url_groups"], 1)
        self.assertEqual(plan["catalog_result"]["resources"][:2], legacy_records)
        self.assertEqual(plan["summary"]["proposed_new_resources"], 1)

    def test_publish_updates_catalog_and_tree_and_creates_timestamped_backups(self):
        catalog_path = self.root / "catalog.json"
        tree_path = self.root / "tree.json"
        backup_dir = self.root / "backups"
        catalog_raw = (json.dumps(self.catalog, indent=2) + "\n").encode("utf-8")
        tree_raw = (json.dumps(self.tree, indent=2) + "\n").encode("utf-8")
        catalog_path.write_bytes(catalog_raw)
        tree_path.write_bytes(tree_raw)
        plan = self.plan()

        result = apply_publish_plan(plan, catalog_path, tree_path, backup_dir)

        self.assertTrue(result["applied"])
        self.assertEqual(len(result["backups"]), 2)
        self.assertTrue(all(Path(path).is_file() for path in result["backups"].values()))
        self.assertEqual(Path(result["backups"]["catalog"]).read_bytes(), catalog_raw)
        self.assertEqual(Path(result["backups"]["tree"]).read_bytes(), tree_raw)
        published_catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        published_tree = json.loads(tree_path.read_text(encoding="utf-8"))
        self.assertEqual(
            [resource["id"] for resource in published_catalog["resources"]],
            [self.candidate_id],
        )
        self.assertEqual(
            published_tree["categories"][0]["children"][0]["topics"][0][
                "resource_ids"
            ],
            [self.candidate_id],
        )

    def test_failed_second_file_update_rolls_back_both_files(self):
        catalog_path = self.root / "catalog.json"
        tree_path = self.root / "tree.json"
        backup_dir = self.root / "backups"
        catalog_raw = (json.dumps(self.catalog, indent=2) + "\n").encode("utf-8")
        tree_raw = (json.dumps(self.tree, indent=2) + "\n").encode("utf-8")
        catalog_path.write_bytes(catalog_raw)
        tree_path.write_bytes(tree_raw)
        plan = self.plan()
        from tree_tools import publish_approved_resources

        original_replace = publish_approved_resources.os.replace
        failed_once = {"value": False}

        def fail_tree_replace_once(source, destination):
            if Path(destination) == tree_path and not failed_once["value"]:
                failed_once["value"] = True
                raise OSError("simulated tree replacement failure")
            return original_replace(source, destination)

        with patch(
            "tree_tools.publish_approved_resources.os.replace",
            side_effect=fail_tree_replace_once,
        ):
            with self.assertRaises(PublishTransactionError):
                apply_publish_plan(plan, catalog_path, tree_path, backup_dir)

        self.assertEqual(catalog_path.read_bytes(), catalog_raw)
        self.assertEqual(tree_path.read_bytes(), tree_raw)
        self.assertEqual(len(list(backup_dir.glob("*.bak"))), 2)

    def test_repeated_execution_does_not_duplicate_resources_or_rewrite_files(self):
        catalog_path = self.root / "catalog.json"
        tree_path = self.root / "tree.json"
        backup_dir = self.root / "backups"
        catalog_path.write_text(json.dumps(self.catalog), encoding="utf-8")
        tree_path.write_text(json.dumps(self.tree), encoding="utf-8")
        first_plan = self.plan()
        apply_publish_plan(first_plan, catalog_path, tree_path, backup_dir)
        catalog_after_first = catalog_path.read_bytes()
        tree_after_first = tree_path.read_bytes()

        second_plan = self.plan(
            catalog=json.loads(catalog_after_first),
            tree=json.loads(tree_after_first),
        )
        second_result = apply_publish_plan(
            second_plan, catalog_path, tree_path, backup_dir
        )

        self.assertEqual(second_plan["summary"]["proposed_new_resources"], 0)
        self.assertEqual(second_plan["summary"]["already_published"], 1)
        self.assertFalse(second_result["applied"])
        self.assertEqual(second_result["reason"], "no_changes")
        self.assertEqual(catalog_path.read_bytes(), catalog_after_first)
        self.assertEqual(tree_path.read_bytes(), tree_after_first)
        self.assertEqual(len(list(backup_dir.glob("*.bak"))), 2)


if __name__ == "__main__":
    unittest.main()
