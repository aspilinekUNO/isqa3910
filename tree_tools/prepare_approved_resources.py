"""Prepare approved resource candidates for review before catalog publication."""

import difflib
import hashlib
import json
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .build_resource_candidates import (
    clean_document_body,
    normalize_title,
    normalize_url,
    privacy_flags,
    stable_candidate_id,
)
from .review_resource_candidates import ALLOWED_TOPICS, is_privacy_flagged
from .review_resource_candidates import access_status, candidate_link_type


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "resource_candidate_discovery_output"
DECISIONS_PATH = OUTPUT_DIR / "review_decisions.json"
CANDIDATES_PATH = OUTPUT_DIR / "resource_candidates.json"
CATALOG_PATH = ROOT / "resource_catalog_candidate.json"
TREE_PATH = ROOT / "information_tree.json"
SNAPSHOT_ROOT = ROOT / "data" / "MPS_Parsed_Content_2026-10-01"
PREPARED_PATH = OUTPUT_DIR / "prepared_approved_resources.json"
REPORT_PATH = OUTPUT_DIR / "approval_preparation_report.md"
VERIFICATION_PATH = OUTPUT_DIR / "resource_link_verification.json"

CANDIDATE_ID = re.compile(r"^CAND-[0-9A-F]{64}$")
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE = re.compile(
    r"(?<!\d)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
)
URL_IN_TEXT = re.compile(r"https?://\S+", re.I)
WORD = re.compile(r"[a-z0-9][a-z0-9'-]{1,}", re.I)
STAFF_AUDIENCE = re.compile(
    r"\b(staff|employees?|teachers?|administrators?|human resources)\b", re.I
)
STAFF_RESOURCE_TITLE = re.compile(
    r"\b(staff|employees?|teachers?|administrators?|payroll|benefits?|"
    r"human resources|salary|licensure|certification)\b",
    re.I,
)
STAFF_ACTION = re.compile(
    r"\b(must|should|shall|may|can|need to|are required to)\s+"
    r"(submit|complete|access|register|request|apply|enroll|download|"
    r"review|contact|enter|manage|provide|pay|participate)\b|"
    r"\b(?:desiring|wishing|planning)\s+to\s+(?:participate|enroll|apply)\b",
    re.I,
)
BOARD_POLICY_SOURCE = re.compile(r"/board/policies(?:/|$)", re.I)
POLICY_NUMBER = re.compile(r"^\s*\d{4}(?:\.\d+)?\s*[:\-–]")
PAYROLL_POLICY = re.compile(
    r"\b(?:4405(?:\.\d+)?|4400\.1)\b|payroll\s+deduction|salary\s+recommendations",
    re.I,
)
GRADE_SCOPE = re.compile(
    r"\b(?:(?P<ordinal>[1-9])(?:st|nd|rd|th)\s+grade|grade\s+(?P<plain>[1-9]))\b",
    re.I,
)
PROMOTIONAL_DESCRIPTION = re.compile(
    r"^(?:enjoy\b|welcome\b|life happens\b|which is why i\b|"
    r"my premiums\b|vision:)",
    re.I,
)
SENSITIVE_IDENTIFIER_FIELD = re.compile(
    r"\b(?:last\s+(?:four|4)\s+(?:digits?\s+of\s+)?ssn|"
    r"social\s+security\s+(?:number|no\.?)|ssn)\b",
    re.I,
)

STOP_WORDS = {
    "about", "after", "all", "also", "and", "any", "are", "for", "from",
    "have", "has", "here", "into", "its", "may", "more", "must", "not",
    "our", "please", "school", "schools", "that", "the", "their", "there",
    "these", "this", "those", "through", "under", "was", "were", "will",
    "with", "you", "your", "millard", "public", "mps",
}

MISSING_METADATA_HANDBOOKS = (
    "kms show choir handbook 26 27",
    "band handbook 2025",
    "show choir handbook 2026 2027",
)

RESOURCE_TYPE_LABELS = {
    "calendars": "Calendar",
    "department_resources": "Department resource",
    "forms": "Form",
    "guides": "Guide",
    "handbooks": "Handbook",
    "policies": "Policy",
    "procedures": "Procedure",
    "staff_directories": "Staff directory",
    "staff_tools": "Staff tool",
}


class PreparationError(ValueError):
    """Raised when an input document cannot be prepared safely."""


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise OSError("Unable to read {}: {}".format(path, error)) from error
    except json.JSONDecodeError as error:
        raise ValueError("Invalid JSON in {}: {}".format(path, error)) from error


def _items(document, key, label):
    values = document.get(key) if isinstance(document, dict) else None
    if not isinstance(values, list):
        raise PreparationError("{} must contain a {} array.".format(label, key))
    return values


def tree_paths_from_document(tree):
    paths = set()
    for category in _items(tree, "categories", "Information tree"):
        if not isinstance(category, dict):
            continue
        for child in category.get("children", []):
            if not isinstance(child, dict):
                continue
            for topic in child.get("topics", []):
                if not isinstance(topic, dict):
                    continue
                labels = (
                    category.get("label"),
                    child.get("label"),
                    topic.get("label"),
                )
                if all(isinstance(label, str) and label.strip() for label in labels):
                    paths.add(" > ".join(labels))
    if not paths:
        raise PreparationError("Information tree contains no selectable topic paths.")
    return paths


def validate_url(value):
    if not isinstance(value, str) or not value.strip():
        raise PreparationError("Source URL is missing.")
    try:
        parsed = urlsplit(value.strip())
    except ValueError as error:
        raise PreparationError("Source URL is invalid: {}".format(error)) from error
    if parsed.scheme.casefold() not in ("http", "https") or not parsed.hostname:
        raise PreparationError("Source URL must be an absolute HTTP(S) URL.")
    if parsed.username or parsed.password:
        raise PreparationError("Source URL must not contain credentials.")
    return normalize_url(value)


def validate_candidate_id(candidate_id):
    if not isinstance(candidate_id, str) or not CANDIDATE_ID.fullmatch(candidate_id):
        raise PreparationError("Candidate ID does not match the stable CAND-<SHA256> format.")


def _parse_frontmatter(raw_text):
    lines = raw_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    values = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"^\s*([A-Za-z0-9_-]+)\s*:\s*(.*?)\s*$", line)
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[match.group(1).casefold()] = value
    return values


def _source_document(candidate, provenance, snapshot_root):
    relative_path = candidate.get("local_document_path")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise PreparationError("Candidate local_document_path is missing.")
    if Path(relative_path).is_absolute() or ".." in Path(relative_path).parts:
        raise PreparationError("Candidate source path must stay inside the parsed snapshot.")
    root = snapshot_root.resolve()
    path = (root / relative_path).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise PreparationError("Candidate source path escapes the parsed snapshot.") from error
    if not path.is_file():
        raise PreparationError("Original parsed Markdown document is missing.")
    try:
        raw_text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise PreparationError("Unable to read source document: {}".format(error)) from error

    frontmatter = _parse_frontmatter(raw_text)
    frontmatter_url = frontmatter.get("url")
    if frontmatter_url and normalize_url(frontmatter_url) != normalize_url(
        provenance.get("source_url", "")
    ):
        raise PreparationError("Markdown frontmatter URL conflicts with saved provenance.")
    frontmatter_title = frontmatter.get("title")
    title_mismatch = bool(
        frontmatter_title
        and normalize_title(frontmatter_title) != normalize_title(candidate.get("title", ""))
    )
    body = clean_document_body(raw_text, candidate.get("title", ""))
    return path, raw_text, body, frontmatter, title_mismatch


