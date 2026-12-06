"""Terminal review workflow for generated MPS resource candidates."""

import argparse
import difflib
import hashlib
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .build_resource_candidates import normalize_title, privacy_flags


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CANDIDATES = ROOT / "resource_candidate_discovery_output" / "resource_candidates.json"
DEFAULT_DISCOVERY_SUMMARY = ROOT / "resource_candidate_discovery_output" / "discovery_summary.json"
DEFAULT_CATALOG = ROOT / "resource_catalog_candidate.json"
DEFAULT_TREE = ROOT / "information_tree.json"
DEFAULT_DECISIONS = ROOT / "resource_candidate_discovery_output" / "review_decisions.json"
DEFAULT_PRIORITY_REPORT = ROOT / "resource_candidate_discovery_output" / "review_priority_report.md"
DEFAULT_QUESTIONABLE_REPORT = (
    ROOT / "resource_candidate_discovery_output" / "review_questionable_candidates.md"
)
DEFAULT_REVIEW_BATCH = (
    ROOT / "resource_candidate_discovery_output" / "review_batch_proposals.json"
)
DEFAULT_REVIEW_BATCH_REPORT = (
    ROOT / "resource_candidate_discovery_output" / "review_batch_report.md"
)
DEFAULT_SNAPSHOT_ROOT = ROOT / "data" / "MPS_Parsed_Content_2026-10-01"
DEFAULT_VERIFICATION = (
    ROOT / "resource_candidate_discovery_output" / "resource_link_verification.json"
)
REVIEW_BATCH_TYPES = (
    "forms",
    "handbooks",
    "staff_tools",
    "calendars",
    "department_resources",
    "staff_directories",
    "procedures",
    "guides",
    "policies",
)
TOPIC_EVIDENCE = {
    "Students": re.compile(r"\b(students?|pupils?|learners?)\b", re.I),
    "Academics": re.compile(
        r"\b(curriculum|academic|assessment|course|learning|instruction|"
        r"teaching|classroom)\b",
        re.I,
    ),
    "Activities & Athletics": re.compile(
        r"\b(athletic|fine arts|performing arts|sports physical|"
        r"sports participation|student activities|school activities|"
        r"activity forms?|club activities)\b",
        re.I,
    ),
    "Attendance": re.compile(r"\b(attendance|absences?|tard(y|ies))\b", re.I),
    "Enrollment": re.compile(
        r"\b(enroll(?:ment)?|registration|register|transfer student)\b",
        re.I,
    ),
    "Health & Wellness": re.compile(
        r"\b(health|wellness|medical|nursing|mental health)\b",
        re.I,
    ),
    "Families": re.compile(r"\b(families|parents?|guardians?)\b", re.I),
    "Staff": re.compile(
        r"\b(staff|employees?|teachers?|administrators?|payroll|"
        r"human resources)\b",
        re.I,
    ),
    "Departments": re.compile(
        r"\b(department resources?|department services?|department of)\b",
        re.I,
    ),
    "Policies & Forms": re.compile(
        r"\b(forms?|applications?|handbooks?|polic(?:y|ies)|"
        r"procedures?|guidelines?)\b",
        re.I,
    ),
    "District Information": re.compile(
        r"\b(board of education|district[- ]wide|school district)\b",
        re.I,
    ),
}
INSTRUCTIONAL_MATERIAL_TITLE = re.compile(
    r"\b(worksheet|homework|quiz|practice problems?|filled[- ]in notes|"
    r"day\s+\d+\s+ws|lesson plan)\b",
    re.I,
)
PARTNER_APPLICATION_TITLE = re.compile(
    r"\bpartners? for education\b.*\bapplication\b",
    re.I,
)
BATCH_TYPE_BONUS = {
    "handbooks": 40,
    "staff_tools": 38,
    "calendars": 32,
    "department_resources": 30,
    "staff_directories": 25,
    "procedures": 22,
    "forms": 20,
    "guides": 16,
    "policies": 10,
}
HIGH_VALUE_BATCH_SIGNAL = re.compile(
    r"\b(attendance|enrollment|registration|payroll|benefits|handbook|"
    r"calendar|transportation|staff portal|employee access|department services)\b",
    re.I,
)
FORM_ACTION_SIGNAL = re.compile(
    r"\b(submit|complete|return|register|enroll|request|apply)\b",
    re.I,
)
BATCH_KEYWORD_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "for",
    "from", "has", "have", "in", "into", "is", "it", "its", "may", "of",
    "on", "or", "that", "the", "their", "this", "to", "was", "were", "will",
    "with", "you", "your",
}
TREE_PATH_STOP_WORDS = {
    "a", "an", "and", "for", "in", "of", "on", "the", "to", "with",
    "activities", "athletics", "district", "general", "information",
    "links", "link", "page", "policy", "policies", "program", "programs",
    "resource", "resources", "school", "schools", "service", "services",
    "staff", "student", "students", "support", "tool", "tools",
}
TREE_PATH_EVIDENCE = {
    "attendance reporting": re.compile(
        r"\b(attendance\s+(?:reports?|reporting)|report(?:ing)?\s+attendance)\b",
        re.I,
    ),
    "student conduct": re.compile(
        r"\b(student conduct|student discipline|discipline of students|"
        r"standards for student conduct|student disciplinary rules)\b",
        re.I,
    ),
    "fine arts activities": re.compile(
        r"\bfine arts\s+(?:events?|performances?|activities)\b",
        re.I,
    ),
}
GRADE_SCOPE = re.compile(
    r"\b(?:(?P<ordinal>[1-9])(?:st|nd|rd|th)\s+grade|grade\s+(?P<plain>[1-9]))\b",
    re.I,
)

ALLOWED_TOPICS = (
    "Students",
    "Academics",
    "Activities & Athletics",
    "Attendance",
    "Enrollment",
    "Health & Wellness",
    "Families",
    "Staff",
    "Departments",
    "Policies & Forms",
    "District Information",
)

RESOURCE_TYPE_WEIGHTS = {
    "forms": 18,
    "handbooks": 18,
    "staff_tools": 12,
    "calendars": 15,
    "procedures": 14,
    "guides": 11,
    "department_resources": 9,
    "staff_directories": 7,
    "policies": -4,
}
PRIORITY_BANDS = (
    ("P1", 36),
    ("P2", 22),
    ("P3", 8),
    ("P4", -float("inf")),
)
TREE_TOPIC_STOP_WORDS = {
    "a", "an", "and", "for", "in", "of", "on", "the", "to", "with",
    "activities", "athletics", "district", "general", "information",
    "links", "link", "page", "policy", "policies", "program", "programs",
    "resource", "resources", "school", "schools", "service", "services",
    "staff", "student", "students", "support", "tool", "tools",
}
STAFF_TOOL_TITLE = re.compile(
    r"\b(portal|application|software|login|system|tool|dashboard|launchpad|access center)\b",
    re.I,
)
NUMBERED_POLICY_TITLE = re.compile(r"^\s*\d{4}(?:\.\d+)?(?:\s*[:\-–]\s*|\s)", re.I)
POLICY_PROSE = re.compile(r"\b(policy|regulation|shall|must|prohibited)\b", re.I)

PRIVACY_FLAG = re.compile(
    r"privacy|sensitive|student_sensitive|student.?photo|credential|"
    r"image_document_manual_review",
    re.I,
)
SENSITIVE_TITLE = re.compile(
    r"\b(student|pupil|child|children)\b.{0,50}\b("
    r"record|grade|address|phone|email|health|medical|iep|504|roster|"
    r"photo|picture|login|password|attendance)\b|"
    r"\b(passwords?|credentials?|student roster|class roster|student photos?)\b",
    re.I,
)
SENSITIVE_EXCERPT = re.compile(
    r"\b(student|pupil|child|children)\b.{0,70}\b("
    r"grade|address|phone number|email address|medical|diagnosis|"
    r"iep|504|roster|password|login credentials)\b",
    re.I,
)
SECRET_EXCERPT = re.compile(
    r"\b(password|passcode|secret|api key|access token)\s*[:=]\s*\S+",
    re.I,
)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


class DuplicateApprovalError(ValueError):
    """Raised when approval needs an explicit distinct-resource confirmation."""


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Review generated resource candidates without changing the catalog or tree."
    )
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--discovery-summary", type=Path, default=DEFAULT_DISCOVERY_SUMMARY)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--tree", type=Path, default=DEFAULT_TREE)
    parser.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    parser.add_argument("--summary", action="store_true", help="Print status counts and exit.")
    parser.add_argument(
        "--generate-reports",
        action="store_true",
        help="Write priority and duplicate/outdated/questionable reports without changing decisions.",
    )
    parser.add_argument("--report-limit", type=int, default=40)
    parser.add_argument(
        "--generate-batch",
        action="store_true",
        help="Create a source-backed, human-review-only proposal batch without changing decisions.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=75,
        help="Maximum number of safe proposals to include (1-100; default: 75).",
    )
    parser.add_argument(
        "--batch-file",
        type=Path,
        help="Review only candidate IDs from a previously generated proposal batch.",
    )
    parser.add_argument(
        "--sort",
        choices=("priority", "candidate-id"),
        default="priority",
        help="Review highest priority first by default.",
    )
    parser.add_argument("--priority-tier", choices=("P1", "P2", "P3", "P4"))
    parser.add_argument("--topic", choices=ALLOWED_TOPICS)
    parser.add_argument(
        "--unmapped-tree-topic",
        help="Filter to candidates with content-supported suggestions for this unmapped tree topic or full path.",
    )
    parser.add_argument("--resource-type", help="Filter by candidate type, such as forms or staff_tools.")
    parser.add_argument(
        "--manual-classification",
        action="store_true",
        help="Filter to candidates missing a broad topic or tree placement.",
    )
    parser.add_argument(
        "--edited-pending",
        action="store_true",
        help="Review only candidates with saved assignment edits that remain pending.",
    )
    parser.add_argument(
        "--edit-approval",
        metavar="CANDIDATE_ID",
        help="Correct metadata or mappings for one already-approved candidate without re-approving it.",
    )
    parser.add_argument(
        "--edit-approvals",
        action="store_true",
        help="Review approved candidates currently held by preparation; approval status is preserved.",
    )
    parser.add_argument(
        "--edit-metadata",
        action="store_true",
        help="Also prompt for optional descriptions and keywords in approved-resource correction mode.",
    )
    parser.add_argument(
        "--snapshot-root",
        type=Path,
        default=DEFAULT_SNAPSHOT_ROOT,
        help="Parsed source snapshot used when regenerating approved-resource preparation.",
    )
    parser.add_argument(
        "--verification",
        type=Path,
        default=DEFAULT_VERIFICATION,
        help="Automated link-verification results, kept separate from manual verification.",
    )
    parser.add_argument(
        "--revisit-skipped",
        action="store_true",
        help="Include previously skipped candidates in the interactive review.",
    )
    parser.add_argument("--limit", type=int, help="Stop after reviewing this many candidates.")
    return parser.parse_args(argv)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise OSError("Unable to read {}: {}".format(path, error)) from error
    except json.JSONDecodeError as error:
        raise ValueError("Invalid JSON in {}: {}".format(path, error)) from error


def normalize_url(value):
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value.casefold()
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/",
            parsed.query,
            "",
        )
    )


def load_candidates(path):
    document = read_json(path)
    candidates = document.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Candidate JSON must contain a candidates array.")
    seen_ids = set()
    for candidate in candidates:
        if not isinstance(candidate, dict) or not candidate.get("candidate_id"):
            raise ValueError("Every candidate must be an object with a candidate_id.")
        candidate_id = candidate["candidate_id"]
        if candidate_id in seen_ids:
            raise ValueError("Duplicate candidate_id in input: {}".format(candidate_id))
        seen_ids.add(candidate_id)
    return candidates


def load_catalog_resources(path):
    document = read_json(path)
    resources = document.get("resources")
    if not isinstance(resources, list):
        raise ValueError("Resource catalog JSON must contain a resources array.")
    return [resource for resource in resources if isinstance(resource, dict)]


def load_tree_topics(path):
    tree = read_json(path)
    paths = {}
    for category in tree.get("categories", []):
        for child in category.get("children", []):
            for topic in child.get("topics", []):
                tree_path = " > ".join(
                    (category["label"], child["label"], topic["label"])
                )
                paths[tree_path] = topic
    if not paths:
        raise ValueError("Information tree contains no selectable topic paths.")
    return paths


