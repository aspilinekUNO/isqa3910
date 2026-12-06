"""Dry-run-first publisher for reviewed MPS resource candidates."""

import argparse
import copy
import hashlib
import ipaddress
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .build_resource_candidates import normalize_url
from .review_resource_candidates import ALLOWED_TOPICS


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "resource_candidate_discovery_output"
DECISIONS_PATH = OUTPUT_DIR / "review_decisions.json"
PREPARED_PATH = OUTPUT_DIR / "prepared_approved_resources.json"
VERIFICATION_PATH = OUTPUT_DIR / "resource_link_verification.json"
CATALOG_PATH = ROOT / "resource_catalog_candidate.json"
TREE_PATH = ROOT / "information_tree.json"
REPORT_JSON_PATH = OUTPUT_DIR / "resource_publish_plan.json"
REPORT_MD_PATH = OUTPUT_DIR / "resource_publish_report.md"
BACKUP_DIR = OUTPUT_DIR / "publish_backups"

CANDIDATE_ID = re.compile(r"^CAND-[0-9A-F]{64}$")
LINK_TYPES = {"direct_destination", "source_page_or_hub"}
SOURCE_PROVENANCE_FIELDS = (
    "title",
    "source_url",
    "source_partition",
    "document_type",
    "local_document_path",
)


class PublishValidationError(ValueError):
    """Raised when source or resulting catalog/tree data is unsafe to publish."""


class PublishTransactionError(RuntimeError):
    """Raised when an apply fails, with rollback outcome included."""


class ConcurrentInputError(RuntimeError):
    """Raised when catalog or tree files change after the dry-run plan is built."""


def _read_json(path):
    try:
        raw = Path(path).read_bytes()
        document = json.loads(raw.decode("utf-8"))
    except OSError as error:
        raise OSError("Unable to read {}: {}".format(path, error)) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid JSON in {}: {}".format(path, error)) from error
    return document, raw