def _validate_provenance(candidate_id, candidate, decision):
    provenance = decision.get("source_provenance")
    if not isinstance(provenance, dict):
        raise PreparationError("Saved source_provenance is missing or invalid.")
    for field in (
        "title",
        "source_url",
        "source_partition",
        "document_type",
        "local_document_path",
    ):
        if not isinstance(candidate.get(field), str) or not candidate[field].strip():
            raise PreparationError("Candidate {} is missing {}.".format(candidate_id, field))
        if provenance.get(field) != candidate[field]:
            raise PreparationError(
                "Saved source provenance does not match candidate {} field {}.".format(
                    candidate_id, field
                )
            )
    if decision.get("candidate_id") != candidate_id:
        raise PreparationError("Decision candidate_id does not match its map key.")
    if candidate.get("candidate_id") != candidate_id:
        raise PreparationError("Candidate ID does not match the saved decision.")
    validate_url(candidate["source_url"])
    return provenance


def _sentence_candidates(body):
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)
    text = re.sub(r"<[^>]+>", " ", text)
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph or "|" in paragraph or "table of contents" in paragraph.casefold():
            continue
        if paragraph.startswith(("```", "http://", "https://")):
            continue
        paragraph = re.sub(r"(?m)^\s*[#>*-]+\s*", "", paragraph)
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            sentence = re.sub(r"\s+", " ", sentence).strip(" -*#\t")
            if sentence:
                yield sentence


def extract_description(body, title):
    title_key = normalize_title(title)
    for sentence in _sentence_candidates(body):
        if normalize_title(sentence) == title_key:
            continue
        if len(sentence) < 45 or len(sentence) > 280 or len(sentence.split()) < 8:
            continue
        if not re.search(r"[.!?]$", sentence):
            continue
        if PROMOTIONAL_DESCRIPTION.search(sentence):
            continue
        if EMAIL.search(sentence) or PHONE.search(sentence) or URL_IN_TEXT.search(sentence):
            continue
        if re.search(r"\b(table of contents|click here|contact us|copyright)\b", sentence, re.I):
            continue
        return sentence
    return ""


def _contains_source_excerpt(body, excerpt):
    normalized_body = re.sub(r"\s+", " ", body or "").strip().casefold()
    normalized_excerpt = re.sub(r"\s+", " ", excerpt or "").strip().casefold()
    return bool(normalized_excerpt and normalized_excerpt in normalized_body)


def draft_description_from_title(candidate, title_mismatch):
    if title_mismatch:
        return ""
    title = re.sub(r"\s+", " ", str(candidate.get("title", "")).strip()).rstrip(".")
    if not title:
        return ""
    path = urlsplit(str(candidate.get("source_url", ""))).path.casefold()
    if path.endswith((".xlsx", ".xls")):
        return "{} spreadsheet.".format(title)
    if re.search(r"\s[-–—]\s", title):
        title = re.sub(r"\s[-–—]\s", ": ", title, count=1)
    return title + "."


def extract_keywords(title, body, limit=12):
    title_tokens = [
        token.casefold()
        for token in WORD.findall(title or "")
        if token.casefold() not in STOP_WORDS and not token.isdigit()
    ]
    body_counts = Counter(
        token.casefold()
        for token in WORD.findall(body or "")
        if token.casefold() not in STOP_WORDS and not token.isdigit()
    )
    selected = []

    def add(value):
        if value and value not in selected and len(selected) < limit:
            selected.append(value)

    for token in title_tokens:
        add(token)
    for token, _count in sorted(
        body_counts.items(), key=lambda item: (-item[1], item[0])
    ):
        add(token)
    return selected


def extract_staff_intent(candidate, body, topics):
    if "Staff" not in topics and not STAFF_RESOURCE_TITLE.search(
        candidate.get("title", "")
    ):
        return "", "not_applicable"
    for sentence in _sentence_candidates(body):
        if len(sentence) > 240 or EMAIL.search(sentence) or PHONE.search(sentence):
            continue
        if STAFF_AUDIENCE.search(sentence) and STAFF_ACTION.search(sentence):
            return sentence, "source_supported_extract"
    return "", "not_supported_by_explicit_source_action"


def infer_resource_type(candidate, body, frontmatter):
    title = candidate.get("title", "")
    title_lower = title.casefold()
    linked_from = frontmatter.get("linked_from", "")
    candidate_types = candidate.get("candidate_types", [])
    if not isinstance(candidate_types, list) or any(
        not isinstance(value, str) for value in candidate_types
    ):
        candidate_types = []

    if BOARD_POLICY_SOURCE.search(linked_from) or POLICY_NUMBER.search(title):
        return "Policy", "title_or_linked_from_board_policy"
    if re.search(r"\b(form|registration|application|release form|audition form)\b", title, re.I):
        return "Form", "resource_title"
    if re.search(r"\b(payroll request|request form)\b", body, re.I):
        return "Form", "source_document_text"
    if "handbook" in title_lower:
        return "Handbook", "resource_title"
    if "calendar" in title_lower or "schedule" in title_lower:
        return "Calendar", "resource_title"
    if "slides" in title_lower or "presentation" in title_lower:
        return "Presentation", "resource_title"

    if len(candidate_types) == 1:
        resource_type = RESOURCE_TYPE_LABELS.get(candidate_types[0])
        if resource_type:
            return resource_type, "single_candidate_type"
    return "", "ambiguous_candidate_type"


def infer_source_type(candidate, url):
    host = urlsplit(url).hostname.casefold().rstrip(".")
    document_type = str(candidate.get("document_type", "")).casefold()
    if host == "mpsomaha.org" or host.endswith(".mpsomaha.org"):
        return "district_website", "source_url_host"
    if host in ("docs.google.com", "drive.google.com") or "drive" in document_type:
        return "linked_external_document", "source_url_host_and_document_type"
    if host:
        return "linked_external_application_or_site", "external_source_url_host"
    return "", "source_type_not_supported"


def _title_key(value):
    return normalize_title(value)


def _grade_number(title):
    match = GRADE_SCOPE.search(title or "")
    if not match:
        return None
    return int(match.group("ordinal") or match.group("plain"))