def load_tree_paths(path):
    return sorted(load_tree_topics(path))


def unmapped_tree_topics(tree_topics):
    return {
        path: topic
        for path, topic in tree_topics.items()
        if not topic.get("resource_ids")
        or topic.get("coverage") == "needs_source_mapping"
    }


def reference_date_from_summary(summary):
    value = summary.get("generated_at_utc")
    if not value:
        raise ValueError(
            "Discovery summary must include generated_at_utc for reproducible prioritization."
        )
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except (AttributeError, ValueError) as error:
        raise ValueError("Discovery summary generated_at_utc is invalid.") from error


def validate_topics(topics):
    if not isinstance(topics, list):
        raise ValueError("Topics must be provided as a list.")
    invalid = [topic for topic in topics if topic not in ALLOWED_TOPICS]
    if invalid:
        raise ValueError(
            "Unsupported topic assignment(s): {}. General is a search mode, not a resource topic."
            .format(", ".join(str(topic) for topic in invalid))
        )
    if len(topics) != len(set(topics)):
        raise ValueError("Topic assignments cannot contain duplicates.")
    return list(topics)


def validate_tree_paths(paths, available_paths):
    if not isinstance(paths, list):
        raise ValueError("Tree paths must be provided as a list.")
    invalid = [path for path in paths if path not in available_paths]
    if invalid:
        raise ValueError(
            "Tree path(s) are not present in information_tree.json: {}".format(
                "; ".join(str(path) for path in invalid)
            )
        )
    if len(paths) != len(set(paths)):
        raise ValueError("Tree path assignments cannot contain duplicates.")
    return list(paths)


def validate_candidate_suggestions(candidates, available_paths):
    for candidate in candidates:
        validate_topics(candidate.get("suggested_topics", []))
        validate_tree_paths(
            candidate.get("suggested_tree_paths", []),
            available_paths,
        )


def is_privacy_flagged(candidate):
    if (candidate.get("document_type") or "").casefold() == "md_images":
        return True
    flags = []
    for field in ("review_flags", "privacy_flags"):
        value = candidate.get(field, [])
        if isinstance(value, str):
            flags.append(value)
        elif isinstance(value, list):
            flags.extend(value)
    if any(PRIVACY_FLAG.search(str(flag)) for flag in flags):
        return True
    status = str(candidate.get("privacy_status", "")).casefold()
    if status and status not in ("clear", "none", "not_flagged"):
        return True
    title = candidate.get("title", "")
    excerpt = candidate.get("evidence_excerpt", "")
    return bool(
        SENSITIVE_TITLE.search(title)
        or SENSITIVE_EXCERPT.search(excerpt)
        or SECRET_EXCERPT.search(excerpt)
    )


def candidate_link_type(candidate, catalog_resources):
    url_key = normalize_url(candidate.get("source_url", ""))
    for resource in catalog_resources:
        if normalize_url(resource.get("url", "")) != url_key or not url_key:
            continue
        raw_type = str(resource.get("link_type", "")).casefold()
        if "direct" in raw_type:
            return "direct destination", "catalog link_type: {}".format(resource["link_type"])
        if "hub" in raw_type or "source_page" in raw_type:
            return "hub page", "catalog link_type: {}".format(resource["link_type"])
        return "uncertain link", "catalog link_type: {}".format(resource.get("link_type", "unspecified"))

    url = candidate.get("source_url", "")
    parsed = urlsplit(url)
    host = parsed.netloc.casefold()
    path = parsed.path.casefold()
    document_type = (candidate.get("document_type") or "").casefold()
    if (
        document_type in ("md_pdf", "md_drive", "md_office", "md_calendar")
        or re.search(r"\.(pdf|docx?|xlsx?|pptx?)(?:$|/)", path)
        or host in ("docs.google.com", "drive.google.com", "calendar.google.com")
    ):
        return "direct destination", "inferred from the source document URL/type"

    title_and_path = "{} {}".format(candidate.get("title", ""), path).casefold()
    if re.search(r"\b(hub|directory|directories|link(s)?|resources)\b", title_and_path):
        return "hub page", "inferred from title/path; not independently verified"
    if "policies" in candidate.get("candidate_types", []) and "/board/policies/" in path:
        return "direct destination", "inferred from the policy page URL"
    return "uncertain link", "destination type is not established by available metadata"


def access_status(candidate, catalog_resources):
    url_key = normalize_url(candidate.get("source_url", ""))
    for resource in catalog_resources:
        if normalize_url(resource.get("url", "")) == url_key and url_key:
            note = (resource.get("access_note") or "").strip()
            verification_note = (resource.get("verification_note") or "").strip()
            if note or verification_note:
                uncertain = bool(
                    re.search(
                        r"not tested|not verified|may require|may be required|"
                        r"authentication|sign.?in|unknown|uncertain",
                        note + " " + verification_note,
                        re.I,
                    )
                )
                if note and verification_note:
                    note = "{} Verification: {}".format(note, verification_note)
                elif not note:
                    note = "No access note. Verification: {}".format(verification_note)
                return note, uncertain
    host = urlsplit(candidate.get("source_url", "")).netloc.casefold()
    if host.endswith("google.com"):
        return (
            "Not verified; this Google-hosted item may require sign-in or sharing permission.",
            True,
        )
    return "Access requirements were not independently verified.", True


def is_potentially_outdated(candidate, reference_date=None):
    flags = candidate.get("review_flags", [])
    if isinstance(flags, str):
        flags = [flags]
    if any("dated_resource_may_be_outdated" in str(flag) for flag in flags):
        return True
    title = candidate.get("title", "")
    range_match = re.search(
        r"\b((?:19|20)\d{2})[-–/](\d{2}|(?:19|20)\d{2})\b",
        title,
    )
    if range_match:
        start = int(range_match.group(1))
        end_text = range_match.group(2)
        end = int(end_text) if len(end_text) == 4 else (start // 100) * 100 + int(end_text)
        if end < start:
            end += 100
        reference_date = reference_date or date.today()
        return end < reference_date.year or (
            end == reference_date.year and reference_date.month >= 8
        )
    years = [int(year) for year in YEAR.findall(title)]
    reference_date = reference_date or date.today()
    return bool(years and max(years) < reference_date.year - 1)


def _normalized_words(value):
    return re.findall(r"[a-z0-9]+", str(value or "").casefold())


def content_supported_unmapped_paths(candidate, unmapped_topics):
    suggested_paths = set(candidate.get("suggested_tree_paths", []))
    evidence_words = set(_normalized_words(candidate.get("evidence_excerpt", "")))
    supported = []
    for path, topic in unmapped_topics.items():
        if path not in suggested_paths:
            continue
        label = topic.get("label") or path.rsplit(" > ", 1)[-1]
        meaningful_terms = {
            word
            for word in _normalized_words(label)
            if len(word) > 2 and word not in TREE_TOPIC_STOP_WORDS
        }
        if meaningful_terms and meaningful_terms.issubset(evidence_words):
            supported.append(path)
    return sorted(supported)


def catalog_overlap_reasons(candidate, catalog_resources):
    candidate_url = normalize_url(candidate.get("source_url", ""))
    candidate_title = " ".join(_normalized_words(candidate.get("title", "")))
    matches = []
    for resource in catalog_resources:
        same_url = candidate_url and candidate_url == normalize_url(resource.get("url", ""))
        same_title = candidate_title and candidate_title == " ".join(
            _normalized_words(resource.get("title", ""))
        )
        if not (same_url or same_title):
            continue
        identity = resource.get("id") or resource.get("title") or "existing catalog entry"
        match_type = "URL and title" if same_url and same_title else (
            "URL" if same_url else "title"
        )
        matches.append("same normalized {} as {}".format(match_type, identity))
    return sorted(set(matches))


def _candidate_flags(candidate):
    flags = candidate.get("review_flags", [])
    if isinstance(flags, str):
        return [flags]
    return list(flags) if isinstance(flags, list) else []


def priority_tier(score):
    for tier, minimum in PRIORITY_BANDS:
        if score >= minimum:
            return tier
    return "P4"


def assess_candidate_priority(
    candidate,
    catalog_resources,
    unmapped_topics,
    reference_date,
):
    if is_privacy_flagged(candidate):
        return {
            "tier": "BLOCKED",
            "score": None,
            "reasons": ["Privacy review required; candidate is not approvable."],
            "unmapped_tree_paths": [],
            "suggested_unmapped_tree_paths": [],
            "catalog_overlap_reasons": [],
            "outdated": False,
            "manual_classification": False,
            "verification_concern": True,
            "access_uncertain": True,
            "link_type": "privacy blocked",
            "questionable_reasons": ["privacy blocked; separate privacy review required"],
        }

    score = 0
    reasons = []
    questionable = []
    types = candidate.get("candidate_types", [])
    if isinstance(types, str):
        types = [types]
    specific_document_types = {"forms", "handbooks", "calendars"}
    numbered_policy = bool(
        NUMBERED_POLICY_TITLE.search(candidate.get("title", ""))
        and POLICY_PROSE.search(candidate.get("evidence_excerpt", ""))
    )
    board_policy_page = "/board/policies/" in urlsplit(
        candidate.get("source_url", "")
    ).path.casefold()
    policy_signal = "policies" in types or board_policy_page or numbered_policy
    has_specific_document_type = bool(set(types).intersection(specific_document_types))
    specific_types = [
        resource_type
        for resource_type in types
        if resource_type != "policies"
    ]
    scored_types = [
        (RESOURCE_TYPE_WEIGHTS.get(resource_type, 0), resource_type)
        for resource_type in specific_types
    ]
    type_weight, best_type = max(scored_types, default=(0, "unclassified"))
    if policy_signal and not has_specific_document_type:
        type_weight = RESOURCE_TYPE_WEIGHTS["policies"]
        score += type_weight
        reasons.append(
            "policy-like document ({:+}; policy collections are deprioritized)".format(
                type_weight
            )
        )
        if numbered_policy and not board_policy_page and "policies" not in types:
            questionable.append(
                "numbered title and policy language suggest a policy document; verify classification"
            )
    elif type_weight > 0:
        if best_type == "staff_tools" and STAFF_TOOL_TITLE.search(
            candidate.get("title", "")
        ):
            type_weight += 6
            reasons.append("specific staff application/system title (+6)")
        score += type_weight
        reasons.append(
            "specific type {} (+{})".format(
                best_type,
                type_weight - 6 if best_type == "staff_tools" and STAFF_TOOL_TITLE.search(
                    candidate.get("title", "")
                ) else type_weight,
            )
        )
    else:
        reasons.append("no recognized specific resource type (+0)")

    link_type, _ = candidate_link_type(candidate, catalog_resources)
    if link_type == "direct destination":
        score += 8
        reasons.append("direct destination (+8)")
    elif link_type == "hub page":
        score -= 14
        reasons.append("general hub page (-14)")
        questionable.append("hub-page destination; verify the specific resource is present")
    else:
        score -= 4
        reasons.append("destination type uncertain (-4)")
        questionable.append("destination type is uncertain")

    gap_paths = content_supported_unmapped_paths(candidate, unmapped_topics)
    suggested_gap_paths = sorted(
        set(candidate.get("suggested_tree_paths", [])) & set(unmapped_topics)
    )
    if gap_paths:
        score += 30
        reasons.append(
            "document excerpt supports unmapped tree topic(s): {} (+30)".format(
                "; ".join(gap_paths)
            )
        )
    elif set(candidate.get("suggested_tree_paths", [])) & set(unmapped_topics):
        questionable.append(
            "suggested unmapped tree path lacks matching evidence in the document excerpt"
        )

    topics = candidate.get("suggested_topics", [])
    tree_paths = candidate.get("suggested_tree_paths", [])
    if topics:
        score += 4
        reasons.append("valid broad topic assignment (+4)")
    else:
        score -= 4
        reasons.append("missing broad topic assignment (-4)")
        questionable.append("manual broad-topic classification required")
    if tree_paths:
        score += 4
        reasons.append("valid detailed tree placement (+4)")
    else:
        score -= 4
        reasons.append("missing detailed tree placement (-4)")
        questionable.append("manual detailed-tree classification required")

    outdated = is_potentially_outdated(candidate, reference_date)
    if outdated:
        score -= 20
        reasons.append("potentially outdated (-20)")
        questionable.append("potentially outdated; verify current status")

    overlaps = catalog_overlap_reasons(candidate, catalog_resources)
    if overlaps:
        score -= 14
        reasons.append("overlaps existing catalog resource (-14)")
        questionable.extend(overlaps)

    flags = _candidate_flags(candidate)
    if any("identical_content_at_different_url" in str(flag) for flag in flags):
        score -= 7
        reasons.append("identical content noted at another URL (-7)")
        questionable.append("identical content at a different URL; confirm distinct destination")
    if any("shares_catalog_url_but_title_differs" in str(flag) for flag in flags):
        if not overlaps:
            score -= 14
            reasons.append("catalog URL collision flagged (-14)")
        questionable.append("shares a catalog URL with a different title")

    _, access_uncertain = access_status(candidate, catalog_resources)
    verification_concern = link_type == "uncertain link" or access_uncertain
    if access_uncertain:
        score -= 3
        reasons.append("access or verification status uncertain (-3)")
        questionable.append("access requirements or verification are unconfirmed")

    manual_classification = (
        not topics
        or not tree_paths
        or any(
            flag in ("broad_topic_uncertain", "tree_placement_uncertain")
            for flag in flags
        )
    )
    return {
        "tier": priority_tier(score),
        "score": score,
        "reasons": reasons,
        "unmapped_tree_paths": gap_paths,
        "suggested_unmapped_tree_paths": suggested_gap_paths,
        "catalog_overlap_reasons": overlaps,
        "outdated": outdated,
        "manual_classification": manual_classification,
        "verification_concern": verification_concern,
        "access_uncertain": access_uncertain,
        "link_type": link_type,
        "questionable_reasons": sorted(set(questionable)),
    }


def prioritize_candidates(candidates, catalog_resources, unmapped_topics, reference_date):
    return {
        candidate["candidate_id"]: assess_candidate_priority(
            candidate,
            catalog_resources,
            unmapped_topics,
            reference_date,
        )
        for candidate in candidates
    }


def resolve_unmapped_tree_topic(value, unmapped_topics):
    requested = value.strip().casefold()
    matches = [
        path
        for path in unmapped_topics
        if path.casefold() == requested
        or path.rsplit(" > ", 1)[-1].casefold() == requested
    ]
    if not matches:
        raise ValueError("No unmapped information-tree topic matches {!r}.".format(value))
    if len(matches) > 1:
        raise ValueError(
            "Unmapped topic label {!r} is ambiguous; use its full tree path.".format(value)
        )
    return matches[0]


def filter_and_sort_candidates(
    candidates,
    priorities,
    sort_by="priority",
    priority_filter=None,
    topic=None,
    unmapped_tree_topic=None,
    resource_type=None,
    manual_classification=False,
    edited_pending=False,
    decisions=None,
):
    decisions = decisions or {}
    selected = []
    for candidate in candidates:
        assessment = priorities[candidate["candidate_id"]]
        decision = decisions.get(candidate["candidate_id"], {})
        if edited_pending and not has_saved_edits(candidate, decision):
            continue
        if priority_filter and assessment["tier"] != priority_filter:
            continue
        if topic and topic not in candidate.get("suggested_topics", []):
            continue
        if (
            unmapped_tree_topic
            and unmapped_tree_topic
            not in assessment["suggested_unmapped_tree_paths"]
        ):
            continue
        if resource_type and resource_type not in candidate.get("candidate_types", []):
            continue
        if manual_classification and not assessment["manual_classification"]:
            continue
        selected.append(candidate)

    if sort_by == "candidate-id":
        return sorted(selected, key=lambda item: item["candidate_id"])
    if sort_by != "priority":
        raise ValueError("Unsupported review sort order: {}".format(sort_by))
    return sorted(
        selected,
        key=lambda item: (
            assessment_sort_key(priorities[item["candidate_id"]]),
            item["candidate_id"],
        ),
    )


def assessment_sort_key(assessment):
    score = assessment.get("score")
    return (score is None, -(score if score is not None else 0))


def priority_counts(priorities):
    counts = Counter(assessment["tier"] for assessment in priorities.values())
    return {
        tier: counts[tier]
        for tier in ("P1", "P2", "P3", "P4", "BLOCKED")
    }


def classification_counts(candidates, priorities):
    return {
        "suggested_for_unmapped_tree_topics": sum(
            bool(
                priorities[candidate["candidate_id"]][
                    "suggested_unmapped_tree_paths"
                ]
            )
            for candidate in candidates
        ),
        "content_supported_unmapped_tree_suggestions": sum(
            bool(priorities[candidate["candidate_id"]]["unmapped_tree_paths"])
            for candidate in candidates
        ),
        "unmapped_suggestions_without_evidence": sum(
            bool(
                priorities[candidate["candidate_id"]][
                    "suggested_unmapped_tree_paths"
                ]
            )
            and not priorities[candidate["candidate_id"]]["unmapped_tree_paths"]
            for candidate in candidates
        ),
        "missing_topics": sum(not candidate.get("suggested_topics") for candidate in candidates),
        "missing_tree_paths": sum(
            not candidate.get("suggested_tree_paths") for candidate in candidates
        ),
        "missing_topics_or_tree_paths": sum(
            not candidate.get("suggested_topics")
            or not candidate.get("suggested_tree_paths")
            for candidate in candidates
        ),
        "missing_both": sum(
            not candidate.get("suggested_topics")
            and not candidate.get("suggested_tree_paths")
            for candidate in candidates
        ),
        "potentially_duplicate": sum(
            bool(
                priorities[candidate["candidate_id"]]["catalog_overlap_reasons"]
                or any(
                    "identical_content_at_different_url" in str(flag)
                    for flag in _candidate_flags(candidate)
                )
            )
            for candidate in candidates
        ),
        "potentially_outdated": sum(
            priorities[candidate["candidate_id"]]["outdated"]
            for candidate in candidates
        ),
    }


def _markdown_value(value):
    return str(value or "").replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "\\`")


