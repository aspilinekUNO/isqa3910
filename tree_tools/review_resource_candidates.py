"""Terminal review workflow for generated MPS resource candidates."""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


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
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive.")
    if args.report_limit < 1:
        raise ValueError("--report-limit must be positive.")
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