def _duplicate_matches(title, url, candidate_id, catalog_resources, approved_records):
    url_key = normalize_url(url)
    title_key = _title_key(title)
    matches = []
    for resource in catalog_resources:
        if not isinstance(resource, dict):
            continue
        other_title = str(resource.get("title", ""))
        other_url = str(resource.get("url", ""))
        same_url = bool(url_key and normalize_url(other_url) == url_key)
        other_key = _title_key(other_title)
        score = difflib.SequenceMatcher(None, title_key, other_key).ratio() if other_key else 0
        current_grade = _grade_number(title)
        other_grade = _grade_number(other_title)
        grade_variant = (
            current_grade is not None
            and other_grade is not None
            and current_grade != other_grade
        )
        if same_url or (title_key and title_key == other_key) or (score >= 0.88 and not grade_variant):
            matches.append(
                {
                    "match_type": "url" if same_url else (
                        "exact_title" if title_key == other_key else (
                            "distinct_scope_variant" if grade_variant else "near_title"
                        )
                    ),
                    "resource_id": resource.get("id", ""),
                    "title": other_title,
                    "url": other_url,
                    "title_similarity": round(score, 3),
                }
            )
    for other_id, other in approved_records.items():
        if other_id == candidate_id or not isinstance(other, dict):
            continue
        other_provenance = other.get("source_provenance")
        if not isinstance(other_provenance, dict):
            continue
        other_title = str(other_provenance.get("title", ""))
        other_url = str(other_provenance.get("source_url", ""))
        same_url = bool(url_key and normalize_url(other_url) == url_key)
        other_key = _title_key(other_title)
        score = difflib.SequenceMatcher(None, title_key, other_key).ratio() if other_key else 0
        current_grade = _grade_number(title)
        other_grade = _grade_number(other_title)
        grade_variant = (
            current_grade is not None
            and other_grade is not None
            and current_grade != other_grade
        )
        if same_url or (title_key and title_key == other_key) or (score >= 0.88 and not grade_variant):
            matches.append(
                {
                    "match_type": "approved_url" if same_url else (
                        "approved_exact_title" if title_key == other_key else (
                            "approved_distinct_scope_variant"
                            if grade_variant
                            else "approved_near_title"
                        )
                    ),
                    "resource_id": other_id,
                    "title": other_title,
                    "url": other_url,
                    "title_similarity": round(score, 3),
                }
            )
    return matches


def audit_mapping_flags(candidate, decision, body):
    title = str(candidate.get("title", ""))
    normalized_title = normalize_title(title)
    topics = decision.get("topics", [])
    paths = decision.get("tree_paths", [])
    flags = []

    if "patriot players audition form" in normalized_title:
        if any("Sports & Participation >" in path for path in paths):
            flags.append("audition_form_mapped_to_athletic_participation")
        if not any("Fine arts activities" in path or "Clubs and organizations" in path for path in paths):
            flags.append("audition_form_needs_fine_arts_or_club_mapping")

    if "tasc calendar of attendance" in normalized_title:
        if "District Information" in topics or any("School hours" in path for path in paths):
            flags.append("tasc_calendar_mapped_as_district_or_school_hours")
        if re.search(
            r"calendar of attendance for\s+2025[-–/]2026",
            body,
            re.I,
        ) and re.search(r"2026[-–/]2027", title, re.I):
            flags.append("tasc_calendar_title_and_document_year_conflict")
        if not any("Clubs and organizations" in path for path in paths):
            flags.append("tasc_calendar_needs_after_school_program_mapping")

    if "tasc attendance registration form" in normalized_title:
        if any("Attendance reporting" in path for path in paths):
            flags.append("tasc_registration_mapped_to_absence_reporting")
        if not any("Clubs and organizations" in path for path in paths):
            flags.append("tasc_registration_needs_after_school_program_mapping")

    if "administrator evaluation handbook" in normalized_title:
        if "Staff" not in topics:
            flags.append("administrator_handbook_missing_staff_topic")
        if not any("Staff evaluation" in path for path in paths):
            flags.append("administrator_handbook_missing_staff_evaluation_path")

    if "voluntary supplemental health benefits slides" in normalized_title:
        if "Staff" not in topics:
            flags.append("employee_benefits_missing_staff_topic")

    if PAYROLL_POLICY.search(title) and "Staff" not in topics:
        flags.append("payroll_policy_missing_staff_topic")

    if "certificate registration" in normalized_title and not any(
        "Licensure and certification" in path for path in paths
    ):
        flags.append("certificate_policy_missing_licensure_path")

    if "system wide planning for curriculum" in normalized_title and "Academics" not in topics:
        flags.append("curriculum_policy_missing_academics_topic")

    if "cas handbook" in normalized_title and "Academics" not in topics:
        flags.append("cas_handbook_missing_academics_topic")

    if "model classroom observation day release form" in normalized_title:
        if "Staff" not in topics:
            flags.append("observation_form_missing_staff_topic")
        if not paths:
            flags.append("observation_form_unmapped")

    return flags


def _validate_topics_and_paths(decision, available_paths):
    topics = decision.get("topics")
    paths = decision.get("tree_paths")
    if not isinstance(topics, list):
        raise PreparationError("Approved broad topics must be a list.")
    if any(not isinstance(topic, str) for topic in topics):
        raise PreparationError("Approved broad topics must be strings.")
    invalid_topics = [topic for topic in topics if topic not in ALLOWED_TOPICS]
    if invalid_topics:
        raise PreparationError(
            "Unsupported broad topic(s): {}.".format(", ".join(map(str, invalid_topics)))
        )
    if len(topics) != len(set(topics)):
        raise PreparationError("Approved broad topics contain duplicates.")
    if not isinstance(paths, list):
        raise PreparationError("Approved tree paths must be a list.")
    if any(not isinstance(path, str) for path in paths):
        raise PreparationError("Approved tree paths must be strings.")
    invalid_paths = [path for path in paths if path not in available_paths]
    if invalid_paths:
        raise PreparationError(
            "Tree path(s) do not exist: {}.".format("; ".join(map(str, invalid_paths)))
        )
    if len(paths) != len(set(paths)):
        raise PreparationError("Approved tree paths contain duplicates.")
    if not paths and decision.get("tree_mapping_status") != "needs_source_mapping":
        raise PreparationError(
            "A record without a tree path must be marked needs_source_mapping."
        )
    return list(topics), list(paths)


def _audit_decision_metadata(candidate, decision):
    flags = []
    if not decision.get("link_type"):
        flags.append("review_link_type_missing")
    if "access_uncertain" not in decision:
        flags.append("review_access_uncertainty_missing")
    if "outdated_warning" not in decision:
        flags.append("review_outdated_status_missing")
    elif not isinstance(decision.get("outdated_warning"), bool):
        flags.append("review_outdated_status_invalid")
    if "access_uncertain" in decision and not isinstance(
        decision.get("access_uncertain"), bool
    ):
        flags.append("review_access_uncertainty_invalid")
    if decision.get("access_uncertain") is True and not decision.get("access_note"):
        flags.append("review_access_note_missing")
    if decision.get("link_type") == "uncertain link":
        flags.append("link_type_uncertain")
    if decision.get("access_uncertain") is True:
        flags.append("access_unverified")
    if decision.get("outdated_warning") is True:
        flags.append("outdated_warning")

    title_key = normalize_title(candidate.get("title", ""))
    if any(key in title_key for key in MISSING_METADATA_HANDBOOKS):
        if not decision.get("link_type") or "access_uncertain" not in decision:
            flags.append("edited_handbook_missing_link_or_access_review")
    return flags