def _candidate_is_questionable(candidate, assessment):
    routine_reasons = {
        "access requirements or verification are unconfirmed",
        "manual broad-topic classification required",
        "manual detailed-tree classification required",
    }
    actionable_reasons = [
        reason
        for reason in assessment["questionable_reasons"]
        if reason not in routine_reasons
    ]
    classification_flags = {"broad_topic_uncertain", "tree_placement_uncertain"}
    additional_flags = [
        flag for flag in _candidate_flags(candidate) if flag not in classification_flags
    ]
    return bool(actionable_reasons or additional_flags)


def write_review_reports(
    candidates,
    priorities,
    reference_date,
    report_limit=40,
    output_dir=ROOT / "resource_candidate_discovery_output",
):
    if report_limit < 1:
        raise ValueError("--report-limit must be positive.")
    ordered = filter_and_sort_candidates(candidates, priorities)
    reviewable = [
        candidate
        for candidate in ordered
        if priorities[candidate["candidate_id"]]["tier"] != "BLOCKED"
    ]
    top_candidates = reviewable[:report_limit]
    counts = priority_counts(priorities)
    priority_lines = [
        "# Candidate review priorities",
        "",
        "Generated deterministically from the candidate file and the discovery-summary date "
        "({}). Scores are triage guidance only; they do not approve resources.".format(
            reference_date.isoformat()
        ),
        "",
        "Candidates by tier: "
        + ", ".join(
            "{} {}".format(tier, counts[tier])
            for tier in ("P1", "P2", "P3", "P4", "BLOCKED")
        ),
        "",
        "The report omits privacy-blocked candidate details. Priority rewards content-supported "
        "unmapped tree gaps and specific destinations, and penalizes hubs, stale resources, "
        "catalog overlap, and uncertain verification.",
        "",
        "## Highest-ranked candidates ({})".format(len(top_candidates)),
        "",
    ]
    for index, candidate in enumerate(top_candidates, 1):
        assessment = priorities[candidate["candidate_id"]]
        flags = _candidate_flags(candidate)
        priority_lines.extend(
            [
                "### {}. {} — {}".format(
                    index,
                    assessment["tier"],
                    _markdown_value(candidate.get("title", "(untitled)")),
                ),
                "",
                "- Candidate ID: `{}`".format(_markdown_value(candidate["candidate_id"])),
                "- Source URL: {}".format(_markdown_value(candidate.get("source_url", ""))),
                "- Document type: {}".format(
                    _markdown_value(candidate.get("document_type", "(unknown)"))
                ),
                "- Suggested broad topics: {}".format(
                    _markdown_value(", ".join(candidate.get("suggested_topics", [])) or "(none)")
                ),
                "- Suggested tree placement: {}".format(
                    _markdown_value("; ".join(candidate.get("suggested_tree_paths", [])) or "(none)")
                ),
                "- Priority score: {}".format(assessment["score"]),
                "- Reason for prioritization: {}".format(
                    _markdown_value("; ".join(assessment["reasons"]))
                ),
                "- Review flags: {}".format(_markdown_value(", ".join(flags) or "(none)")),
                "",
            ]
        )

    questionable = []
    privacy_blocked_ids = []
    counts_by_classification = classification_counts(candidates, priorities)
    access_unverified_count = sum(
        assessment["access_uncertain"]
        for assessment in priorities.values()
        if assessment["tier"] != "BLOCKED"
    )
    for candidate in ordered:
        assessment = priorities[candidate["candidate_id"]]
        if assessment["tier"] == "BLOCKED":
            privacy_blocked_ids.append(candidate["candidate_id"])
        elif _candidate_is_questionable(candidate, assessment):
            questionable.append((candidate, assessment))

    questionable_lines = [
        "# Duplicate, outdated, and questionable candidates",
        "",
        "This report is for manual triage only. It does not merge, reject, approve, or change "
        "candidate records or saved decisions.",
        "",
        "Potentially duplicate: {}; potentially outdated: {}; questionable or unverified: {}.".format(
            counts_by_classification["potentially_duplicate"],
            counts_by_classification["potentially_outdated"],
            len(questionable),
        ),
        "",
        "Unmapped-tree suggestions: {} total; {} supported by document excerpts; {} lack "
        "sufficient excerpt evidence and receive no tree-gap priority bonus.".format(
            counts_by_classification["suggested_for_unmapped_tree_topics"],
            counts_by_classification["content_supported_unmapped_tree_suggestions"],
            counts_by_classification["unmapped_suggestions_without_evidence"],
        ),
        "",
        "Manual classification is needed for {} candidates ({} without broad topics; {} without "
        "tree paths). Access or source verification remains unconfirmed for {} reviewable "
        "candidates; the interactive reviewer will retain that warning.".format(
            counts_by_classification["missing_topics_or_tree_paths"],
            counts_by_classification["missing_topics"],
            counts_by_classification["missing_tree_paths"],
            access_unverified_count,
        ),
        "",
        "## Candidates for manual review",
        "",
    ]
    for candidate, assessment in questionable:
        questionable_lines.extend(
            [
                "### {} — {}".format(
                    _markdown_value(candidate["candidate_id"]),
                    _markdown_value(candidate.get("title", "(untitled)")),
                ),
                "",
                "- Source URL: {}".format(_markdown_value(candidate.get("source_url", ""))),
                "- Document type: {}".format(
                    _markdown_value(candidate.get("document_type", "(unknown)"))
                ),
                "- Priority: {} (score {})".format(assessment["tier"], assessment["score"]),
                "- Concern: {}".format(
                    _markdown_value("; ".join(assessment["questionable_reasons"]))
                ),
                "- Review flags: {}".format(
                    _markdown_value(", ".join(_candidate_flags(candidate)) or "(none)")
                ),
                "",
            ]
        )
    questionable_lines.extend(
        [
            "## Privacy-blocked candidates withheld from detail",
            "",
            "{} candidate(s) are excluded from reports and interactive approval because the "
            "reviewer’s privacy checks flag them. They require a separate privacy-review process; "
            "this tool has no approval override.".format(len(privacy_blocked_ids)),
            "",
        ]
    )
    questionable_lines.extend(
        "- `{}`".format(_markdown_value(candidate_id))
        for candidate_id in sorted(privacy_blocked_ids)
    )
    questionable_lines.append("")

    output_dir.mkdir(parents=True, exist_ok=True)
    priority_path = output_dir / "review_priority_report.md"
    questionable_path = output_dir / "review_questionable_candidates.md"
    priority_path.write_text("\n".join(priority_lines), encoding="utf-8")
    questionable_path.write_text("\n".join(questionable_lines), encoding="utf-8")
    return priority_path, questionable_path