def _fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def _normalize_safe_url(value):
    if not isinstance(value, str) or not value.strip():
        raise PublishValidationError("Resource URL is missing.")
    try:
        parsed = urlsplit(value.strip())
        _port = parsed.port
    except ValueError as error:
        raise PublishValidationError("Resource URL is malformed.") from error
    if parsed.scheme.casefold() not in ("http", "https"):
        raise PublishValidationError("Resource URL must use HTTP or HTTPS.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise PublishValidationError("Resource URL must have a hostname and no credentials.")
    host = parsed.hostname.rstrip(".").casefold()
    if (
        host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".lan", ".home"))
    ):
        raise PublishValidationError("Local and internal resource URLs cannot be published.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise PublishValidationError("Resource URL cannot point to a non-public IP address.")
    normalized = normalize_url(value)
    if not normalized:
        raise PublishValidationError("Resource URL is invalid.")
    return normalized


def _tree_topic_map(tree_document):
    if not isinstance(tree_document, dict) or not isinstance(
        tree_document.get("categories"), list
    ):
        raise PublishValidationError("Information tree must contain a categories array.")
    topic_map = {}
    for category in tree_document["categories"]:
        if not isinstance(category, dict) or not isinstance(category.get("label"), str):
            raise PublishValidationError("Information tree contains an invalid category.")
        children = category.get("children")
        if not isinstance(children, list):
            raise PublishValidationError("Information tree category children must be an array.")
        for child in children:
            if not isinstance(child, dict) or not isinstance(child.get("label"), str):
                raise PublishValidationError("Information tree contains an invalid child.")
            topics = child.get("topics")
            if not isinstance(topics, list):
                raise PublishValidationError("Information tree child topics must be an array.")
            for topic in topics:
                if not isinstance(topic, dict) or not isinstance(topic.get("label"), str):
                    raise PublishValidationError("Information tree contains an invalid topic.")
                path = " > ".join(
                    (category["label"], child["label"], topic["label"])
                )
                if path in topic_map:
                    raise PublishValidationError("Information tree contains duplicate topic paths.")
                resource_ids = topic.get("resource_ids")
                if not isinstance(resource_ids, list) or any(
                    not isinstance(resource_id, str) for resource_id in resource_ids
                ):
                    raise PublishValidationError(
                        "Tree topic {} must contain a string resource_ids array.".format(path)
                    )
                if len(resource_ids) != len(set(resource_ids)):
                    raise PublishValidationError(
                        "Tree topic {} has duplicate resource IDs.".format(path)
                    )
                topic_map[path] = topic
    if not topic_map:
        raise PublishValidationError("Information tree contains no topic paths.")
    return topic_map


def _validate_catalog_base(catalog_document, tree_document):
    if not isinstance(catalog_document, dict) or not isinstance(
        catalog_document.get("resources"), list
    ):
        raise PublishValidationError("Catalog must contain a resources array.")
    catalog_ids = set()
    known_urls = defaultdict(list)
    for record in catalog_document["resources"]:
        if not isinstance(record, dict):
            raise PublishValidationError("Catalog contains a non-object resource.")
        resource_id = record.get("id")
        if not isinstance(resource_id, str) or not resource_id:
            raise PublishValidationError("Catalog resource has a missing or invalid ID.")
        if resource_id in catalog_ids:
            raise PublishValidationError("Catalog contains duplicate resource IDs.")
        catalog_ids.add(resource_id)
        url = record.get("url")
        if isinstance(url, str) and url.strip():
            known_urls[normalize_url(url)].append(resource_id)

    topic_map = _tree_topic_map(tree_document)
    for path, topic in topic_map.items():
        for resource_id in topic["resource_ids"]:
            if resource_id not in catalog_ids:
                raise PublishValidationError(
                    "Information tree path {} references unknown resource ID {}.".format(
                        path, resource_id
                    )
                )
    existing_duplicate_url_groups = sum(
        len(resource_ids) > 1 for resource_ids in known_urls.values()
    )
    return catalog_ids, known_urls, topic_map, existing_duplicate_url_groups


def _verification_map(verification_document):
    if verification_document is None:
        return {}
    if not isinstance(verification_document, dict) or not isinstance(
        verification_document.get("results"), list
    ):
        raise PublishValidationError("Verification report must contain a results array.")
    result_map = {}
    for item in verification_document["results"]:
        if not isinstance(item, dict):
            continue
        candidate_id = item.get("candidate_id")
        if not isinstance(candidate_id, str):
            continue
        if candidate_id in result_map:
            raise PublishValidationError(
                "Verification report contains duplicate candidate IDs."
            )
        result_map[candidate_id] = item
    return result_map


def _validate_prepared_record(record, decision, tree_paths):
    candidate_id = record.get("id")
    if not isinstance(candidate_id, str) or not CANDIDATE_ID.fullmatch(candidate_id):
        raise PublishValidationError("Prepared resource ID is not a stable candidate ID.")
    if decision.get("candidate_id") != candidate_id:
        raise PublishValidationError("Approved decision candidate ID does not match prepared resource.")
    if record.get("preparation_status") != "ready":
        raise PublishValidationError("Preparation status is not ready.")
    if record.get("review_status") != "approved" or decision.get("status") != "approved":
        raise PublishValidationError("Resource does not have an approved review decision.")

    for field in ("title", "description", "resource_type", "source", "source_type"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            raise PublishValidationError("Required catalog field {} is missing.".format(field))
    if record.get("link_type") not in LINK_TYPES:
        raise PublishValidationError("Resource link_type is missing or unsupported.")
    if not isinstance(record.get("staff_intent", ""), str):
        raise PublishValidationError("Resource staff_intent must be a string.")
    if not isinstance(record.get("access_note", ""), str):
        raise PublishValidationError("Resource access_note must be a string.")
    access_uncertain = record.get("access_uncertain")
    if access_uncertain is not None and not isinstance(access_uncertain, bool):
        raise PublishValidationError("Resource access_uncertain must be a boolean or null.")
    flags = record.get("preparation_flags", [])
    if not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags):
        raise PublishValidationError("Preparation flags must be strings.")
    if not isinstance(record.get("metadata_provenance", {}), dict):
        raise PublishValidationError("Metadata provenance must be an object.")

    _normalize_safe_url(record.get("url"))
    keywords = record.get("keywords", [])
    if not isinstance(keywords, list) or any(
        not isinstance(keyword, str) or not keyword.strip() for keyword in keywords
    ):
        raise PublishValidationError("Resource keywords must be strings.")
    topics = record.get("topics")
    if not isinstance(topics, list) or not topics:
        raise PublishValidationError("Resource must have at least one broad topic.")
    if any(not isinstance(topic, str) or topic not in ALLOWED_TOPICS for topic in topics):
        raise PublishValidationError("Resource contains an unsupported broad topic.")
    if len(topics) != len(set(topics)):
        raise PublishValidationError("Resource contains duplicate broad topics.")

    paths = record.get("information_tree_paths")
    if not isinstance(paths, list) or not paths:
        raise PublishValidationError("Resource must have at least one tree path.")
    if any(not isinstance(path, str) or path not in tree_paths for path in paths):
        raise PublishValidationError("Resource contains an invalid information-tree path.")
    if len(paths) != len(set(paths)):
        raise PublishValidationError("Resource contains duplicate information-tree paths.")

    provenance = record.get("source_provenance")
    if not isinstance(provenance, dict) or any(
        not isinstance(provenance.get(field), str) or not provenance[field].strip()
        for field in SOURCE_PROVENANCE_FIELDS
    ):
        raise PublishValidationError("Source provenance is missing required fields.")
    if (
        normalize_url(provenance["source_url"]) != normalize_url(record["url"])
        or provenance["title"] != record["title"]
    ):
        raise PublishValidationError("Source provenance conflicts with prepared resource metadata.")


def _verification_metadata(record, verification_result):
    preparation_flags = record.get("preparation_flags", [])
    warnings = [
        str(flag)
        for flag in preparation_flags
        if isinstance(flag, str) and flag
    ] if isinstance(preparation_flags, list) else []
    if verification_result is None:
        warnings.append("url_verification_result_missing")
        return None, sorted(set(warnings))

    if normalize_url(verification_result.get("original_url", "")) != normalize_url(
        record.get("url", "")
    ):
        warnings.append("url_verification_url_mismatch")
        return None, sorted(set(warnings))

    verification = {
        key: verification_result.get(key)
        for key in (
            "final_url",
            "verification_state",
            "http_status",
            "content_type",
            "destination_reachable",
            "authentication_or_sharing_may_be_required",
            "response_kind",
            "verification_timestamp",
            "resource_identity_verified",
            "diagnostic_code",
        )
    }
    state = verification.get("verification_state")
    if state != "reachable":
        warnings.append("url_verification_{}".format(state or "state_missing"))
    if verification.get("resource_identity_verified") is not True:
        warnings.append("resource_identity_not_verified")
    return verification, sorted(set(warnings))


def _catalog_record(record, verification_result, decision):
    verification, verification_warnings = _verification_metadata(
        record, verification_result
    )
    return {
        "id": record["id"],
        "title": record["title"],
        "description": record["description"],
        "url": record["url"],
        "keywords": list(record.get("keywords", [])),
        "staff_intent": record.get("staff_intent", ""),
        "source": record["source"],
        "source_type": record["source_type"],
        "link_type": record["link_type"],
        "access_note": record.get("access_note", ""),
        "access_uncertain": record.get("access_uncertain"),
        "resource_type": record["resource_type"],
        "topics": list(record["topics"]),
        "information_tree_paths": list(record["information_tree_paths"]),
        "source_provenance": copy.deepcopy(record["source_provenance"]),
        "metadata_provenance": copy.deepcopy(record.get("metadata_provenance", {})),
        "review_metadata": {
            "review_status": record["review_status"],
            "preparation_status": record["preparation_status"],
            "preparation_flags": list(record.get("preparation_flags", [])),
            "candidate_id": record["id"],
            "saved_decision": copy.deepcopy(decision),
        },
        "link_verification": verification,
        "verification_warnings": verification_warnings,
    }


def build_publish_plan(
    decisions_document,
    prepared_document,
    catalog_document,
    tree_document,
    verification_document=None,
    source_hashes=None,
):
    if not isinstance(decisions_document, dict) or not isinstance(
        decisions_document.get("decisions"), dict
    ):
        raise PublishValidationError("Review decisions must contain a decisions object.")
    if not isinstance(prepared_document, dict) or not isinstance(
        prepared_document.get("records"), list
    ):
        raise PublishValidationError("Prepared resources must contain a records array.")

    catalog_ids, known_urls, topic_map, duplicate_url_groups = _validate_catalog_base(
        catalog_document, tree_document
    )
    verification_by_id = _verification_map(verification_document)
    prepared_by_id = {}
    duplicated_prepared_ids = set()
    for record in prepared_document["records"]:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            continue
        candidate_id = record["id"]
        if candidate_id in prepared_by_id:
            duplicated_prepared_ids.add(candidate_id)
        prepared_by_id[candidate_id] = record

    approved_decisions = {
        candidate_id: decision
        for candidate_id, decision in decisions_document["decisions"].items()
        if isinstance(decision, dict) and decision.get("status") == "approved"
    }
    catalog_result = copy.deepcopy(catalog_document)
    tree_result = copy.deepcopy(tree_document)
    result_topic_map = _tree_topic_map(tree_result)
    new_catalog_records = []
    tree_references_to_add = []
    actions = []
    skipped = []
    reserved_ids = set(catalog_ids)
    reserved_urls = set(known_urls)

    for candidate_id, decision in approved_decisions.items():
        record = prepared_by_id.get(candidate_id)
        if record is None:
            skipped.append({"candidate_id": candidate_id, "reason": "prepared_record_missing"})
            continue
        if candidate_id in duplicated_prepared_ids:
            skipped.append({"candidate_id": candidate_id, "reason": "duplicate_prepared_id"})
            continue
        if record.get("preparation_status") != "ready":
            skipped.append(
                {
                    "candidate_id": candidate_id,
                    "reason": "preparation_status_{}".format(
                        record.get("preparation_status", "missing")
                    ),
                }
            )
            continue
        try:
            _validate_prepared_record(record, decision, result_topic_map)
            normalized_url = _normalize_safe_url(record["url"])
        except PublishValidationError as error:
            skipped.append({"candidate_id": candidate_id, "reason": str(error)})
            continue

        if candidate_id in catalog_ids:
            existing = next(
                item for item in catalog_result["resources"] if item.get("id") == candidate_id
            )
            if normalize_url(existing.get("url", "")) != normalized_url:
                skipped.append({"candidate_id": candidate_id, "reason": "resource_id_collision"})
                continue
            action = "already_published"
        elif normalized_url in reserved_urls:
            skipped.append({"candidate_id": candidate_id, "reason": "duplicate_catalog_url"})
            continue
        elif candidate_id in reserved_ids:
            skipped.append({"candidate_id": candidate_id, "reason": "resource_id_collision"})
            continue
        else:
            catalog_record = _catalog_record(
                record, verification_by_id.get(candidate_id), decision
            )
            catalog_result["resources"].append(catalog_record)
            new_catalog_records.append(catalog_record)
            reserved_ids.add(candidate_id)
            reserved_urls.add(normalized_url)
            action = "add_resource"

        for path in record["information_tree_paths"]:
            topic = result_topic_map[path]
            if candidate_id not in topic["resource_ids"]:
                topic["resource_ids"].append(candidate_id)
                tree_references_to_add.append(
                    {"candidate_id": candidate_id, "tree_path": path}
                )
        actions.append(
            {
                "candidate_id": candidate_id,
                "title": record["title"],
                "action": action,
                "url": record["url"],
                "tree_paths": list(record["information_tree_paths"]),
                "verification_warnings": catalog_record["verification_warnings"]
                if action == "add_resource"
                else _verification_metadata(
                    record, verification_by_id.get(candidate_id)
                )[1],
            }
        )

    _validate_result(
        catalog_result,
        tree_result,
        new_catalog_records,
        actions,
    )
    action_counts = Counter(action["action"] for action in actions)
    return {
        "schema_version": "1.0",
        "mode": "dry_run",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "approved_decisions": len(approved_decisions),
            "prepared_records": len(prepared_document["records"]),
            "proposed_new_resources": len(new_catalog_records),
            "already_published": action_counts["already_published"],
            "tree_references_to_add": len(tree_references_to_add),
            "skipped": len(skipped),
            "preexisting_duplicate_url_groups": duplicate_url_groups,
        },
        "actions": actions,
        "skipped": skipped,
        "proposed_catalog_records": new_catalog_records,
        "tree_references_to_add": tree_references_to_add,
        "catalog_result": catalog_result,
        "tree_result": tree_result,
        "source_hashes": dict(source_hashes or {}),
    }