MECHANICAL_METADATA_FLAGS = {
    "review_link_type_missing",
    "review_access_uncertainty_missing",
    "review_outdated_status_missing",
    "review_access_uncertainty_invalid",
    "review_outdated_status_invalid",
    "review_access_note_missing",
    "edited_handbook_missing_link_or_access_review",
}
SOURCE_METADATA_FLAGS = {
    "source_supported_description_missing",
    "search_keywords_missing",
    "staff_intent_not_supported_by_source",
    "resource_type_ambiguous",
    "source_type_unsupported",
}
ACCESS_FLAGS = {
    "access_unverified",
    "link_type_uncertain",
    "review_access_uncertainty_missing",
    "review_access_uncertainty_invalid",
    "catalog_link_type_missing_or_uncertain",
}
NON_BLOCKING_FLAGS = {
    "access_unverified",
    "review_access_uncertainty_missing",
    "review_access_uncertainty_invalid",
    "review_access_note_missing",
    "review_link_type_missing",
    "edited_handbook_missing_link_or_access_review",
    "staff_intent_not_supported_by_source",
    "search_keywords_missing",
    "payroll_policy_missing_staff_topic",
    "employee_benefits_missing_staff_topic",
    "certificate_policy_missing_licensure_path",
    "curriculum_policy_missing_academics_topic",
    "cas_handbook_missing_academics_topic",
}
# These flags describe supplemental assignments, not invalid saved paths.
OPTIONAL_MAPPING_FLAGS = {
    "payroll_policy_missing_staff_topic",
    "employee_benefits_missing_staff_topic",
    "certificate_policy_missing_licensure_path",
    "curriculum_policy_missing_academics_topic",
    "cas_handbook_missing_academics_topic",
}
INTEGRITY_FLAG_MARKERS = (
    "privacy",
    "duplicate",
    "provenance",
    "frontmatter",
    "candidate_id",
    "source_document",
    "resource_id_already_exists",
)


def classify_hold_flags(flags, link_verification=None):
    categories = {}
    mechanical = sorted(set(flags) & MECHANICAL_METADATA_FLAGS)
    source_metadata = sorted(set(flags) & SOURCE_METADATA_FLAGS)
    mapping = sorted(
        flag
        for flag in flags
        if flag.startswith(
            (
                "audition_form_",
                "tasc_",
                "administrator_handbook_",
                "employee_benefits_",
                "payroll_policy_",
                "certificate_policy_",
                "curriculum_policy_",
                "cas_handbook_",
                "observation_form_",
                "tree_",
            )
        )
        and flag not in OPTIONAL_MAPPING_FLAGS
    )
    optional_mapping = sorted(set(flags) & OPTIONAL_MAPPING_FLAGS)
    access = sorted(set(flags) & ACCESS_FLAGS)
    integrity = sorted(
        flag
        for flag in flags
        if any(marker in flag.casefold() for marker in INTEGRITY_FLAG_MARKERS)
    )
    if mechanical:
        categories["mechanical_metadata"] = mechanical
    if source_metadata:
        categories["source_backed_metadata"] = source_metadata
    if mapping:
        categories["mapping_requires_human_review"] = mapping
    if optional_mapping:
        categories["optional_mapping_warnings"] = optional_mapping
    if link_verification:
        state = link_verification.get("verification_state")
        if state and state not in ("reachable",):
            access.append("url_verification_{}".format(state))
        if state == "unmatched":
            integrity.append("verification_result_url_mismatch")
    if access:
        categories["access_verification"] = sorted(set(access))
    if integrity:
        categories["privacy_duplicate_source_integrity"] = sorted(set(integrity))
    return categories


def classify_publication_flags(flags, link_verification=None):
    """Split saved preparation flags into publication blockers and warnings."""
    blockers = sorted(set(flags) - NON_BLOCKING_FLAGS)
    warnings = sorted(set(flags) & NON_BLOCKING_FLAGS)
    state = (
        link_verification.get("verification_state")
        if isinstance(link_verification, dict)
        else None
    )
    if state == "not_found":
        blockers.append("url_verification_not_found")
    elif state == "unmatched":
        blockers.append("verification_result_url_mismatch")
    elif state and state != "reachable":
        warnings.append("url_verification_{}".format(state))
    if (
        isinstance(link_verification, dict)
        and link_verification.get("resource_identity_verified") is not True
        and state == "reachable"
    ):
        warnings.append("resource_identity_not_verified")
    return sorted(set(blockers)), sorted(set(warnings))


def _reliable_link_type_inference(candidate, catalog_resources):
    inferred_type, basis = candidate_link_type(candidate, catalog_resources)
    if inferred_type == "uncertain link" or "not independently verified" in basis:
        return "", basis
    return inferred_type, basis


def _verification_details(candidate_id, candidate, verification_map):
    item = verification_map.get(candidate_id)
    if not item:
        return {}
    if normalize_url(item.get("original_url", "")) != normalize_url(
        candidate.get("source_url", "")
    ):
        return {
            "verification_state": "unmatched",
            "interpretation": "Saved verification URL does not match candidate provenance.",
        }
    state = item.get("verification_state", "inconclusive")
    status = item.get("http_status")
    if state == "access_restricted":
        interpretation = (
            "HTTP {} was access-restricted; this does not prove the resource is missing "
            "or broken.".format(status)
        )
    elif (
        state == "inconclusive"
        and status in (200, 206)
        and (urlsplit(candidate.get("source_url", "")).hostname or "").casefold().endswith(
            "google.com"
        )
    ):
        interpretation = (
            "The Google viewer returned HTTP {}, but document access and identity remain "
            "unverified.".format(status)
        )
    else:
        interpretation = ""
    fields = (
        "original_url",
        "final_url",
        "verification_state",
        "http_status",
        "content_type",
        "destination_reachable",
        "authentication_or_sharing_may_be_required",
        "response_kind",
        "resource_identity_verified",
        "verification_timestamp",
    )
    details = {key: item[key] for key in fields if key in item}
    if interpretation:
        details["interpretation"] = interpretation
    return details


def _manual_verification_details(candidate, decision):
    item = decision.get("manual_verification")
    if item is None:
        return {}
    if not isinstance(item, dict):
        raise PreparationError("Manual verification evidence must be an object.")
    if normalize_url(item.get("url", "")) != normalize_url(candidate.get("source_url", "")):
        raise PreparationError("Manual verification URL does not match candidate provenance.")
    if item.get("expected_resource_confirmed") is not True:
        raise PreparationError("Manual verification must confirm the expected resource.")
    verified_on_value = item.get("verified_on", "")
    if not isinstance(verified_on_value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", verified_on_value
    ):
        raise PreparationError("Manual verification date must use YYYY-MM-DD.")
    try:
        verified_on = datetime.strptime(verified_on_value, "%Y-%m-%d").date()
    except (TypeError, ValueError) as error:
        raise PreparationError("Manual verification date must use YYYY-MM-DD.") from error
    if verified_on > datetime.now(timezone.utc).date():
        raise PreparationError("Manual verification date cannot be in the future.")
    if not isinstance(item.get("sign_in_required"), bool):
        raise PreparationError("Manual verification must record whether sign-in was required.")
    return {
        "url": candidate["source_url"],
        "expected_resource_confirmed": True,
        "verified_on": verified_on.isoformat(),
        "sign_in_required": item["sign_in_required"],
    }