def _candidate_types(candidate):
    values = candidate.get("candidate_types", [])
    if isinstance(values, str):
        return [values]
    return [value for value in values if isinstance(value, str)] if isinstance(values, list) else []


def _tree_leaf_terms(path):
    label = path.rsplit(" > ", 1)[-1]
    return {
        word
        for word in _normalized_words(label)
        if len(word) > 2 and word not in TREE_PATH_STOP_WORDS
    }


def _source_supported_tree_paths(source_text, tree_topics, unmapped_only=False):
    normalized_text = normalize_title(source_text)
    matches = []
    for path, topic in tree_topics.items():
        if unmapped_only and topic.get("resource_ids") and topic.get(
            "coverage"
        ) != "needs_source_mapping":
            continue
        terms = _tree_leaf_terms(path)
        phrase = " ".join(
            word
            for word in _normalized_words(path.rsplit(" > ", 1)[-1])
            if len(word) > 2 and word not in TREE_PATH_STOP_WORDS
        )
        evidence = TREE_PATH_EVIDENCE.get(
            normalize_title(path.rsplit(" > ", 1)[-1])
        )
        if terms and (
            evidence.search(source_text)
            if evidence
            else phrase
            and re.search(r"\b{}\b".format(re.escape(phrase)), normalized_text)
        ):
            matches.append(path)
    return sorted(matches)


def _strip_related_policy_index(text):
    lines = str(text or "").splitlines()
    result = []
    index = 0
    while index < len(lines):
        if re.match(r"^\s*[-*]\s*\d{3,4}(?:\.\d+)?\s*:", lines[index]):
            index += 1
            continue
        related_marker = re.search(
            r"\bRelated Policies and Rules\b",
            lines[index],
            re.I,
        )
        if not related_marker:
            result.append(lines[index])
            index += 1
            continue
        prefix = lines[index][: related_marker.start()].strip()
        if prefix:
            result.append(prefix)
        index += 1
        while index < len(lines):
            value = lines[index].strip()
            if (
                not value
                or value.casefold() == "download pdf"
                or re.match(r"^[-*]?\s*\d{3,4}(?:\.\d+)?\s*:", value)
            ):
                index += 1
                continue
            break
    return "\n".join(result)


def _catalog_duplicate_reasons(candidate, catalog_resources):
    candidate_url = normalize_url(candidate.get("source_url", ""))
    title = normalize_title(candidate.get("title", ""))
    matches = []
    for resource in catalog_resources:
        resource_url = normalize_url(resource.get("url", ""))
        resource_title = normalize_title(resource.get("title", ""))
        same_url = bool(candidate_url and candidate_url == resource_url)
        same_title = bool(title and resource_title and title == resource_title)
        similarity = (
            difflib.SequenceMatcher(None, title, resource_title).ratio()
            if title and resource_title
            else 0
        )
        current_grade = GRADE_SCOPE.search(candidate.get("title", ""))
        other_grade = GRADE_SCOPE.search(resource.get("title", ""))
        different_grade = bool(
            current_grade
            and other_grade
            and (current_grade.group(1) or current_grade.group(2))
            != (other_grade.group(1) or other_grade.group(2))
        )
        if same_url:
            reason = "catalog_url"
        elif same_title:
            reason = "catalog_title"
        elif similarity >= 0.94 and not different_grade:
            reason = "near_catalog_title"
        else:
            continue
        matches.append(
            {
                "reason": reason,
                "resource_id": resource.get("id", ""),
                "title": resource.get("title", ""),
                "similarity": round(similarity, 3),
            }
        )
    return matches


def _review_group(candidate):
    title = str(candidate.get("title", ""))
    partition = str(candidate.get("source_partition", "")).strip()
    types = _candidate_types(candidate)
    if PARTNER_APPLICATION_TITLE.search(title):
        return "Community partner applications"
    resource_type = next(
        (value for value in REVIEW_BATCH_TYPES if value in types),
        "unclassified",
    )
    grade = GRADE_SCOPE.search(title)
    if resource_type == "handbooks" and grade:
        return "Grade {} handbooks".format(grade.group("ordinal") or grade.group("plain"))
    if resource_type == "policies":
        policy_subjects = (
            "attendance", "enrollment", "payroll", "benefits", "transportation",
            "health", "discipline", "safety", "curriculum", "records",
        )
        searchable = "{} {}".format(title, candidate.get("evidence_excerpt", "")).casefold()
        subject = next(
            (value.title() for value in policy_subjects if value in searchable),
            "Other district policies",
        )
        return "Related policies — {}".format(subject)
    if resource_type == "forms" and partition and partition not in ("www", "gsites"):
        return "School-specific forms — {}".format(partition)
    if partition and partition not in ("www", "gsites"):
        return "{} — {}".format(resource_type.replace("_", " ").title(), partition)
    return resource_type.replace("_", " ").title()


def _review_batch_sort_key(candidate, priorities):
    assessment = priorities[candidate["candidate_id"]]
    return (
        assessment_sort_key(assessment),
        _review_group(candidate).casefold(),
        candidate["candidate_id"],
    )


def _batch_priority_score(candidate, assessment, source_text, unmapped_paths):
    resource_type = next(
        (
            value
            for value in REVIEW_BATCH_TYPES
            if value in _candidate_types(candidate)
        ),
        "unclassified",
    )
    score = (assessment.get("score") or 0) + BATCH_TYPE_BONUS.get(resource_type, 0)
    host = (urlsplit(candidate.get("source_url", "")).hostname or "").casefold()
    if host == "mpsomaha.org" or host.endswith(".mpsomaha.org"):
        score += 12
    if HIGH_VALUE_BATCH_SIGNAL.search(
        "{} {}".format(candidate.get("title", ""), source_text)
    ):
        score += 8
    if unmapped_paths:
        score += 20
    if resource_type == "forms" and FORM_ACTION_SIGNAL.search(source_text):
        score += 8
    if PARTNER_APPLICATION_TITLE.search(candidate.get("title", "")):
        score -= 25
    return score


def _review_batch_keywords(title, body, extract_keywords):
    candidates = extract_keywords(title, body, limit=30)
    return [
        keyword
        for keyword in candidates
        if keyword.casefold() not in BATCH_KEYWORD_STOP_WORDS
    ][:12]