def _validate_result(catalog_document, tree_document, new_records, actions):
    catalog_ids = set()
    catalog_urls = defaultdict(list)
    for record in catalog_document.get("resources", []):
        resource_id = record.get("id")
        if not isinstance(resource_id, str) or not resource_id or resource_id in catalog_ids:
            raise PublishValidationError("Resulting catalog has missing or duplicate resource IDs.")
        catalog_ids.add(resource_id)
        url = record.get("url")
        if isinstance(url, str) and url.strip():
            catalog_urls[normalize_url(url)].append(resource_id)
    new_ids = [record["id"] for record in new_records]
    new_urls = [_normalize_safe_url(record["url"]) for record in new_records]
    if len(new_ids) != len(set(new_ids)) or len(new_urls) != len(set(new_urls)):
        raise PublishValidationError("Proposed catalog records contain duplicate IDs or URLs.")
    for record in new_records:
        _validate_required_result_record(record)
        matches = catalog_urls.get(_normalize_safe_url(record["url"]), [])
        if matches != [record["id"]]:
            raise PublishValidationError(
                "New resource URL collides with an existing catalog URL."
            )

    topic_map = _tree_topic_map(tree_document)
    for path, topic in topic_map.items():
        if len(topic["resource_ids"]) != len(set(topic["resource_ids"])):
            raise PublishValidationError(
                "Resulting tree topic {} has duplicate resource references.".format(path)
            )
        if any(resource_id not in catalog_ids for resource_id in topic["resource_ids"]):
            raise PublishValidationError(
                "Resulting tree topic {} references a missing catalog resource.".format(path)
            )
    for action in actions:
        for path in action["tree_paths"]:
            if action["candidate_id"] not in topic_map[path]["resource_ids"]:
                raise PublishValidationError(
                    "Published resource is missing from selected tree path {}.".format(path)
                )