def _reviewed_metadata(decision, candidate, body):
    metadata = decision.get("reviewed_catalog_metadata", {})
    if not isinstance(metadata, dict):
        raise PreparationError("Reviewed catalog metadata must be an object.")
    result = {}

    description = metadata.get("description")
    if description is not None:
        if not isinstance(description, dict):
            raise PreparationError("Reviewed description metadata must be an object.")
        value = description.get("value")
        excerpt = description.get("source_excerpt")
        if not isinstance(value, str) or not value.strip():
            raise PreparationError("A reviewer-confirmed description cannot be blank.")
        if not isinstance(excerpt, str) or not _contains_source_excerpt(body, excerpt):
            raise PreparationError(
                "Description evidence must appear in the parsed source document."
            )
        result["description"] = {
            "value": value.strip(),
            "source_excerpt": excerpt.strip(),
        }

    keywords = metadata.get("keywords")
    if keywords is not None:
        if not isinstance(keywords, dict):
            raise PreparationError("Reviewed keyword metadata must be an object.")
        values = keywords.get("values")
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(value, str) or not value.strip() for value in values)
            or len(values) != len(set(value.casefold() for value in values))
        ):
            raise PreparationError("Reviewer-confirmed keywords must be nonempty and unique.")
        source_terms = {
            token.casefold()
            for token in WORD.findall(
                "{} {}".format(candidate.get("title", ""), body)
            )
        }
        for value in values:
            terms = [token.casefold() for token in WORD.findall(value)]
            if not terms or any(term not in source_terms for term in terms):
                raise PreparationError(
                    "Every reviewer-confirmed keyword must occur in the title or source document."
                )
        result["keywords"] = list(values)
    return result


def _review_metadata_suggestions(candidate, decision, catalog_resources, verification):
    suggestions = {}
    if not decision.get("link_type") or decision.get("link_type") == "uncertain link":
        inferred_type, basis = _reliable_link_type_inference(
            candidate, catalog_resources
        )
        review_required = decision.get("link_type") == "uncertain link"
        if not inferred_type:
            inferred_type, basis = candidate_link_type(candidate, catalog_resources)
            review_required = True
        if inferred_type:
            normalized_type = {
                "direct destination": "direct_destination",
                "hub page": "source_page_or_hub",
                "source_page_or_hub": "source_page_or_hub",
            }.get(inferred_type, "")
            if normalized_type:
                suggestions["link_type"] = {
                    "value": normalized_type,
                    "basis": basis,
                    "review_required": review_required,
                }
    if "access_uncertain" not in decision or not isinstance(
        decision.get("access_uncertain"), bool
    ):
        note, uncertain = access_status(candidate, catalog_resources)
        if verification.get("verification_state") == "access_restricted":
            note = (
                "Automated check returned HTTP {}; access was restricted, but the result "
                "does not establish that the resource is missing or broken."
            ).format(verification.get("http_status"))
            uncertain = True
        elif verification.get("verification_state") == "inconclusive":
            if verification.get("http_status") in (200, 206):
                note = (
                    "Automated check was inconclusive; an HTTP 200/206 response does not "
                    "establish access or resource identity."
                )
            uncertain = True
        suggestions["access"] = {
            "access_uncertain": uncertain,
            "access_note": note,
            "basis": "conservative suggestion; not a saved reviewer decision",
            "review_required": True,
        }
    if "outdated_warning" not in decision or not isinstance(
        decision.get("outdated_warning"), bool
    ):
        suggestions["outdated_warning"] = {
            "value": None,
            "basis": "No currentness conclusion inferred from title or HTTP status.",
            "review_required": True,
        }
    return suggestions


def _source_supported_structural_description(candidate, body):
    title = str(candidate.get("title", ""))
    normalized_body = re.sub(r"\s+", " ", body or "").casefold()
    if (
        "cas handbook" in title.casefold()
        and "creativity, activity, service" in normalized_body
        and "international baccalaureate" in normalized_body
        and "millard north high school" in normalized_body
    ):
        return (
            "Student handbook for the Creativity, Activity, Service (CAS) component "
            "of the International Baccalaureate Diploma Program at Millard North "
            "High School."
        )

    if (
        "show choir" in title.casefold()
        and "kiewit show choir" in normalized_body
    ):
        return "Handbook for the Kiewit Show Choir program."

    if (
        "handbook" in title.casefold()
        and "student" in normalized_body
        and "parent guide" in normalized_body
        and "millard north high school" in normalized_body
    ):
        return "Student and parent guide for Millard North High School."

    if (
        "show choir handbook" in title.casefold()
        and "show choir program" in normalized_body
    ):
        school_match = re.search(
            r"\b((?:millard north|kiewit) middle school)\s+show choir program\b",
            normalized_body,
            re.I,
        )
        if school_match:
            return "Handbook for the {} Show Choir Program.".format(
                school_match.group(1).title()
            )

    if (
        "supplemental health benefits" in title.casefold()
        and "aetna supplemental health plans" in normalized_body
        and all(
            term in normalized_body
            for term in ("accident", "critical illness", "hospital indemnity")
        )
    ):
        return (
            "Slides describe Aetna supplemental health plans for accident, critical "
            "illness, and hospital indemnity coverage."
        )

    if (
        "fine arts" in title.casefold()
        and "calendar" in title.casefold()
        and all(
            term in normalized_body
            for term in ("school", "ensemble", "location", "date", "time")
        )
    ):
        return (
            "District fine arts performance calendar listing schools, ensembles, "
            "locations, dates, and times."
        )
    return ""


