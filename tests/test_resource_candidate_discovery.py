import unittest
from datetime import date

from tree_tools.build_resource_candidates import (
    candidate_categories,
    duplicate_pair,
    is_low_value,
    is_catalog_duplicate,
    is_batch_duplicate,
    potentially_outdated_resource,
    select_batch,
    stable_candidate_id,
)


class CandidateDiscoverySamplingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            (
                index,
                {
                    "source_partition": partition,
                    "source_type": document_type,
                    "path": "contexts/{}/{}.md".format(partition, index),
                    "title": "Resource {}".format(index),
                    "source_url": "https://example.test/{}/{}".format(partition, index),
                },
            )
            for index, (partition, document_type) in enumerate(
                [
                    ("school-a", "md"),
                    ("school-a", "md_drive"),
                    ("school-a", "md_pdf"),
                    ("school-b", "md"),
                    ("school-b", "md_drive"),
                    ("school-b", "md_pdf"),
                ]
            )
        ]

    def test_stratified_sample_is_seeded_and_covers_each_stratum(self):
        first = select_batch(
            self.rows, "source_partition", "source_type",
            "stratified", 6, 0, 27,
        )
        repeated = select_batch(
            self.rows, "source_partition", "source_type",
            "stratified", 6, 0, 27,
        )
        self.assertEqual(first, repeated)
        self.assertEqual(len(first), 6)
        self.assertEqual(
            {(row["source_partition"], row["source_type"]) for _, row in first},
            {
                ("school-a", "md"),
                ("school-a", "md_drive"),
                ("school-a", "md_pdf"),
                ("school-b", "md"),
                ("school-b", "md_drive"),
                ("school-b", "md_pdf"),
            },
        )

    def test_sequential_sampling_remains_available(self):
        selected = select_batch(
            self.rows, "source_partition", "source_type",
            "sequential", 2, 1, 27,
        )
        self.assertEqual(selected, self.rows[1:3])

    def test_candidate_id_does_not_depend_on_sample_order_or_size(self):
        records = [
            ("https://example.test/a", "A resource", "digest-a"),
            ("https://example.test/b", "Another resource", "digest-b"),
        ]
        all_ids = {
            url: stable_candidate_id(url, title, digest)
            for url, title, digest in records
        }
        reordered_ids = {
            url: stable_candidate_id(url, title, digest)
            for url, title, digest in reversed(records)
        }
        one_record_batch = {
            records[0][0]: stable_candidate_id(*records[0])
        }
        self.assertEqual(all_ids, reordered_ids)
        self.assertEqual(all_ids[records[0][0]], one_record_batch[records[0][0]])


class CandidateDiscoveryDuplicateTests(unittest.TestCase):
    def test_catalog_duplicates_use_normalized_url_and_title(self):
        catalog_pairs = {
            duplicate_pair("https://example.test/catalog/", "Catalog Resource")
        }
        self.assertTrue(
            is_catalog_duplicate(
                "https://EXAMPLE.test/catalog",
                "Catalog Resource",
                catalog_pairs,
            )
        )
        self.assertFalse(
            is_catalog_duplicate(
                "https://example.test/other",
                "Catalog Resource",
                catalog_pairs,
            )
        )
        self.assertFalse(
            is_catalog_duplicate(
                "https://example.test/catalog",
                "Catalog Resource - Updated",
                catalog_pairs,
            )
        )

    def test_duplicate_detection_requires_same_url_title_and_content(self):
        seen_pairs = set()
        self.assertFalse(
            is_batch_duplicate(
                "https://example.test/resource/",
                "Resource",
                "digest-1",
                seen_pairs,
            )
        )
        self.assertTrue(
            is_batch_duplicate(
                "https://EXAMPLE.test/resource",
                "Resource",
                "digest-1",
                seen_pairs,
            )
        )
        self.assertFalse(
            is_batch_duplicate(
                "https://example.test/resource",
                "Resource",
                "digest-2",
                seen_pairs,
            )
        )
        self.assertFalse(
            is_batch_duplicate(
                "https://example.test/other",
                "Resource",
                "digest-1",
                seen_pairs,
            )
        )
        self.assertFalse(
            is_batch_duplicate(
                "https://example.test/resource",
                "Resource Guide",
                "digest-1",
                seen_pairs,
            )
        )

    def test_candidate_id_is_content_and_destination_derived(self):
        first = stable_candidate_id(
            "https://example.test/resource", "Resource", "abc123"
        )
        same_record = stable_candidate_id(
            "https://example.test/resource", "Resource", "abc123"
        )
        different_destination = stable_candidate_id(
            "https://example.test/other", "Resource", "abc123"
        )
        self.assertEqual(first, same_record)
        self.assertNotEqual(first, different_destination)
        self.assertEqual(
            duplicate_pair("https://example.test/resource/", "Resource"),
            duplicate_pair("https://EXAMPLE.test/resource", "Resource"),
        )

    def test_candidate_id_avoids_catalog_ids_deterministically(self):
        identity = ("https://example.test/resource", "Resource", "abc123")
        original = stable_candidate_id(*identity)
        reserved = {original}
        alternate = stable_candidate_id(*identity, reserved)
        self.assertNotIn(alternate, reserved)
        self.assertEqual(alternate, stable_candidate_id(*identity, reserved))