def _validate_required_result_record(record):
    required = (
        "id",
        "title",
        "description",
        "url",
        "source",
        "source_type",
        "link_type",
        "resource_type",
        "topics",
        "information_tree_paths",
        "source_provenance",
        "review_metadata",
        "verification_warnings",
    )
    missing = [field for field in required if field not in record]
    if missing:
        raise PublishValidationError(
            "Published resource is missing required fields: {}.".format(
                ", ".join(missing)
            )
        )
    keywords = record.get("keywords", [])
    if not isinstance(keywords, list) or any(
        not isinstance(keyword, str) or not keyword.strip() for keyword in keywords
    ):
        raise PublishValidationError("Published resource keywords must be strings.")
    if (
        not isinstance(record.get("title"), str)
        or not record["title"].strip()
        or not isinstance(record.get("description"), str)
        or not record["description"].strip()
    ):
        raise PublishValidationError("Published resource title and description are required.")


def _atomic_replace(path, raw):
    path = Path(path)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary_path), str(path))
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def _create_backups(catalog_path, tree_path, catalog_raw, tree_raw, backup_dir):
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backups = {}
    for label, path, raw in (
        ("catalog", Path(catalog_path), catalog_raw),
        ("tree", Path(tree_path), tree_raw),
    ):
        backup_path = backup_dir / "{}.{}.bak".format(path.name, timestamp)
        with backup_path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        backups[label] = str(backup_path)
    return backups