def _build_record(
    candidate_id,
    candidate,
    decision,
    provenance,
    body,
    frontmatter,
    title_mismatch,
    available_paths,
    catalog_resources,
    approved_decisions,
    verification_map,
):
    topics, tree_paths = _validate_topics_and_paths(decision, available_paths)
    url = candidate["source_url"]
    link_type_value = decision.get("link_type")
    link_type = {
        "direct destination": "direct_destination",
        "hub page": "source_page_or_hub",
        "source_page_or_hub": "source_page_or_hub",
        "direct_destination": "direct_destination",
    }.get(link_type_value, "") if isinstance(link_type_value, str) else ""
    inferred_link_type_basis = ""
    if not link_type and not link_type_value:
        inferred_type, inferred_link_type_basis = _reliable_link_type_inference(
            candidate, catalog_resources
        )
        link_type = {
            "direct destination": "direct_destination",
            "hub page": "source_page_or_hub",
        }.get(inferred_type, "")
    resource_type, resource_type_basis = infer_resource_type(
        candidate, body, frontmatter
    )
    source_type, source_type_basis = infer_source_type(candidate, url)
    description = _source_supported_structural_description(candidate, body)
    if description:
        description_method = "summary of source headings and document structure"
    else:
        description = extract_description(body, candidate["title"])
        description_method = "first suitable complete source sentence"
    keywords = extract_keywords(candidate["title"], body)
    reviewed_metadata = _reviewed_metadata(decision, candidate, body)
    if "description" in reviewed_metadata:
        description = reviewed_metadata["description"]["value"]
    if "keywords" in reviewed_metadata:
        keywords = reviewed_metadata["keywords"]
    staff_intent, staff_intent_status = extract_staff_intent(
        candidate, body, topics
    )
    description_draft = (
        draft_description_from_title(candidate, title_mismatch) if not description else ""
    )
    if "description" in reviewed_metadata:
        description_draft = ""
    manual_verification = _manual_verification_details(candidate, decision)
    link_verification = _verification_details(
        candidate_id, candidate, verification_map
    )
    metadata_suggestions = _review_metadata_suggestions(
        candidate, decision, catalog_resources, link_verification
    )
    duplicates = _duplicate_matches(
        candidate["title"],
        url,
        candidate_id,
        catalog_resources,
        approved_decisions,
    )

    flags = []
    if not description:
        flags.append("source_supported_description_missing")
    if not keywords:
        flags.append("search_keywords_missing")
    if not resource_type:
        flags.append("resource_type_ambiguous")
    if not source_type:
        flags.append("source_type_unsupported")
    if not link_type:
        flags.append("catalog_link_type_missing_or_uncertain")
    if staff_intent_status == "not_supported_by_explicit_source_action":
        if (
            decision.get("staff_intent_review_status") is not None
            and decision.get("staff_intent_review_status") != "not_applicable_confirmed"
        ):
            raise PreparationError("Staff-intent review status is invalid.")
        if decision.get("staff_intent_review_status") == "not_applicable_confirmed":
            staff_intent_status = "reviewer_confirmed_not_applicable"
        else:
            flags.append("staff_intent_not_supported_by_source")
    if not tree_paths:
        flags.append("tree_mapping_needed")
    if any(match["match_type"] in ("url", "approved_url") for match in duplicates):
        flags.append("exact_url_duplicate")
    if any("exact_title" in match["match_type"] or "near_title" in match["match_type"] for match in duplicates):
        flags.append("possible_title_duplicate")
    if any("near_title" in match["match_type"] for match in duplicates):
        flags.append("near_duplicate_title")
    if any("exact_title" in match["match_type"] for match in duplicates):
        flags.append("exact_duplicate_title")

    flags.extend(_audit_decision_metadata(candidate, decision))
    flags.extend(audit_mapping_flags(candidate, decision, body))
    candidate_flags = candidate.get("review_flags", [])
    if isinstance(candidate_flags, str):
        candidate_flags = [candidate_flags]
    if isinstance(candidate_flags, list):
        flags.extend(candidate_flags)
    if title_mismatch:
        flags.append("markdown_frontmatter_title_mismatch")
    flags = sorted(set(str(flag) for flag in flags if flag))

    duplicate_blocked = any(
        match["match_type"] in ("url", "approved_url") for match in duplicates
    )
    publication_blockers, publication_warnings = classify_publication_flags(
        flags, link_verification
    )
    if duplicate_blocked:
        status = "blocked"
    elif publication_blockers:
        status = "needs_review"
    else:
        status = "ready"

    description_provenance = {
        "status": "source_supported_extract" if description else "missing",
        "source_path": candidate["local_document_path"],
        "method": description_method,
    }
    if description and description_method.startswith("summary"):
        description_provenance["status"] = "source_supported_structural_summary"
    if "description" in reviewed_metadata:
        description_provenance = {
            "status": "reviewer_confirmed_source_backed",
            "source_path": candidate["local_document_path"],
            "method": "reviewer-confirmed description with parsed-source evidence",
            "source_excerpt": reviewed_metadata["description"]["source_excerpt"],
        }
    keyword_provenance = {
        "status": "inferred_suggestion" if keywords else "missing",
        "source_fields": ["title", "parsed_document_text"],
        "method": "deterministic title-first terms and document frequency",
    }
    if "keywords" in reviewed_metadata:
        keyword_provenance = {
            "status": "reviewer_confirmed_source_terms",
            "source_fields": ["title", "parsed_document_text"],
            "method": "reviewer-confirmed keywords validated against source terms",
        }
    metadata_provenance = {
        "description": description_provenance,
        "description_draft": {
            "status": "source_title_draft" if description_draft else "not_available",
            "source_fields": ["title", "source_url"] if description_draft else [],
            "requires_human_review": bool(description_draft),
        },
        "keywords": keyword_provenance,
        "staff_intent": {
            "status": staff_intent_status,
            "source_path": candidate["local_document_path"] if staff_intent else "",
        },
        "resource_type": {
            "status": "inferred_suggestion" if resource_type else "missing",
            "basis": resource_type_basis,
        },
        "source_type": {
            "status": "inferred_suggestion" if source_type else "missing",
            "basis": source_type_basis,
        },
        "link_type": {
            "status": (
                "saved_review_decision"
                if isinstance(link_type_value, str) and link_type_value
                else (
                    "inferred_from_url_and_document_type"
                    if link_type and inferred_link_type_basis
                    else "missing_or_uncertain"
                )
            ),
            "reviewer_basis": decision.get("link_type_source", ""),
            "inference_basis": inferred_link_type_basis,
        },
    }

    return {
        "id": candidate_id,
        "title": candidate["title"],
        "description": description,
        "url": url,
        "keywords": keywords,
        "staff_intent": staff_intent,
        "topics": topics,
        "resource_type": resource_type,
        "source": "MPS_Parsed_Content_2026-10-01",
        "source_type": source_type,
        "link_type": link_type,
        "access_note": decision.get("access_note", ""),
        "access_uncertain": (
            decision.get("access_uncertain")
            if isinstance(decision.get("access_uncertain"), bool)
            else None
        ),
        "information_tree_paths": tree_paths,
        "source_provenance": dict(provenance),
        "description_draft": description_draft,
        "review_metadata_suggestions": metadata_suggestions,
        "link_verification": link_verification,
        "automated_link_verification": link_verification,
        "manual_verification": manual_verification,
        "review_status": decision.get("status", ""),
        "preparation_status": status,
        "preparation_flags": flags,
        "publication_blockers": publication_blockers,
        "publication_warnings": publication_warnings,
        "hold_classification": classify_hold_flags(flags, link_verification),
        "duplicate_matches": duplicates,
        "metadata_provenance": metadata_provenance,
    }