class CandidateClassificationTests(unittest.TestCase):
    def test_individual_staff_profiles_are_not_resource_candidates(self):
        reason = is_low_value(
            "Jennifer Fitzke | Holling Heights Elementary School",
            "https://school.example/about/staff/jennifer-fitzke",
        )
        self.assertEqual(reason, "individual_staff_profile")

    def test_staff_directory_is_distinct_from_staff_tools(self):
        content = (
            "Principal Jane Smith and teacher Alex Doe are listed here. "
            "The school directory includes the secretary, custodian, librarian, "
            "nurse, and other staff members. Contact the school office for help. "
        ) * 3
        categories, _ = candidate_categories(
            "School Staff Directory",
            "https://school.example/about/staff",
            "md",
            content,
        )
        self.assertIn("staff_directories", categories)
        self.assertNotIn("staff_tools", categories)

    def test_staff_asset_subdirectory_is_not_a_staff_directory(self):
        content = (
            "The annual assessment brochure explains the evaluation process. "
            "Teachers and staff can review the assessment schedule and results. "
        ) * 3
        categories, _ = candidate_categories(
            "MPS-Assessment2021-22-SPA",
            "https://school.example/sites/files/staff/Assessment-Brochure/report.pdf",
            "md_pdf",
            content,
        )
        self.assertNotIn("staff_directories", categories)

    def test_staff_favorites_and_academic_forms_are_not_misclassified(self):
        staff_content = (
            "Staff favorites include classroom supplies and books. "
            "The principal, teachers, and other staff members share ideas. "
        ) * 3
        categories, _ = candidate_categories(
            "Ackerman Staff Favorites - Sheet1",
            "https://school.example/staff-favorites",
            "md_drive",
            staff_content,
        )
        self.assertNotIn("staff_directories", categories)

        math_content = (
            "Use vertex form to graph the quadratic equation. "
            "Complete the worksheet and show each calculation. "
        ) * 3
        categories, _ = candidate_categories(
            "FA2 Vertex Form Worksheet",
            "https://school.example/math/worksheet",
            "md_drive",
            math_content,
        )
        self.assertNotIn("forms", categories)

        categories, _ = candidate_categories(
            "Add-ons for Google Forms",
            "https://school.example/google-forms-addons",
            "md_drive",
            ("This document explains Google Forms add-ons and settings. " * 5),
        )
        self.assertNotIn("forms", categories)

    def test_old_dated_resources_are_flagged_for_review(self):
        self.assertTrue(
            potentially_outdated_resource("Bell Schedule 2023-24", date(2026, 10, 1))
        )
        self.assertTrue(
            potentially_outdated_resource("School Calendar 2025-26", date(2026, 10, 1))
        )
        self.assertFalse(
            potentially_outdated_resource("School Calendar 2026-27", date(2026, 10, 1))
        )
        self.assertFalse(
            potentially_outdated_resource("School Calendar 2025-26", date(2026, 1, 1))
        )

    def test_school_parent_compact_and_orientation_checklist_are_discoverable(self):
        compact_content = (
            "This school-parent compact is an agreement between the school and family. "
            "Please review, sign, and return the completed agreement to the school. "
        ) * 3
        compact_categories, _ = candidate_categories(
            "2025-26 School-Parent Compact",
            "https://school.example/compact",
            "md_drive",
            compact_content,
        )
        self.assertIn("forms", compact_categories)

        checklist_content = (
            "This orientation checklist explains the steps for new students. "
            "Follow these instructions to complete each part of the process. "
        ) * 3
        checklist_categories, _ = candidate_categories(
            "Russell's Orientation Checklist",
            "https://school.example/orientation",
            "md",
            checklist_content,
        )
        self.assertIn("guides", checklist_categories)


if __name__ == "__main__":
    unittest.main()