def build_review_batch(
    candidates,
    decisions,
    catalog_resources,
    priorities,
    tree_topics,
    reference_date,
    snapshot_root=DEFAULT_SNAPSHOT_ROOT,
    batch_size=75,
    verification_document=None,
):
    """Build source-backed review proposals without changing candidate decisions."""
    if batch_size < 1 or batch_size > 100:
        raise ValueError("Review batch size must be between 1 and 100.")

    # Import locally to reuse the preparation pipeline's source and metadata rules.
    from .prepare_approved_resources import (
        PreparationError,
        _source_document,
        extract_description,
        extract_keywords,
        extract_staff_intent,
        infer_resource_type,
        infer_source_type,
    )

    snapshot_root = Path(snapshot_root).resolve()
    verification_by_id = {}
    if isinstance(verification_document, dict):
        results = verification_document.get("results", [])
        if isinstance(results, list):
            verification_by_id = {
                result.get("candidate_id"): result
                for result in results
                if isinstance(result, dict) and isinstance(result.get("candidate_id"), str)
            }

    excluded = Counter()
    source_data = {}
    url_groups = defaultdict(list)
    content_groups = defaultdict(list)
    saved_decision_urls = {
        normalize_url(decision.get("source_provenance", {}).get("source_url", ""))
        for decision in decisions.values()
        if isinstance(decision, dict)
        and isinstance(decision.get("source_provenance"), dict)
        and normalize_url(decision["source_provenance"].get("source_url", ""))
    }

    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        if is_privacy_flagged(candidate):
            excluded["privacy_flagged"] += 1
            continue
        if candidate_id in decisions:
            excluded["saved_decision_preserved"] += 1
            continue
        if is_potentially_outdated(candidate, reference_date):
            excluded["potentially_outdated"] += 1
            continue
        if priorities[candidate_id]["tier"] == "BLOCKED":
            excluded["privacy_flagged"] += 1
            continue
        if not set(_candidate_types(candidate)).intersection(REVIEW_BATCH_TYPES):
            excluded["not_in_resource_scope"] += 1
            continue
        if INSTRUCTIONAL_MATERIAL_TITLE.search(candidate.get("title", "")):
            excluded["instructional_material"] += 1
            continue
        url_key = normalize_url(candidate.get("source_url", ""))
        if not url_key:
            excluded["missing_source_url"] += 1
            continue
        if url_key in saved_decision_urls:
            excluded["saved_decision_url"] += 1
            continue
        try:
            _, raw_text, body, frontmatter, title_mismatch = _source_document(
                candidate,
                source_provenance(candidate),
                snapshot_root,
            )
        except (OSError, PreparationError, ValueError):
            excluded["source_integrity_or_missing_document"] += 1
            continue
        source_privacy_flags = privacy_flags(
            candidate.get("title", ""),
            candidate.get("source_url", ""),
            candidate.get("document_type", ""),
            raw_text,
        )
        if source_privacy_flags:
            excluded["source_privacy_flagged"] += 1
            continue
        if title_mismatch:
            excluded["source_title_mismatch"] += 1
            continue
        body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        url_groups[url_key].append(candidate_id)
        if body.strip():
            content_groups[(normalize_title(candidate.get("title", "")), body_hash)].append(
                candidate_id
            )
        source_data[candidate_id] = {
            "body": body,
            "frontmatter": frontmatter,
        }

    duplicate_ids = {
        candidate_id
        for group in url_groups.values()
        if len(group) > 1
        for candidate_id in group
    }
    duplicate_ids.update(
        candidate_id
        for (title_key, _body_hash), group in content_groups.items()
        if title_key and len(group) > 1
        for candidate_id in group
    )
    excluded["duplicate_candidate_source"] = len(duplicate_ids)

    proposals = []
    by_id = {candidate["candidate_id"]: candidate for candidate in candidates}
    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        source = source_data.get(candidate_id)
        if source is None or candidate_id in duplicate_ids:
            continue
        catalog_matches = _catalog_duplicate_reasons(candidate, catalog_resources)
        if catalog_matches:
            excluded["catalog_overlap"] += 1
            continue
        flags = _candidate_flags(candidate)
        if any(
            marker in str(flag)
            for flag in flags
            for marker in (
                "identical_content_at_different_url",
                "shares_catalog_url_but_title_differs",
            )
        ):
            excluded["duplicate_flag"] += 1
            continue

        body = source["body"]
        source_text = "{}\n{}".format(
            _strip_related_policy_index(body),
            _strip_related_policy_index(candidate.get("evidence_excerpt", "")),
        )
        matched_topics = [
            topic
            for topic, signal in TOPIC_EVIDENCE.items()
            if signal.search(source_text)
        ]
        suggested_topics = list(candidate.get("suggested_topics", []))
        for topic in matched_topics:
            if topic not in suggested_topics:
                suggested_topics.append(topic)
        suggested_topics.sort(key=ALLOWED_TOPICS.index)
        supported_topics = [
            topic
            for topic in suggested_topics
            if TOPIC_EVIDENCE.get(topic) and TOPIC_EVIDENCE[topic].search(source_text)
        ]
        unsupported_topics = sorted(set(suggested_topics) - set(supported_topics))

        suggested_paths = list(candidate.get("suggested_tree_paths", []))
        source_supported_paths = set(
            _source_supported_tree_paths(source_text, tree_topics)
        )
        supported_unmapped_paths = [
            path
            for path in suggested_paths
            if path in tree_topics
            and path in unmapped_tree_topics(tree_topics)
            and path in source_supported_paths
        ]
        supported_tree_paths = [
            path
            for path in suggested_paths
            if path in source_supported_paths
        ]
        unsupported_tree_paths = sorted(set(suggested_paths) - set(supported_tree_paths))
        unmapped_paths = sorted(
            path for path in supported_unmapped_paths if path in suggested_paths
        )
        confidence = (
            "high"
            if supported_topics
            and supported_tree_paths
            and not unsupported_topics
            and not unsupported_tree_paths
            else "uncertain"
        )

        title = candidate.get("title", "")
        description = extract_description(body, title)
        description_source = "source_document_sentence" if description else "not_available"
        resource_type, resource_type_basis = infer_resource_type(
            candidate,
            body,
            source["frontmatter"],
        )
        source_type, source_type_basis = infer_source_type(
            candidate,
            candidate.get("source_url", ""),
        )
        staff_intent, staff_intent_basis = extract_staff_intent(
            candidate,
            body,
            suggested_topics,
        )
        link_type, link_type_basis = candidate_link_type(candidate, catalog_resources)
        access_note, access_uncertain = access_status(candidate, catalog_resources)
        verification = verification_by_id.get(candidate_id)
        verification_warning = ""
        if verification:
            if normalize_url(verification.get("original_url", "")) != normalize_url(
                candidate.get("source_url", "")
            ):
                verification_warning = "Saved verification URL does not match candidate provenance."
            elif verification.get("verification_state") != "reachable":
                verification_warning = "URL check state: {}; access and identity remain unverified.".format(
                    verification.get("verification_state", "inconclusive")
                )
        else:
            verification_warning = "No saved URL verification result; destination identity is unverified."

        assessment = priorities[candidate_id]
        batch_priority_score = _batch_priority_score(
            candidate,
            assessment,
            source_text,
            unmapped_paths,
        )
        proposal = {
            "candidate_id": candidate_id,
            "title": title,
            "source_provenance": source_provenance(candidate),
            "source_url": candidate.get("source_url", ""),
            "source_partition": candidate.get("source_partition", ""),
            "document_type": candidate.get("document_type", ""),
            "candidate_types": _candidate_types(candidate),
            "resource_type": resource_type,
            "resource_type_basis": resource_type_basis,
            "source_type": source_type,
            "source_type_basis": source_type_basis,
            "description": description,
            "description_source": description_source,
            "keywords": _review_batch_keywords(
                title,
                _strip_related_policy_index(body),
                extract_keywords,
            ),
            "staff_intent": staff_intent,
            "staff_intent_source": staff_intent_basis,
            "suggested_topics": suggested_topics,
            "supported_topics": supported_topics,
            "unsupported_topics": unsupported_topics,
            "suggested_tree_paths": suggested_paths,
            "supported_tree_paths": supported_tree_paths,
            "unsupported_tree_paths": unsupported_tree_paths,
            "suggested_unmapped_tree_paths": unmapped_paths,
            "classification_confidence": confidence,
            "source_evidence_excerpt": candidate.get("evidence_excerpt", ""),
            "priority": {
                "tier": assessment["tier"],
                "score": assessment["score"],
                "reasons": assessment["reasons"],
            },
            "batch_priority_score": batch_priority_score,
            "review_group": _review_group(candidate),
            "link_type_suggestion": link_type,
            "link_type_basis": link_type_basis,
            "access_note": access_note,
            "access_uncertain": access_uncertain,
            "verification_warning": verification_warning,
            "review_flags": flags,
            "eligibility": "human_review_only",
        }
        proposals.append(proposal)

    proposals.sort(
        key=lambda proposal: (
            -proposal["batch_priority_score"],
            _review_batch_sort_key(by_id[proposal["candidate_id"]], priorities),
            proposal["review_group"].casefold(),
        )
    )
    ranked_proposals = proposals
    gap_proposals = [
        proposal
        for proposal in ranked_proposals
        if proposal["suggested_unmapped_tree_paths"]
    ]
    gap_quota = min(max(5, batch_size // 5), len(gap_proposals))
    selected_by_id = {
        proposal["candidate_id"]: proposal
        for proposal in gap_proposals[:gap_quota]
    }
    for proposal in ranked_proposals:
        if len(selected_by_id) >= batch_size:
            break
        selected_by_id.setdefault(proposal["candidate_id"], proposal)
    selected = sorted(
        selected_by_id.values(),
        key=lambda proposal: (
            proposal["review_group"].casefold(),
            -proposal["batch_priority_score"],
            proposal["candidate_id"],
        ),
    )
    catalog_resource_ids = {
        resource.get("id")
        for resource in catalog_resources
        if isinstance(resource, dict)
    }
    summary = {
        "candidate_count": len(candidates),
        "saved_decisions_preserved": excluded["saved_decision_preserved"],
        "approved_decisions_not_in_catalog": sum(
            decision.get("status") == "approved"
            and candidate_id not in catalog_resource_ids
            for candidate_id, decision in decisions.items()
            if isinstance(decision, dict)
        ),
        "privacy_excluded": excluded["privacy_flagged"] + excluded["source_privacy_flagged"],
        "potentially_outdated_excluded": excluded["potentially_outdated"],
        "duplicate_excluded": (
            excluded["duplicate_candidate_source"]
            + excluded["catalog_overlap"]
            + excluded["duplicate_flag"]
        ),
        "source_integrity_excluded": (
            excluded["source_integrity_or_missing_document"]
            + excluded["source_title_mismatch"]
        ),
        "eligible_before_limit": len(proposals),
        "proposed": len(selected),
        "high_confidence": sum(
            proposal["classification_confidence"] == "high" for proposal in selected
        ),
        "uncertain_classification": sum(
            proposal["classification_confidence"] != "high" for proposal in selected
        ),
        "suggested_unmapped_tree_topics": sum(
            bool(proposal["suggested_unmapped_tree_paths"]) for proposal in selected
        ),
        "candidates_by_priority": dict(
            Counter(proposal["priority"]["tier"] for proposal in selected)
        ),
        "candidates_by_group": dict(
            Counter(proposal["review_group"] for proposal in selected)
        ),
        "exclusion_counts": dict(sorted(excluded.items())),
    }
    return {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        "candidate_ids": [proposal["candidate_id"] for proposal in selected],
        "proposals": selected,
    }


def render_review_batch_report(batch):
    summary = batch["summary"]
    lines = [
        "# Prioritized resource review batch",
        "",
        "This is a proposal list for individual human review, not an approval or publication file.",
        "No saved decisions, candidate records, catalog records, or information-tree mappings were changed.",
        "",
        "## Batch summary",
        "",
        "- Proposed for review: {}".format(summary["proposed"]),
        "- High-confidence classifications: {}".format(summary["high_confidence"]),
        "- Uncertain classifications: {}".format(summary["uncertain_classification"]),
        "- Suggestions for unmapped tree topics: {}".format(
            summary["suggested_unmapped_tree_topics"]
        ),
        "- Potentially outdated excluded: {}".format(
            summary["potentially_outdated_excluded"]
        ),
        "- Duplicate or catalog-overlap excluded: {}".format(summary["duplicate_excluded"]),
        "- Privacy excluded (details withheld): {}".format(summary["privacy_excluded"]),
        "- Source-integrity holds: {}".format(summary["source_integrity_excluded"]),
        "- Safe candidates available before the batch limit: {}".format(
            summary["eligible_before_limit"]
        ),
        "- Previously approved but not in the catalog (not re-proposed): {}".format(
            summary["approved_decisions_not_in_catalog"]
        ),
        "",
        "Suggested broad topics and tree paths are not authoritative. High confidence requires "
        "document-text support for every proposed assignment and at least one supported detailed path. "
        "Uncertain assignments remain explicitly flagged for reviewer editing. Access checks are warnings, "
        "not proof of public access or correct resource identity.",
        "",
        "To review each item through the existing approve/reject/edit workflow:",
        "",
        "`python -m tree_tools.review_resource_candidates --batch-file "
        "resource_candidate_discovery_output/review_batch_proposals.json`",
        "",
    ]
    grouped = defaultdict(list)
    for proposal in batch["proposals"]:
        grouped[proposal["review_group"]].append(proposal)
    for group in sorted(grouped, key=str.casefold):
        lines.extend(["## {} ({})".format(group, len(grouped[group])), ""])
        for proposal in grouped[group]:
            priority = proposal["priority"]
            lines.extend(
                [
                    "### {} — {} — {}".format(
                        proposal["classification_confidence"].title(),
                        proposal["candidate_id"],
                        _markdown_value(proposal["title"]),
                    ),
                    "",
                    "- Priority: {} (score {}) — {}".format(
                        priority["tier"],
                        priority["score"],
                        _markdown_value("; ".join(priority["reasons"])),
                    ),
                    "- Batch-priority score: {}".format(
                        proposal["batch_priority_score"]
                    ),
                    "- Source: {} ({}) — {}".format(
                        _markdown_value(proposal["source_partition"]),
                        _markdown_value(proposal["document_type"]),
                        _markdown_value(proposal["source_url"]),
                    ),
                    "- Parsed source: {}".format(
                        _markdown_value(
                            proposal["source_provenance"].get(
                                "local_document_path",
                                "(unknown)",
                            )
                        )
                    ),
                    "- Type: {} (suggested: {})".format(
                        _markdown_value(proposal["resource_type"] or "(unclassified)"),
                        _markdown_value(", ".join(proposal["candidate_types"])),
                    ),
                    "- Source-backed description: {}".format(
                        _markdown_value(proposal["description"] or "(not available)")
                    ),
                    "- Description basis: {}".format(
                        _markdown_value(proposal["description_source"])
                    ),
                    "- Search keywords: {}".format(
                        _markdown_value(", ".join(proposal["keywords"]) or "(none)")
                    ),
                    "- Staff intent: {}".format(
                        _markdown_value(proposal["staff_intent"] or "(not source-supported)")
                    ),
                    "- Suggested broad topics: {}".format(
                        _markdown_value(", ".join(proposal["suggested_topics"]) or "(none)")
                    ),
                    "- Topic evidence: {}".format(
                        _markdown_value(
                            ", ".join(proposal["supported_topics"])
                            or "no matching document-text signals"
                        )
                    ),
                    "- Suggested tree paths: {}".format(
                        _markdown_value("; ".join(proposal["suggested_tree_paths"]) or "(none)")
                    ),
                    "- Source-supported tree paths: {}".format(
                        _markdown_value("; ".join(proposal["supported_tree_paths"]) or "(none)")
                    ),
                    "- Unmapped-topic suggestions supported by source: {}".format(
                        _markdown_value(
                            "; ".join(proposal["suggested_unmapped_tree_paths"]) or "(none)"
                        )
                    ),
                    "- Evidence excerpt: {}".format(
                        _markdown_value(proposal["source_evidence_excerpt"] or "(none)")
                    ),
                    "- Link/access warning: {} — {}".format(
                        _markdown_value(proposal["link_type_suggestion"]),
                        _markdown_value(proposal["access_note"]),
                    ),
                    "- Verification warning: {}".format(
                        _markdown_value(proposal["verification_warning"])
                    ),
                    "- Review flags: {}".format(
                        _markdown_value(", ".join(proposal["review_flags"]) or "(none)")
                    ),
                    "- Unsupported broad/tree assignments: {}".format(
                        _markdown_value(
                            "; ".join(
                                proposal["unsupported_topics"]
                                + proposal["unsupported_tree_paths"]
                            )
                            or "(none)"
                        )
                    ),
                    "",
                ]
            )
    return "\n".join(lines)


def write_review_batch(batch, output_dir=DEFAULT_REVIEW_BATCH.parent):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    batch_path = output_dir / DEFAULT_REVIEW_BATCH.name
    report_path = output_dir / DEFAULT_REVIEW_BATCH_REPORT.name
    batch_path.write_text(
        json.dumps(batch, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    report_path.write_text(render_review_batch_report(batch), encoding="utf-8")
    return batch_path, report_path


def load_review_batch_ids(
    path,
    candidates,
    decisions,
    catalog_resources,
    priorities,
    tree_topics,
    reference_date,
    snapshot_root=DEFAULT_SNAPSHOT_ROOT,
):
    batch = read_json(path)
    candidate_ids = batch.get("candidate_ids") if isinstance(batch, dict) else None
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise ValueError("Review batch must contain a non-empty candidate_ids array.")
    if any(not isinstance(candidate_id, str) for candidate_id in candidate_ids):
        raise ValueError("Review batch candidate IDs must be strings.")
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("Review batch contains duplicate candidate IDs.")
    candidates_by_id = {candidate["candidate_id"]: candidate for candidate in candidates}
    unknown = [candidate_id for candidate_id in candidate_ids if candidate_id not in candidates_by_id]
    if unknown:
        raise ValueError("Review batch contains unknown candidate IDs.")
    already_decided = [candidate_id for candidate_id in candidate_ids if candidate_id in decisions]
    if already_decided:
        raise ValueError(
            "Review batch contains candidate IDs with saved decisions; regenerate a fresh batch."
        )

    safe_batch = build_review_batch(
        candidates,
        decisions,
        catalog_resources,
        priorities,
        tree_topics,
        reference_date,
        snapshot_root=snapshot_root,
        batch_size=100,
    )
    safe_ids = set(safe_batch["candidate_ids"])
    unsafe = [candidate_id for candidate_id in candidate_ids if candidate_id not in safe_ids]
    if unsafe:
        raise ValueError(
            "Review batch contains candidates that no longer pass source, privacy, duplicate, "
            "or currentness checks."
        )
    return [candidates_by_id[candidate_id] for candidate_id in candidate_ids]


def source_provenance(candidate):
    return {
        key: candidate.get(key, "")
        for key in (
            "title",
            "source_url",
            "source_partition",
            "document_type",
            "local_document_path",
        )
    }


def load_review_state(path):
    if not path.exists():
        return {"schema_version": "1.0", "decisions": {}}
    document = read_json(path)
    decisions = document.get("decisions")
    if not isinstance(decisions, dict):
        raise ValueError("Review decisions JSON must contain a decisions object.")
    document.setdefault("schema_version", "1.0")
    document["decisions"] = decisions
    return document


def save_review_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


def backup_review_state(path):
    path = Path(path)
    if not path.exists():
        return None
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = path.with_name(
        "{}.pre-approval-correction-{}{}".format(
            path.stem,
            timestamp,
            path.suffix,
        )
    )
    shutil.copy2(path, backup_path)
    return backup_path


def review_values(candidate, decision):
    return {
        "topics": decision.get("topics", candidate.get("suggested_topics", [])),
        "tree_paths": decision.get(
            "tree_paths", candidate.get("suggested_tree_paths", [])
        ),
    }


def has_saved_edits(candidate, decision):
    if decision.get("status") != "pending":
        return False
    if decision.get("tree_mapping_status") in ("mapped", "unmapped"):
        return True
    return (
        ("topics" in decision and decision["topics"] != candidate.get("suggested_topics", []))
        or (
            "tree_paths" in decision
            and decision["tree_paths"] != candidate.get("suggested_tree_paths", [])
        )
    )


def duplicate_approval_conflicts(candidate, decisions, catalog_resources):
    candidate_id = candidate["candidate_id"]
    url_key = normalize_url(candidate.get("source_url", ""))
    same_candidate = []
    approved_url_matches = []
    for other_id, decision in decisions.items():
        if decision.get("status") != "approved":
            continue
        if other_id == candidate_id:
            same_candidate.append(other_id)
            continue
        provenance = decision.get("source_provenance", {})
        if url_key and normalize_url(provenance.get("source_url", "")) == url_key:
            approved_url_matches.append(
                {
                    "candidate_id": other_id,
                    "title": provenance.get("title", ""),
                }
            )
    catalog_matches = [
        {
            "id": resource.get("id", ""),
            "title": resource.get("title", ""),
        }
        for resource in catalog_resources
        if url_key and normalize_url(resource.get("url", "")) == url_key
    ]
    return {
        "same_candidate": same_candidate,
        "approved_url_matches": approved_url_matches,
        "catalog_matches": catalog_matches,
    }


def validate_approval(
    candidate,
    topics,
    tree_paths,
    available_paths,
    tree_mapping_status,
    decisions,
    catalog_resources,
    confirm_distinct=False,
):
    if is_privacy_flagged(candidate):
        raise ValueError("Privacy-flagged candidates cannot be approved.")
    if not normalize_url(candidate.get("source_url", "")):
        raise ValueError("A candidate without a source URL cannot be approved.")
    validate_topics(topics)
    validate_tree_paths(tree_paths, available_paths)
    if not tree_paths and tree_mapping_status != "needs_source_mapping":
        raise ValueError(
            "A candidate without a tree path must be explicitly marked needs_source_mapping."
        )
    conflicts = duplicate_approval_conflicts(candidate, decisions, catalog_resources)
    if conflicts["same_candidate"]:
        raise DuplicateApprovalError("This candidate has already been approved.")
    has_duplicate_url = bool(
        conflicts["approved_url_matches"] or conflicts["catalog_matches"]
    )
    if has_duplicate_url and not confirm_distinct:
        raise DuplicateApprovalError(
            "The source URL is already approved or in the catalog; confirm it is a distinct resource."
        )
    return conflicts


def summarize(candidates, decisions):
    counts = Counter()
    candidate_ids = set()
    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        candidate_ids.add(candidate_id)
        if is_privacy_flagged(candidate):
            counts["privacy_blocked"] += 1
            continue
        status = decisions.get(candidate_id, {}).get("status", "pending")
        if status not in ("approved", "rejected", "skipped"):
            status = "pending"
        counts[status] += 1
    counts["orphaned_saved_decisions"] = sum(
        1 for candidate_id in decisions if candidate_id not in candidate_ids
    )
    return counts


def display_candidate(
    candidate,
    catalog_resources,
    decision,
    priority=None,
    reference_date=None,
):
    values = review_values(candidate, decision)
    assignment_source = (
        "saved edits"
        if has_saved_edits(candidate, decision)
        else "generated suggestions"
    )
    link_type, link_source = candidate_link_type(candidate, catalog_resources)
    access_note, access_uncertain = access_status(candidate, catalog_resources)
    outdated = is_potentially_outdated(candidate, reference_date)
    print("\n" + "=" * 78)
    print("Candidate: {}".format(candidate["candidate_id"]))
    print("Title: {}".format(candidate.get("title", "(no title)")))
    print("Source URL: {}".format(candidate.get("source_url", "(no URL)")))
    print("Document type: {}".format(candidate.get("document_type", "(unknown)")))
    print("Source partition: {}".format(candidate.get("source_partition", "(unknown)")))
    print("Evidence excerpt: {}".format(candidate.get("evidence_excerpt", "(none)")))
    print(
        "Selected broad topics ({}): {}".format(
            assignment_source,
            ", ".join(values["topics"]) or "(none)",
        )
    )
    print(
        "Selected tree paths ({}): {}".format(
            assignment_source,
            "; ".join(values["tree_paths"]) or "(none)",
        )
    )
    print("Review flags: {}".format(", ".join(candidate.get("review_flags", [])) or "(none)"))
    print("Link type: {} ({})".format(link_type, link_source))
    print("Access: {}{}".format(access_note, " [UNCERTAIN]" if access_uncertain else ""))
    print(
        "Outdated status: {}".format(
            "POTENTIALLY OUTDATED; verify before approval" if outdated else "no date warning detected"
        )
    )
    if priority:
        print(
            "Priority: {} (score {})".format(
                priority["tier"],
                priority["score"] if priority["score"] is not None else "blocked",
            )
        )
        print("Priority reasons: {}".format("; ".join(priority["reasons"])))
    return {
        "topics": values["topics"],
        "tree_paths": values["tree_paths"],
        "link_type": link_type,
        "link_type_source": link_source,
        "access_note": access_note,
        "access_uncertain": access_uncertain,
        "outdated": outdated,
    }


def parse_number_selection(raw, options):
    raw = raw.strip()
    if not raw:
        return []
    result = []
    for token in raw.split(","):
        try:
            index = int(token.strip())
        except ValueError as error:
            raise ValueError("Enter comma-separated option numbers.") from error
        if index < 1 or index > len(options):
            raise ValueError("Selection {} is out of range.".format(index))
        value = options[index - 1]
        if value in result:
            raise ValueError("An option cannot be selected more than once.")
        result.append(value)
    return result


def prompt_edit(current_topics, current_paths, available_paths):
    selected_topic_numbers = [
        "{}. {}".format(index, topic)
        for index, topic in enumerate(ALLOWED_TOPICS, 1)
        if topic in current_topics
    ]
    selected_tree_numbers = [
        "{}. {}".format(index, path)
        for index, path in enumerate(available_paths, 1)
        if path in current_paths
    ]
    print("\nCURRENT SELECTIONS (your next entries REPLACE these):")
    print(
        "  Broad topic number(s): {}".format(
            ", ".join(selected_topic_numbers) or "(none)"
        )
    )
    print(
        "  Tree-path number(s): {}".format(
            "; ".join(selected_tree_numbers) or "(none)"
        )
    )
    print("Enter replacement numbers below; blank input clears that assignment.")

    print("\nAllowed topics:")
    for index, topic in enumerate(ALLOWED_TOPICS, 1):
        marker = " [selected]" if topic in current_topics else ""
        print("  {}. {}{}".format(index, topic, marker))
    topics = parse_number_selection(
        input("Replacement topic numbers (comma-separated, blank clears): "),
        list(ALLOWED_TOPICS),
    )

    print("\nExisting information-tree paths:")
    for index, path in enumerate(available_paths, 1):
        marker = " [selected]" if path in current_paths else ""
        print("  {}. {}{}".format(index, path, marker))
    tree_paths = parse_number_selection(
        input("Replacement tree-path numbers (comma-separated, blank clears): "),
        available_paths,
    )
    return validate_topics(topics), validate_tree_paths(tree_paths, available_paths)


def display_updated_assignments(topics, tree_paths):
    print("\nUpdated assignments (replacing the previous selections):")
    print("  Broad topics: {}".format(", ".join(topics) or "(none)"))
    print("  Tree paths: {}".format("; ".join(tree_paths) or "(none)"))


def decision_record(candidate, status, topics, tree_paths, prior=None, **extra):
    prior = prior or {}
    source = prior.get("source_provenance")
    if not isinstance(source, dict):
        source = source_provenance(candidate)
    record = dict(prior)
    record.update({
        "status": status,
        "candidate_id": candidate["candidate_id"],
        "source_provenance": source,
        "topics": topics,
        "tree_paths": tree_paths,
        "updated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    record.update(extra)
    return record


def prompt_yes_no(prompt):
    return input("{} [y/N]: ".format(prompt)).strip().casefold() in ("y", "yes")


def prompt_optional_yes_no(prompt):
    value = input("{} [y/N/Enter keeps current]: ".format(prompt)).strip().casefold()
    if not value:
        return None
    if value in ("y", "yes"):
        return True
    if value in ("n", "no"):
        return False
    raise ValueError("Enter y, n, or leave the response blank.")


def _read_candidate_source(candidate, snapshot_root):
    relative_path = candidate.get("local_document_path")
    if not isinstance(relative_path, str) or not relative_path.strip():
        return ""
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Candidate source path must stay inside the parsed snapshot.")
    root = Path(snapshot_root).resolve()
    source_path = (root / relative).resolve()
    try:
        source_path.relative_to(root)
    except ValueError as error:
        raise ValueError("Candidate source path escapes the parsed snapshot.") from error
    try:
        return source_path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise OSError("Unable to read source document {}: {}".format(source_path, error)) from error


def _source_contains_excerpt(source_text, excerpt):
    normalized_excerpt = re.sub(r"\s+", " ", excerpt or "").strip().casefold()
    normalized_source = re.sub(r"\s+", " ", source_text or "").strip().casefold()
    return bool(normalized_excerpt and normalized_excerpt in normalized_source)


def _prompt_required_yes_no(prompt):
    while True:
        answer = input("{} [y/n]: ".format(prompt)).strip().casefold()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Enter y or n.")


def edit_approved_candidate(
    candidate,
    prior,
    available_paths,
    prepared_record,
    snapshot_root=DEFAULT_SNAPSHOT_ROOT,
    edit_metadata=False,
):
    if prior.get("status") != "approved":
        raise ValueError("Targeted correction is limited to already-approved candidates.")
    if is_privacy_flagged(candidate):
        print("Correction stopped: this candidate requires a separate privacy review.")
        return None

    source_text = _read_candidate_source(candidate, snapshot_root)
    candidate_id = candidate["candidate_id"]
    title = candidate.get("title", "(untitled)")
    print("\n" + "=" * 78)
    print("Approved resource correction: {} — {}".format(candidate_id, title))
    print("Approval status will remain approved; this is not a new approval.")
    print(
        "Current preparation status: {}".format(
            prepared_record.get("preparation_status", "not prepared")
        )
    )
    flags = prepared_record.get("preparation_flags", [])
    print("Current blockers/warnings: {}".format(", ".join(flags) or "(none)"))
    if prepared_record.get("hold_classification", {}).get("privacy_duplicate_source_integrity"):
        print("Integrity/privacy holds cannot be cleared in this correction workflow.")

    values = review_values(candidate, prior)
    topics = values["topics"]
    tree_paths = values["tree_paths"]
    if prompt_yes_no("Correct broad topics or detailed tree paths?"):
        topics, tree_paths = prompt_edit(topics, tree_paths, available_paths)

    updated_fields = {}
    if tree_paths != values["tree_paths"]:
        updated_fields["tree_mapping_status"] = "mapped" if tree_paths else "needs_source_mapping"

    print("\nSource URL (open this destination to verify it): {}".format(
        candidate.get("source_url", "(no URL)")
    ))
    link_type = input(
        "Link type: [1] direct destination, [2] hub/source page, "
        "[3] uncertain, Enter keeps {!r}: ".format(prior.get("link_type", "(missing)"))
    ).strip()
    link_types = {
        "1": "direct destination",
        "2": "hub page",
        "3": "uncertain link",
    }
    if link_type:
        if link_type not in link_types:
            raise ValueError("Select link type 1, 2, 3, or leave blank.")
        updated_fields["link_type"] = link_types[link_type]
        updated_fields["link_type_source"] = (
            "reviewer confirmed during targeted approval correction"
        )

    outdated = prompt_optional_yes_no(
        "Is this resource potentially outdated? Current={!r}.".format(
            prior.get("outdated_warning", "not recorded")
        )
    )
    if outdated is not None:
        updated_fields["outdated_warning"] = outdated

    print("\nSource URL to open: {}".format(candidate.get("source_url", "(no URL)")))
    manual_verified = prompt_yes_no(
        "Did you manually open this URL and confirm it is the expected resource?"
    )
    reviewed_metadata = dict(prior.get("reviewed_catalog_metadata", {}))
    if manual_verified:
        verified_on = input(
            "Verification date YYYY-MM-DD [{}]: ".format(date.today().isoformat())
        ).strip() or date.today().isoformat()
        try:
            parsed_date = date.fromisoformat(verified_on)
        except ValueError as error:
            raise ValueError("Manual verification date must use YYYY-MM-DD.") from error
        if parsed_date > date.today():
            raise ValueError("Manual verification date cannot be in the future.")
        sign_in_required = _prompt_required_yes_no(
            "Was sign-in required to view the expected resource?"
        )
        updated_fields["manual_verification"] = {
            "url": candidate.get("source_url", ""),
            "expected_resource_confirmed": True,
            "verified_on": parsed_date.isoformat(),
            "sign_in_required": sign_in_required,
        }
        updated_fields["access_uncertain"] = sign_in_required
        updated_fields["access_note"] = (
            "Manual verification confirmed the expected resource on {}; sign-in {}."
        ).format(
            parsed_date.isoformat(),
            "was required" if sign_in_required else "was not required",
        )
    else:
        access_uncertain = prompt_optional_yes_no(
            "Are access requirements still uncertain? Current={!r}.".format(
                prior.get("access_uncertain", "not recorded")
            )
        )
        if access_uncertain is True:
            access_note = input(
                "Access note explaining the uncertainty (required): "
            ).strip()
            if not access_note:
                raise ValueError("An access note is required when access is uncertain.")
            updated_fields["access_uncertain"] = True
            updated_fields["access_note"] = access_note
        elif access_uncertain is False and prior.get("access_uncertain") is not False:
            print(
                "Cannot record access as certain without manual verification; "
                "the existing uncertainty is retained."
            )

    description_required = "source_supported_description_missing" in flags
    keywords_required = "search_keywords_missing" in flags
    if description_required or edit_metadata:
        description = prepared_record.get("description", "")
        if description:
            print("\nCurrent source-supported description (review before changing):")
            print("  {}".format(description))
        title_draft = prepared_record.get("description_draft", "")
        if description_required and title_draft:
            print(
                "\nTitle-only draft is not source evidence and will not be accepted: "
                "{}".format(title_draft)
            )
        if description_required or edit_metadata:
            print("Candidate source excerpt: {}".format(
                candidate.get("evidence_excerpt", "(none)")
            ))
        source_description = input(
            "Source-backed description (blank keeps current; must be supported by the source): "
        ).strip()
        if source_description:
            source_excerpt = input(
                "Supporting excerpt copied from the parsed source document: "
            ).strip()
            if source_excerpt:
                if not _source_contains_excerpt(source_text, source_excerpt):
                    raise ValueError(
                        "Supporting excerpt must appear in the parsed source document."
                    )
                reviewed_metadata["description"] = {
                    "value": source_description,
                    "source_excerpt": source_excerpt,
                    "confirmed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }

    suggested_keywords = prepared_record.get("keywords", [])
    if keywords_required or edit_metadata:
        if suggested_keywords:
            print(
                "\nKeyword suggestions (review; do not accept automatically): {}".format(
                    ", ".join(suggested_keywords)
                )
            )
        keyword_input = input(
            "Final source-backed keywords, comma-separated (blank keeps current): "
        ).strip()
        if keyword_input:
            keyword_values = [value.strip() for value in keyword_input.split(",")]
            source_terms = {
                term.casefold()
                for term in re.findall(
                    r"[a-z0-9][a-z0-9'-]{1,}",
                    "{} {}".format(candidate.get("title", ""), source_text),
                    re.I,
                )
            }
            if any(
                not value
                or any(
                    term.casefold() not in source_terms
                    for term in re.findall(r"[a-z0-9][a-z0-9'-]{1,}", value, re.I)
                )
                for value in keyword_values
            ):
                raise ValueError(
                    "Each keyword must contain only terms present in the title or parsed source."
                )
            reviewed_metadata["keywords"] = {
                "values": keyword_values,
                "confirmed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
    if "staff_intent_not_supported_by_source" in flags and prompt_yes_no(
        "Confirm that no staff intent is included because the source does not support one?"
    ):
        updated_fields["staff_intent_review_status"] = "not_applicable_confirmed"
    if reviewed_metadata != prior.get("reviewed_catalog_metadata", {}):
        updated_fields["reviewed_catalog_metadata"] = reviewed_metadata

    updated = decision_record(
        candidate,
        "approved",
        topics,
        tree_paths,
        prior=prior,
        **updated_fields
    )
    if "updated_at_utc" in prior:
        updated["updated_at_utc"] = prior["updated_at_utc"]
    return updated


def prepare_current_approvals(
    state,
    candidates,
    catalog_resources,
    tree_document,
    snapshot_root,
    verification_document=None,
):
    from .prepare_approved_resources import prepare_approved_resources, write_outputs

    prepared = prepare_approved_resources(
        {"decisions": state["decisions"]},
        {"candidates": candidates},
        {"resources": catalog_resources},
        tree_document,
        snapshot_root,
        verification_document,
    )
    write_outputs(prepared)
    return prepared


def review_existing_approvals(
    candidate_ids,
    candidates_by_id,
    catalog_resources,
    available_paths,
    tree_document,
    state,
    decisions_path,
    snapshot_root,
    verification_document,
    edit_metadata=False,
):
    candidates = list(candidates_by_id.values())
    decisions_hash = (
        hashlib.sha256(decisions_path.read_bytes()).hexdigest()
        if decisions_path.exists()
        else None
    )
    backup_path = None
    prepared = prepare_current_approvals(
        state,
        candidates,
        catalog_resources,
        tree_document,
        snapshot_root,
        verification_document,
    )
    prepared_by_id = {record["id"]: record for record in prepared["records"]}
    for candidate_id in candidate_ids:
        prior = state["decisions"].get(candidate_id, {})
        candidate = candidates_by_id.get(candidate_id)
        if prior.get("status") != "approved" or candidate is None:
            print("Skipping {}; it is not an existing approved candidate.".format(candidate_id))
            continue
        record = prepared_by_id.get(candidate_id, {})
        values = review_values(candidate, prior)
        print("\nApproved resource: {}".format(candidate.get("title", "(untitled)")))
        print("Source URL: {}".format(candidate.get("source_url", "(no URL)")))
        print("Current topics: {}".format(", ".join(values["topics"]) or "(none)"))
        print("Current tree paths: {}".format("; ".join(values["tree_paths"]) or "(none)"))
        print(
            "Current preparation status: {}".format(
                record.get("preparation_status", "blocked or unavailable")
            )
        )
        print(
            "Exact preparation flags: {}".format(
                ", ".join(record.get("preparation_flags", [])) or "(none)"
            )
        )
        print("Actions: [E] Edit  [S] Skip  [Q] Quit")
        action = input("Action: ").strip().casefold()
        if action in ("q", "quit"):
            break
        if action in ("s", "skip"):
            continue
        if action not in ("e", "edit"):
            print("Unknown action; resource skipped.")
            continue
        updated = edit_approved_candidate(
            candidate,
            prior,
            available_paths,
            record,
            snapshot_root,
            edit_metadata=edit_metadata,
        )
        if updated is None:
            continue
        current_hash = (
            hashlib.sha256(decisions_path.read_bytes()).hexdigest()
            if decisions_path.exists()
            else None
        )
        if current_hash != decisions_hash:
            raise RuntimeError(
                "review_decisions.json changed while correction review was open; "
                "no further edits were saved."
            )
        if backup_path is None:
            backup_path = backup_review_state(decisions_path)
            if backup_path:
                print("Decision backup: {}".format(backup_path))
        state["decisions"][candidate_id] = updated
        save_review_state(decisions_path, state)
        decisions_hash = hashlib.sha256(decisions_path.read_bytes()).hexdigest()
        prepared = prepare_current_approvals(
            state,
            candidates,
            catalog_resources,
            tree_document,
            snapshot_root,
            verification_document,
        )
        prepared_by_id = {item["id"]: item for item in prepared["records"]}
        current = prepared_by_id.get(candidate_id, {})
        remaining = list(current.get("preparation_flags", []))
        if not current:
            blocked = next(
                (
                    item
                    for item in prepared["blocked_records"]
                    if item.get("candidate_id") == candidate_id
                ),
                {},
            )
            remaining = list(blocked.get("reasons", []))
        print(
            "Saved existing approval; updated preparation status: {}. "
            "Remaining blockers: {}".format(
                current.get("preparation_status", "blocked"),
                ", ".join(remaining) or "(none)",
            )
        )

    summary = prepared["summary"]
    print(
        "\nApproved resources after preparation: ready {}; needs review {}; blocked {}.".format(
            summary["ready"], summary["needs_review"], summary["blocked"]
        )
    )
    print("Prepared records and report were regenerated; no catalog or tree was changed.")


def approval_decision_record(
    candidate,
    topics,
    tree_paths,
    available_paths,
    decisions,
    catalog_resources,
    flags,
    prior=None,
):
    try:
        topics = validate_topics(topics)
        tree_paths = validate_tree_paths(tree_paths, available_paths)
        tree_mapping_status = "mapped" if tree_paths else ""
        if not tree_paths:
            if prompt_yes_no(
                "No tree path selected. Approve with needs_source_mapping?"
            ):
                tree_mapping_status = "needs_source_mapping"
            else:
                print("Approval cancelled; candidate remains pending.")
                return None
        if flags["outdated"] and not prompt_yes_no(
            "This candidate may be outdated. Approve anyway?"
        ):
            print("Approval cancelled; candidate remains pending.")
            return None
        if flags["access_uncertain"] and not prompt_yes_no(
            "Access is unverified. Approve while retaining that warning?"
        ):
            print("Approval cancelled; candidate remains pending.")
            return None

        conflicts = duplicate_approval_conflicts(
            candidate,
            decisions,
            catalog_resources,
        )
        if conflicts["same_candidate"]:
            print("Approval blocked: this candidate is already approved.")
            return None
        duplicate_url = bool(
            conflicts["approved_url_matches"] or conflicts["catalog_matches"]
        )
        confirm_distinct = False
        if duplicate_url:
            print("This source URL matches an existing approved/catalog resource:")
            for match in conflicts["approved_url_matches"]:
                print("  Approved {}: {}".format(match["candidate_id"], match["title"]))
            for match in conflicts["catalog_matches"]:
                print("  Catalog {}: {}".format(match["id"], match["title"]))
            if not prompt_yes_no("Confirm these are distinct resources?"):
                print("Approval cancelled; candidate remains pending.")
                return None
            confirm_distinct = True

        validate_approval(
            candidate,
            topics,
            tree_paths,
            available_paths,
            tree_mapping_status,
            decisions,
            catalog_resources,
            confirm_distinct=confirm_distinct,
        )
    except (DuplicateApprovalError, ValueError) as error:
        print("Approval blocked: {}".format(error))
        return None

    return decision_record(
        candidate,
        "approved",
        topics,
        tree_paths,
        prior=prior,
        tree_mapping_status=tree_mapping_status,
        link_type=flags["link_type"],
        link_type_source=flags["link_type_source"],
        access_note=flags["access_note"],
        access_uncertain=flags["access_uncertain"],
        outdated_warning=flags["outdated"],
        distinct_resource_confirmed=confirm_distinct,
    )


def interactive_review(
    candidates,
    catalog_resources,
    available_paths,
    state,
    decisions_path,
    revisit_skipped=False,
    limit=None,
    priorities=None,
    reference_date=None,
    summary_candidates=None,
):
    decisions = state["decisions"]
    processed = 0
    for candidate in candidates:
        if is_privacy_flagged(candidate):
            continue
        candidate_id = candidate["candidate_id"]
        prior = decisions.get(candidate_id, {})
        status = prior.get("status", "pending")
        if status in ("approved", "rejected"):
            continue
        if status == "skipped" and not revisit_skipped:
            continue
        if limit is not None and processed >= limit:
            break
        processed += 1

        priority = priorities.get(candidate_id) if priorities else None
        flags = display_candidate(
            candidate,
            catalog_resources,
            prior,
            priority=priority,
            reference_date=reference_date,
        )
        print("\nActions: [A]pprove  [R]eject  [S]kip  [E]dit  [Q]uit")
        action = input("Action: ").strip().casefold()
        values = review_values(candidate, prior)

        if action in ("q", "quit"):
            break
        if action in ("s", "skip"):
            decisions[candidate_id] = decision_record(
                candidate,
                "skipped",
                values["topics"],
                values["tree_paths"],
                prior=prior,
            )
        elif action in ("e", "edit"):
            try:
                topics, tree_paths = prompt_edit(
                    values["topics"], values["tree_paths"], available_paths
                )
            except ValueError as error:
                print("Edit not saved: {}".format(error))
                continue
            display_updated_assignments(topics, tree_paths)
            if prompt_yes_no("Save changes and approve this resource now?"):
                approved_record = approval_decision_record(
                    candidate,
                    topics,
                    tree_paths,
                    available_paths,
                    decisions,
                    catalog_resources,
                    flags,
                    prior=prior,
                )
                if approved_record is not None:
                    decisions[candidate_id] = approved_record
                else:
                    decisions[candidate_id] = decision_record(
                        candidate,
                        "pending",
                        topics,
                        tree_paths,
                        prior=prior,
                        tree_mapping_status="mapped" if tree_paths else "unmapped",
                    )
                    print("Approval was not completed; edits were saved as pending.")
            else:
                decisions[candidate_id] = decision_record(
                    candidate,
                    "pending",
                    topics,
                    tree_paths,
                    prior=prior,
                    tree_mapping_status="mapped" if tree_paths else "unmapped",
                )
        elif action in ("r", "reject"):
            reason = input("Optional rejection reason: ").strip()
            decisions[candidate_id] = decision_record(
                candidate,
                "rejected",
                values["topics"],
                values["tree_paths"],
                prior=prior,
                rejection_reason=reason,
            )
        elif action in ("a", "approve"):
            approved_record = approval_decision_record(
                candidate,
                values["topics"],
                values["tree_paths"],
                available_paths,
                decisions,
                catalog_resources,
                flags,
                prior=prior,
            )
            if approved_record is None:
                continue
            decisions[candidate_id] = approved_record
        else:
            print("Unknown action; candidate remains pending.")
            continue

        save_review_state(decisions_path, state)
        print("Decision saved to {}".format(decisions_path))

    print_summary(summary_candidates or candidates, decisions, priorities)


def print_summary(candidates, decisions, priorities=None):
    counts = summarize(candidates, decisions)
    print("\nReview summary:")
    for status in ("approved", "rejected", "skipped", "pending", "privacy_blocked"):
        print("  {}: {}".format(status.replace("_", " ").title(), counts[status]))
    if counts["orphaned_saved_decisions"]:
        print("  Orphaned saved decisions: {}".format(counts["orphaned_saved_decisions"]))
    if priorities:
        candidate_ids = {candidate["candidate_id"] for candidate in candidates}
        selected_priorities = {
            candidate_id: assessment
            for candidate_id, assessment in priorities.items()
            if candidate_id in candidate_ids
        }
        selected_candidates = [
            candidate
            for candidate in candidates
            if candidate["candidate_id"] in selected_priorities
        ]
        tiers = priority_counts(selected_priorities)
        classifications = classification_counts(
            selected_candidates,
            selected_priorities,
        )
        print(
            "Priority tiers: "
            + ", ".join(
                "{} {}".format(tier, tiers[tier])
                for tier in ("P1", "P2", "P3", "P4", "BLOCKED")
            )
        )
        print(
            "Unmapped-tree suggestions: {} total; {} content-supported; {} without sufficient "
            "excerpt evidence".format(
                classifications["suggested_for_unmapped_tree_topics"],
                classifications["content_supported_unmapped_tree_suggestions"],
                classifications["unmapped_suggestions_without_evidence"],
            )
        )
        print(
            "Missing topic/tree assignments: {} missing topics; {} missing tree paths; "
            "{} missing either; {} missing both".format(
                classifications["missing_topics"],
                classifications["missing_tree_paths"],
                classifications["missing_topics_or_tree_paths"],
                classifications["missing_both"],
            )
        )
        print(
            "Potential duplicates: {}; potentially outdated: {}".format(
                classifications["potentially_duplicate"],
                classifications["potentially_outdated"],
            )
        )


def run(argv=None):
    args = parse_args(argv)
    if args.edit_approval and args.edit_approvals:
        raise ValueError("Use either --edit-approval or --edit-approvals, not both.")
    if args.edit_metadata and not (args.edit_approval or args.edit_approvals):
        raise ValueError("--edit-metadata requires --edit-approval or --edit-approvals.")
    if (args.edit_approval or args.edit_approvals) and (
        args.summary
        or args.generate_reports
        or args.generate_batch
        or args.batch_file
        or args.priority_tier
        or args.topic
        or args.unmapped_tree_topic
        or args.resource_type
        or args.manual_classification
        or args.edited_pending
    ):
        raise ValueError("Targeted approval correction cannot be combined with other review modes or filters.")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive.")
    if args.report_limit < 1:
        raise ValueError("--report-limit must be positive.")
    if args.batch_size < 1 or args.batch_size > 100:
        raise ValueError("--batch-size must be between 1 and 100.")
    if args.generate_batch and args.batch_file:
        raise ValueError("--generate-batch and --batch-file cannot be used together.")
    if args.batch_file and (
        args.priority_tier
        or args.topic
        or args.unmapped_tree_topic
        or args.resource_type
        or args.manual_classification
        or args.edited_pending
    ):
        raise ValueError("--batch-file cannot be combined with candidate filters.")
    decisions_path = args.decisions.resolve()
    ignored_output_dir = (ROOT / "resource_candidate_discovery_output").resolve()
    if ignored_output_dir not in decisions_path.parents:
        raise ValueError(
            "Review decisions must be saved inside the Git-ignored resource_candidate_discovery_output directory."
        )
    input_paths = {
        args.candidates.resolve(),
        args.catalog.resolve(),
        args.tree.resolve(),
    }
    if decisions_path in input_paths or decisions_path.suffix.casefold() != ".json":
        raise ValueError("Review decisions must be a separate JSON file, not an input file.")
    candidates = load_candidates(args.candidates)
    discovery_summary = read_json(args.discovery_summary)
    if discovery_summary.get("candidate_count") not in (None, len(candidates)):
        raise ValueError(
            "Discovery summary candidate_count does not match the candidate input."
        )
    reference_date = reference_date_from_summary(discovery_summary)
    catalog_resources = load_catalog_resources(args.catalog)
    tree_topics = load_tree_topics(args.tree)
    tree_document = read_json(args.tree)
    available_paths = sorted(tree_topics)
    unmapped_topics = unmapped_tree_topics(tree_topics)
    validate_candidate_suggestions(candidates, available_paths)
    priorities = prioritize_candidates(
        candidates,
        catalog_resources,
        unmapped_topics,
        reference_date,
    )
    state = load_review_state(args.decisions)
    verification_document = (
        read_json(args.verification) if args.verification.is_file() else None
    )

    if args.edit_approval or args.edit_approvals:
        candidates_by_id = {
            candidate["candidate_id"]: candidate for candidate in candidates
        }
        prepared = prepare_current_approvals(
            state,
            candidates,
            catalog_resources,
            tree_document,
            args.snapshot_root,
            verification_document,
        )
        if args.edit_approval:
            candidate_id = args.edit_approval
            if state["decisions"].get(candidate_id, {}).get("status") != "approved":
                raise ValueError("{} is not an existing approved decision.".format(candidate_id))
            blocked_ids = {
                item.get("candidate_id")
                for item in prepared["blocked_records"]
            }
            if candidate_id in blocked_ids:
                raise ValueError(
                    "{} is blocked by source, provenance, privacy, or integrity validation "
                    "and cannot be edited in the approval-correction workflow.".format(
                        candidate_id
                    )
                )
            candidate_ids = [candidate_id]
        else:
            candidate_ids = [
                record["id"]
                for record in prepared["records"]
                if record.get("preparation_status") == "needs_review"
            ]
            print("Approved candidates held by preparation: {}".format(len(candidate_ids)))
        review_existing_approvals(
            candidate_ids,
            candidates_by_id,
            catalog_resources,
            available_paths,
            tree_document,
            state,
            decisions_path,
            args.snapshot_root,
            verification_document,
            edit_metadata=args.edit_metadata,
        )
        return

    if args.generate_batch:
        batch = build_review_batch(
            candidates,
            state["decisions"],
            catalog_resources,
            priorities,
            tree_topics,
            reference_date,
            snapshot_root=args.snapshot_root,
            batch_size=args.batch_size,
            verification_document=verification_document,
        )
        batch_path, report_path = write_review_batch(batch)
        print("Review batch: {}".format(batch_path))
        print("Review batch report: {}".format(report_path))
        print(
            "Proposed: {}; high-confidence: {}; uncertain: {}; privacy excluded: {}; "
            "duplicate excluded: {}; outdated excluded: {}".format(
                batch["summary"]["proposed"],
                batch["summary"]["high_confidence"],
                batch["summary"]["uncertain_classification"],
                batch["summary"]["privacy_excluded"],
                batch["summary"]["duplicate_excluded"],
                batch["summary"]["potentially_outdated_excluded"],
            )
        )
        return

    if args.generate_reports:
        priority_path, questionable_path = write_review_reports(
            candidates,
            priorities,
            reference_date,
            report_limit=args.report_limit,
        )
        print("Priority report: {}".format(priority_path))
        print("Questionable-candidate report: {}".format(questionable_path))
        print_summary(candidates, state["decisions"], priorities)
        return

    if args.summary:
        print_summary(candidates, state["decisions"], priorities)
        return

    unmapped_tree_topic = None
    if args.unmapped_tree_topic:
        unmapped_tree_topic = resolve_unmapped_tree_topic(
            args.unmapped_tree_topic,
            unmapped_topics,
        )
    if args.resource_type:
        available_types = {
            resource_type
            for candidate in candidates
            for resource_type in candidate.get("candidate_types", [])
        }
        if args.resource_type not in available_types:
            raise ValueError(
                "Unknown resource type {!r}; available types: {}.".format(
                    args.resource_type,
                    ", ".join(sorted(available_types)),
                )
            )
    if args.batch_file:
        review_candidates = load_review_batch_ids(
            args.batch_file,
            candidates,
            state["decisions"],
            catalog_resources,
            priorities,
            tree_topics,
            reference_date,
            snapshot_root=args.snapshot_root,
        )
    else:
        review_candidates = filter_and_sort_candidates(
            candidates,
            priorities,
            sort_by=args.sort,
            priority_filter=args.priority_tier,
            topic=args.topic,
            unmapped_tree_topic=unmapped_tree_topic,
            resource_type=args.resource_type,
            manual_classification=args.manual_classification,
            edited_pending=args.edited_pending,
            decisions=state["decisions"],
        )
    print("Candidates selected for review: {}".format(len(review_candidates)))
    interactive_review(
        review_candidates,
        catalog_resources,
        available_paths,
        state,
        decisions_path,
        revisit_skipped=args.revisit_skipped,
        limit=args.limit,
        priorities=priorities,
        reference_date=reference_date,
        summary_candidates=candidates,
    )


if __name__ == "__main__":
    try:
        run()
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        sys.exit(1)