def prepare_approved_resources(
    decisions_document,
    candidates_document,
    catalog_document,
    tree_document,
    snapshot_root,
    verification_document=None,
):
    if not isinstance(decisions_document, dict):
        raise PreparationError("Review decisions must be a JSON object.")
    decision_map = decisions_document.get("decisions")
    if not isinstance(decision_map, dict):
        raise PreparationError("Review decisions must contain a decisions object.")
    candidates = _items(candidates_document, "candidates", "Candidates")
    catalog_resources = _items(catalog_document, "resources", "Catalog")
    available_paths = tree_paths_from_document(tree_document)
    verification_map = {}
    if verification_document is not None:
        verification_results = _items(
            verification_document, "results", "Link verification"
        )
        for item in verification_results:
            if not isinstance(item, dict):
                continue
            candidate_id = item.get("candidate_id")
            if not isinstance(candidate_id, str):
                continue
            if candidate_id in verification_map:
                raise PreparationError(
                    "Link verification contains duplicate candidate IDs."
                )
            verification_map[candidate_id] = item

    candidate_map = {}
    duplicate_candidate_ids = set()
    for candidate in candidates:
        if not isinstance(candidate, dict) or not candidate.get("candidate_id"):
            continue
        candidate_id = candidate["candidate_id"]
        if not isinstance(candidate_id, str):
            continue
        if candidate_id in candidate_map:
            duplicate_candidate_ids.add(candidate_id)
        candidate_map[candidate_id] = candidate

    approved = [
        (key, decision)
        for key, decision in decision_map.items()
        if isinstance(decision, dict) and decision.get("status") == "approved"
    ]
    records = []
    blocked_records = []
    for candidate_id, decision in approved:
        if candidate_id in duplicate_candidate_ids:
            blocked_records.append({
                "candidate_id": candidate_id,
                "reasons": ["duplicate_candidate_id_in_candidate_input"],
            })
            continue
        candidate = candidate_map.get(candidate_id)
        if candidate is None:
            blocked_records.append({
                "candidate_id": candidate_id,
                "reasons": ["approved_candidate_missing_from_candidate_input"],
            })
            continue
        try:
            validate_candidate_id(candidate_id)
            provenance = _validate_provenance(candidate_id, candidate, decision)
            source_path, raw_text, body, frontmatter, title_mismatch = _source_document(
                candidate, provenance, snapshot_root
            )
            if is_privacy_flagged(candidate):
                blocked_records.append({
                    "candidate_id": candidate_id,
                    "reasons": ["candidate_privacy_flagged"],
                })
                continue
            full_document_flags = privacy_flags(
                candidate.get("title", ""),
                candidate.get("source_url", ""),
                candidate.get("document_type", ""),
                raw_text,
            )
            sensitive_identifier_field = bool(
                SENSITIVE_IDENTIFIER_FIELD.search(raw_text)
            )
            if full_document_flags or sensitive_identifier_field:
                blocked_records.append({
                    "candidate_id": candidate_id,
                    "reasons": [
                        "source_document_privacy_or_sensitive_information_flagged"
                    ],
                })
                continue

            expected_id = stable_candidate_id(
                candidate["source_url"],
                candidate["title"],
                hashlib.sha256(body.encode("utf-8")).hexdigest(),
                reserved_ids={
                    str(resource.get("id", ""))
                    for resource in catalog_resources
                    if str(resource.get("id", "")) != candidate_id
                },
            )
            if candidate_id != expected_id:
                raise PreparationError("Candidate ID does not match its source URL, title, and document.")

            record = _build_record(
                candidate_id,
                candidate,
                decision,
                provenance,
                body,
                frontmatter,
                title_mismatch,
                available_paths,
                catalog_resources,
                decision_map,
                verification_map,
            )
            if any(
                resource.get("id") == candidate_id
                for resource in catalog_resources
                if isinstance(resource, dict)
            ):
                record["preparation_status"] = "blocked"
                record["preparation_flags"].append("resource_id_already_exists_in_catalog")
            records.append(record)
        except PreparationError as error:
            blocked_records.append({
                "candidate_id": candidate_id,
                "reasons": [str(error)],
            })

    summary = summarize_preparation(records, blocked_records, len(approved))
    return {
        "schema_version": "1.0",
        "preparation_mode": "read_only",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        "records": records,
        "blocked_records": blocked_records,
    }


def summarize_preparation(records, blocked_records, approved_count):
    counts = Counter(record.get("preparation_status", "needs_review") for record in records)
    counts["blocked"] += len(blocked_records)
    hold_category_counts = Counter(
        {
            "mechanical_metadata": 0,
            "source_backed_metadata": 0,
            "mapping_requires_human_review": 0,
            "access_verification": 0,
            "privacy_duplicate_source_integrity": 0,
        }
    )
    verification_states = Counter()
    for record in records:
        if record.get("preparation_status") == "needs_review":
            hold_category_counts.update(record.get("hold_classification", {}).keys())
    for record in records:
        state = record.get("link_verification", {}).get("verification_state")
        if state:
            verification_states[state] += 1
    source_supported_staff_intents = sum(
        record.get("metadata_provenance", {})
        .get("staff_intent", {})
        .get("status")
        == "source_supported_extract"
        for record in records
    )
    description_drafts = sum(bool(record.get("description_draft")) for record in records)
    review_metadata_suggestions = sum(
        bool(record.get("review_metadata_suggestions")) for record in records
    )
    manual_verified = sum(
        bool(record.get("manual_verification", {}).get("expected_resource_confirmed"))
        for record in records
    )
    return {
        "approved_decisions": approved_count,
        "prepared_records": len(records),
        "ready": counts["ready"],
        "needs_review": counts["needs_review"],
        "blocked": counts["blocked"],
        "privacy_excluded": sum(
            any(
                "privacy" in reason or "sensitive_information" in reason
                for reason in item.get("reasons", [])
            )
            for item in blocked_records
        ),
        "exact_url_duplicates": sum(
            "exact_url_duplicate" in record.get("preparation_flags", [])
            for record in records
        ),
        "possible_title_duplicates": sum(
            "possible_title_duplicate" in record.get("preparation_flags", [])
            for record in records
        ),
        "hold_category_counts": dict(sorted(hold_category_counts.items())),
        "publication_blocker_count": sum(
            len(record.get("publication_blockers", [])) for record in records
        ),
        "publication_warning_count": sum(
            len(record.get("publication_warnings", [])) for record in records
        ),
        "verification_states": dict(sorted(verification_states.items())),
        "source_supported_staff_intents": source_supported_staff_intents,
        "description_drafts": description_drafts,
        "review_metadata_suggestions": review_metadata_suggestions,
        "manual_verified_resources": manual_verified,
    }