def apply_publish_plan(
    plan,
    catalog_path,
    tree_path,
    backup_dir=BACKUP_DIR,
):
    if not plan.get("proposed_catalog_records") and not plan.get(
        "tree_references_to_add"
    ):
        return {"applied": False, "reason": "no_changes", "backups": {}}
    catalog_path = Path(catalog_path)
    tree_path = Path(tree_path)
    catalog_raw = catalog_path.read_bytes()
    tree_raw = tree_path.read_bytes()
    expected_hashes = plan.get("source_hashes", {})
    if expected_hashes.get("catalog") and _fingerprint(catalog_raw) != expected_hashes["catalog"]:
        raise ConcurrentInputError("Catalog changed since the publishing plan was built.")
    if expected_hashes.get("tree") and _fingerprint(tree_raw) != expected_hashes["tree"]:
        raise ConcurrentInputError("Information tree changed since the publishing plan was built.")

    backups = _create_backups(
        catalog_path, tree_path, catalog_raw, tree_raw, backup_dir
    )
    catalog_updated = json.dumps(
        plan["catalog_result"], ensure_ascii=False, indent=2
    ).encode("utf-8") + b"\n"
    tree_updated = json.dumps(
        plan["tree_result"], ensure_ascii=False, indent=2
    ).encode("utf-8") + b"\n"
    try:
        _atomic_replace(catalog_path, catalog_updated)
        _atomic_replace(tree_path, tree_updated)
        catalog_check = json.loads(catalog_path.read_text(encoding="utf-8"))
        tree_check = json.loads(tree_path.read_text(encoding="utf-8"))
        _validate_result(
            catalog_check,
            tree_check,
            plan["proposed_catalog_records"],
            plan["actions"],
        )
    except Exception as error:
        try:
            _atomic_replace(catalog_path, catalog_raw)
            _atomic_replace(tree_path, tree_raw)
        except Exception as rollback_error:
            raise PublishTransactionError(
                "Publish failed ({}); rollback also failed ({}). Backups: {}.".format(
                    error, rollback_error, backups
                )
            ) from error
        raise PublishTransactionError(
            "Publish failed and both files were restored from the in-memory originals. "
            "Backups: {}. Cause: {}".format(backups, error)
        ) from error
    return {"applied": True, "reason": "published", "backups": backups}