def _md(value):
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def render_report(prepared):
    summary = prepared["summary"]
    lines = [
        "# Approved resource preparation report",
        "",
        "Read-only preflight; no catalog, tree, or saved review decision was changed.",
        "",
        "## Summary",
        "",
        "- Approved decisions: {}".format(summary["approved_decisions"]),
        "- Ready for publication review: {}".format(summary["ready"]),
        "- Needs review: {}".format(summary["needs_review"]),
        "- Blocked: {}".format(summary["blocked"]),
        "- Privacy-excluded: {}".format(summary["privacy_excluded"]),
        "- Exact URL duplicates: {}".format(summary["exact_url_duplicates"]),
        "- Possible title duplicates: {}".format(summary["possible_title_duplicates"]),
        "- Source-supported staff intents extracted: {}".format(
            summary["source_supported_staff_intents"]
        ),
        "- Title-based description drafts for confirmation: {}".format(
            summary["description_drafts"]
        ),
        "- Reviewer metadata suggestion sets: {}".format(
            summary["review_metadata_suggestions"]
        ),
        "- Manually verified expected resources: {}".format(
            summary.get("manual_verified_resources", 0)
        ),
        "- Publication blocker flags: {}".format(
            summary.get("publication_blocker_count", 0)
        ),
        "- Non-blocking warning flags: {}".format(
            summary.get("publication_warning_count", 0)
        ),
        "- Hold categories may overlap; see the per-candidate classifications below.",
        "",
        "Descriptions are source extracts or summaries of the local parsed snapshot, not live-source verification. Keywords, resource types, source types, and inferred link types are identified in `metadata_provenance`. Automated URL checks remain in `automated_link_verification` / `link_verification`; manual reviewer evidence is separate in `manual_verification`.",
        "Optional metadata and access warnings are preserved without independently holding publication. Existing topics and tree paths are unchanged. No saved decision, catalog record, or tree mapping is changed.",
        "Optional mapping warnings identify additional discovery paths that were not added; the human-approved assignments remain unchanged.",
    ]
    if summary.get("hold_category_counts"):
        lines.extend(["", "## Preparation flag categories", ""])
        lines.append("Category counts overlap; publication blockers and warnings are distinguished in each record.")
        lines.append(
            "Access-verification entries are warnings and do not independently block preparation."
        )
        lines.append("")
        for category, count in summary["hold_category_counts"].items():
            lines.append("- {}: {}".format(category.replace("_", " "), count))
        verification_states = summary.get("verification_states", {})
        if verification_states:
            lines.extend(["", "URL verification states for prepared approvals:"])
            for state, count in verification_states.items():
                lines.append("- {}: {}".format(state, count))
        lines.extend([
            "",
            "An HTTP 403 is recorded as access-restricted, not not-found. A Google viewer HTTP 200/206 does not establish that the document is accessible or that its identity is verified.",
            "",
            "| Candidate ID | Title | Preparation status | Blocking reasons | Non-blocking warnings |",
            "|---|---|---|---|---|",
        ])
        for record in sorted(
            (
                item for item in prepared["records"]
                if item["preparation_status"] != "ready"
            ),
            key=lambda item: item["id"],
        ):
            lines.append(
                "| {} | {} | {} | {} | {} |".format(
                    _md(record["id"]),
                    _md(record.get("title")),
                    _md(record["preparation_status"]),
                    _md(", ".join(record.get("publication_blockers", [])) or "none"),
                    _md(", ".join(record.get("publication_warnings", [])) or "none"),
                )
            )
    draft_records = [
        record for record in prepared["records"]
        if record.get("description_draft") or record.get("review_metadata_suggestions")
    ]
    if draft_records:
        lines.extend([
            "",
            "## Deterministic drafts for reviewer confirmation",
            "",
            "These suggestions do not change saved decisions, approved mappings, or preparation status.",
            "",
            "| Candidate ID | Title | Description draft | Review metadata suggestions |",
            "|---|---|---|---|",
        ])
        for record in sorted(draft_records, key=lambda item: item["id"]):
            suggestions = record.get("review_metadata_suggestions", {})
            rendered_suggestions = []
            link_suggestion = suggestions.get("link_type")
            if link_suggestion:
                rendered_suggestions.append(
                    "link_type={}".format(link_suggestion["value"])
                )
            access_suggestion = suggestions.get("access")
            if access_suggestion:
                rendered_suggestions.append(
                    "access_uncertain={}".format(
                        access_suggestion["access_uncertain"]
                    )
                )
            if "outdated_warning" in suggestions:
                rendered_suggestions.append("outdated_warning=review required")
            lines.append(
                "| {} | {} | {} | {} |".format(
                    _md(record["id"]),
                    _md(record.get("title")),
                    _md(record.get("description_draft")),
                    _md(", ".join(rendered_suggestions) or "none"),
                )
            )
    by_status = defaultdict(list)
    for record in prepared["records"]:
        by_status[record["preparation_status"]].append(record)
    for status, heading in (
        ("ready", "Ready"),
        ("needs_review", "Needs review"),
        ("blocked", "Blocked"),
    ):
        lines.extend(["", "## {} ({})".format(heading, len(by_status[status]))])
        if status == "blocked":
            lines.append("")
            lines.append("Privacy-flagged records are not listed here by title or source URL.")
        if not by_status[status]:
            lines.extend(["", "None."])
            continue
        lines.extend([
            "",
            "| Candidate ID | Title | URL | Blocking reasons | Non-blocking warnings |",
            "|---|---|---|---|---|",
        ])
        for record in sorted(by_status[status], key=lambda item: item["id"]):
            lines.append(
                "| {} | {} | {} | {} | {} |".format(
                    _md(record["id"]),
                    _md(record.get("title")),
                    _md(record.get("url")),
                    _md(", ".join(record.get("publication_blockers", [])) or "none"),
                    _md(", ".join(record.get("publication_warnings", [])) or "none"),
                )
            )
    if prepared["blocked_records"]:
        lines.extend(["", "## Blocked input records", ""])
        lines.append("| Candidate ID | Reason |")
        lines.append("|---|---|")
        for record in prepared["blocked_records"]:
            lines.append(
                "| {} | {} |".format(
                    _md(record.get("candidate_id")),
                    _md(", ".join(record.get("reasons", []))),
                )
            )
    return "\n".join(lines) + "\n"


def _atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(text)
            stream.flush()
        temporary_path.replace(path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def write_outputs(prepared, output_dir=OUTPUT_DIR):
    output_dir = Path(output_dir)
    json_path = output_dir / "prepared_approved_resources.json"
    report_path = output_dir / "approval_preparation_report.md"
    _atomic_write(
        json_path,
        json.dumps(prepared, ensure_ascii=False, indent=2) + "\n",
    )
    _atomic_write(report_path, render_report(prepared))
    return json_path, report_path


def run():
    required = (
        DECISIONS_PATH,
        CANDIDATES_PATH,
        CATALOG_PATH,
        TREE_PATH,
        SNAPSHOT_ROOT / "manifest.csv",
        SNAPSHOT_ROOT / "contexts",
    )
    for path in required:
        if not path.exists():
            raise FileNotFoundError("Required preparation input not found: {}".format(path))
    prepared = prepare_approved_resources(
        read_json(DECISIONS_PATH),
        read_json(CANDIDATES_PATH),
        read_json(CATALOG_PATH),
        read_json(TREE_PATH),
        SNAPSHOT_ROOT,
        read_json(VERIFICATION_PATH) if VERIFICATION_PATH.exists() else None,
    )
    json_path, report_path = write_outputs(prepared)
    summary = prepared["summary"]
    print(
        "Approvals: {approved_decisions}; ready: {ready}; needs review: {needs_review}; "
        "blocked: {blocked}.".format(**summary)
    )
    print("Prepared metadata: {}".format(json_path))
    print("Preparation report: {}".format(report_path))
    return prepared


if __name__ == "__main__":
    try:
        run()
    except (OSError, PreparationError, ValueError) as error:
        print("Resource preparation failed: {}".format(error), file=sys.stderr)
        raise SystemExit(1)