def render_report(plan):
    summary = plan["summary"]
    lines = [
        "# Approved resource publishing report",
        "",
        "Mode: **{}**. No resource is published in dry-run mode.".format(plan["mode"]),
        "",
        "## Summary",
        "",
        "- Approved decisions: {}".format(summary["approved_decisions"]),
        "- Prepared records: {}".format(summary["prepared_records"]),
        "- Proposed new resources: {}".format(summary["proposed_new_resources"]),
        "- Already published: {}".format(summary["already_published"]),
        "- Tree references to add: {}".format(summary["tree_references_to_add"]),
        "- Skipped: {}".format(summary["skipped"]),
        "- Existing duplicate-URL groups preserved: {}".format(
            summary["preexisting_duplicate_url_groups"]
        ),
    ]
    if plan.get("apply_result"):
        lines.extend(
            [
                "",
                "## Apply result",
                "",
                "- Applied: {}".format(plan["apply_result"]["applied"]),
            ]
        )
        for label, path in plan["apply_result"].get("backups", {}).items():
            lines.append("- {} backup: `{}`".format(label, path))
    lines.extend(["", "## Proposed actions", ""])
    if plan["actions"]:
        lines.extend(
            [
                "| Candidate ID | Action | Title | URL | Tree paths | Verification warnings |",
                "|---|---|---|---|---|---|",
            ]
        )
        for action in plan["actions"]:
            lines.append(
                "| {} | {} | {} | {} | {} | {} |".format(
                    action["candidate_id"],
                    action["action"],
                    action["title"].replace("|", "\\|"),
                    action["url"].replace("|", "\\|"),
                    "<br>".join(path.replace("|", "\\|") for path in action["tree_paths"]),
                    ", ".join(action["verification_warnings"]) or "none",
                )
            )
    else:
        lines.append("No additions or tree references are proposed.")
    lines.extend(["", "## Skipped records", ""])
    if plan["skipped"]:
        lines.extend(["| Candidate ID | Reason |", "|---|---|"])
        for item in plan["skipped"]:
            lines.append(
                "| {} | {} |".format(
                    item.get("candidate_id", ""),
                    str(item.get("reason", "")).replace("|", "\\|"),
                )
            )
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def _write_report(plan):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_JSON_PATH.write_text(
        json.dumps(
            {
                key: value
                for key, value in plan.items()
                if key not in ("catalog_result", "tree_result")
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    REPORT_MD_PATH.write_text(render_report(plan), encoding="utf-8")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create timestamped backups and write the validated catalog/tree changes.",
    )
    args = parser.parse_args()

    decisions, _decisions_raw = _read_json(DECISIONS_PATH)
    prepared, _prepared_raw = _read_json(PREPARED_PATH)
    catalog, catalog_raw = _read_json(CATALOG_PATH)
    tree, tree_raw = _read_json(TREE_PATH)
    verification = None
    if VERIFICATION_PATH.is_file():
        verification, _verification_raw = _read_json(VERIFICATION_PATH)

    plan = build_publish_plan(
        decisions,
        prepared,
        catalog,
        tree,
        verification_document=verification,
        source_hashes={
            "catalog": _fingerprint(catalog_raw),
            "tree": _fingerprint(tree_raw),
        },
    )
    if args.apply:
        plan["mode"] = "apply"
        plan["apply_result"] = apply_publish_plan(
            plan, CATALOG_PATH, TREE_PATH
        )
    _write_report(plan)
    summary = plan["summary"]
    print(
        "Mode: {mode}; proposed new resources: {proposed_new_resources}; "
        "tree references: {tree_references_to_add}; skipped: {skipped}.".format(
            mode=plan["mode"], **summary
        )
    )
    print("Publish report: {}".format(REPORT_MD_PATH))
    print("Plan JSON: {}".format(REPORT_JSON_PATH))
    return plan


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, RuntimeError) as error:
        print("Resource publishing failed: {}".format(error), file=sys.stderr)
        raise SystemExit(1)
