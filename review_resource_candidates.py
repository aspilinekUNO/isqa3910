"""Terminal review workflow for generated MPS resource candidates."""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


ROOT = Path(__file__).resolve().parent
DEFAULT_CANDIDATES = ROOT / "resource_candidate_discovery_output" / "resource_candidates.json"
DEFAULT_CATALOG = ROOT / "resource_catalog_candidate.json"
DEFAULT_TREE = ROOT / "information_tree.json"
DEFAULT_DECISIONS = ROOT / "resource_candidate_discovery_output" / "review_decisions.json"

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
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--tree", type=Path, default=DEFAULT_TREE)
    parser.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    parser.add_argument("--summary", action="store_true", help="Print status counts and exit.")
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


def load_tree_paths(path):
    tree = read_json(path)
    paths = set()
    for category in tree.get("categories", []):
        for child in category.get("children", []):
            for topic in child.get("topics", []):
                paths.add(
                    " > ".join(
                        (category["label"], child["label"], topic["label"])
                    )
                )
    if not paths:
        raise ValueError("Information tree contains no selectable topic paths.")
    return sorted(paths)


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


def is_potentially_outdated(candidate):
    flags = candidate.get("review_flags", [])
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
        today = datetime.now().date()
        return end < today.year or (end == today.year and today.month >= 8)
    years = [int(year) for year in YEAR.findall(title)]
    return bool(years and max(years) < datetime.now().year - 1)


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


def display_candidate(candidate, catalog_resources, decision):
    values = review_values(candidate, decision)
    link_type, link_source = candidate_link_type(candidate, catalog_resources)
    access_note, access_uncertain = access_status(candidate, catalog_resources)
    outdated = is_potentially_outdated(candidate)
    print("\n" + "=" * 78)
    print("Candidate: {}".format(candidate["candidate_id"]))
    print("Title: {}".format(candidate.get("title", "(no title)")))
    print("Source URL: {}".format(candidate.get("source_url", "(no URL)")))
    print("Document type: {}".format(candidate.get("document_type", "(unknown)")))
    print("Source partition: {}".format(candidate.get("source_partition", "(unknown)")))
    print("Evidence excerpt: {}".format(candidate.get("evidence_excerpt", "(none)")))
    print("Suggested broad topics: {}".format(", ".join(values["topics"]) or "(none)"))
    print("Current tree paths: {}".format("; ".join(values["tree_paths"]) or "(none)"))
    print("Review flags: {}".format(", ".join(candidate.get("review_flags", [])) or "(none)"))
    print("Link type: {} ({})".format(link_type, link_source))
    print("Access: {}{}".format(access_note, " [UNCERTAIN]" if access_uncertain else ""))
    print(
        "Outdated status: {}".format(
            "POTENTIALLY OUTDATED; verify before approval" if outdated else "no date warning detected"
        )
    )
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
    print("\nAllowed topics:")
    for index, topic in enumerate(ALLOWED_TOPICS, 1):
        marker = " [selected]" if topic in current_topics else ""
        print("  {}. {}{}".format(index, topic, marker))
    topics = parse_number_selection(
        input("Topic numbers (comma-separated, blank for none): "),
        list(ALLOWED_TOPICS),
    )

    print("\nExisting information-tree paths:")
    for index, path in enumerate(available_paths, 1):
        marker = " [selected]" if path in current_paths else ""
        print("  {}. {}{}".format(index, path, marker))
    tree_paths = parse_number_selection(
        input("Tree-path numbers (comma-separated, blank for none): "),
        available_paths,
    )
    return validate_topics(topics), validate_tree_paths(tree_paths, available_paths)


def decision_record(candidate, status, topics, tree_paths, **extra):
    record = {
        "status": status,
        "candidate_id": candidate["candidate_id"],
        "source_provenance": source_provenance(candidate),
        "topics": topics,
        "tree_paths": tree_paths,
        "updated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    record.update(extra)
    return record


def prompt_yes_no(prompt):
    return input("{} [y/N]: ".format(prompt)).strip().casefold() in ("y", "yes")


def interactive_review(
    candidates,
    catalog_resources,
    available_paths,
    state,
    decisions_path,
    revisit_skipped=False,
    limit=None,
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

        flags = display_candidate(candidate, catalog_resources, prior)
        print("\nActions: [A]pprove  [R]eject  [S]kip  [E]dit  [Q]uit")
        action = input("Action: ").strip().casefold()
        values = review_values(candidate, prior)

        if action in ("q", "quit"):
            break
        if action in ("s", "skip"):
            decisions[candidate_id] = decision_record(
                candidate, "skipped", values["topics"], values["tree_paths"]
            )
        elif action in ("e", "edit"):
            try:
                topics, tree_paths = prompt_edit(
                    values["topics"], values["tree_paths"], available_paths
                )
            except ValueError as error:
                print("Edit not saved: {}".format(error))
                continue
            decisions[candidate_id] = decision_record(
                candidate,
                "pending",
                topics,
                tree_paths,
                tree_mapping_status="mapped" if tree_paths else "unmapped",
            )
        elif action in ("r", "reject"):
            reason = input("Optional rejection reason: ").strip()
            decisions[candidate_id] = decision_record(
                candidate,
                "rejected",
                values["topics"],
                values["tree_paths"],
                rejection_reason=reason,
            )
        elif action in ("a", "approve"):
            topics = validate_topics(values["topics"])
            tree_paths = validate_tree_paths(values["tree_paths"], available_paths)
            tree_mapping_status = "mapped" if tree_paths else ""
            if not tree_paths:
                if prompt_yes_no(
                    "No tree path selected. Approve with needs_source_mapping?"
                ):
                    tree_mapping_status = "needs_source_mapping"
                else:
                    print("Approval cancelled; candidate remains pending.")
                    continue
            if flags["outdated"] and not prompt_yes_no(
                "This candidate may be outdated. Approve anyway?"
            ):
                print("Approval cancelled; candidate remains pending.")
                continue
            if flags["access_uncertain"] and not prompt_yes_no(
                "Access is unverified. Approve while retaining that warning?"
            ):
                print("Approval cancelled; candidate remains pending.")
                continue

            conflicts = duplicate_approval_conflicts(
                candidate, decisions, catalog_resources
            )
            if conflicts["same_candidate"]:
                print("Approval blocked: this candidate is already approved.")
                continue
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
                    continue
                confirm_distinct = True
            try:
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
                continue
            decisions[candidate_id] = decision_record(
                candidate,
                "approved",
                topics,
                tree_paths,
                tree_mapping_status=tree_mapping_status,
                link_type=flags["link_type"],
                link_type_source=flags["link_type_source"],
                access_note=flags["access_note"],
                access_uncertain=flags["access_uncertain"],
                outdated_warning=flags["outdated"],
                distinct_resource_confirmed=confirm_distinct,
            )
        else:
            print("Unknown action; candidate remains pending.")
            continue

        save_review_state(decisions_path, state)
        print("Decision saved to {}".format(decisions_path))

    print_summary(candidates, decisions)


def print_summary(candidates, decisions):
    counts = summarize(candidates, decisions)
    print("\nReview summary:")
    for status in ("approved", "rejected", "skipped", "pending", "privacy_blocked"):
        print("  {}: {}".format(status.replace("_", " ").title(), counts[status]))
    if counts["orphaned_saved_decisions"]:
        print("  Orphaned saved decisions: {}".format(counts["orphaned_saved_decisions"]))


def run(argv=None):
    args = parse_args(argv)
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive.")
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
    catalog_resources = load_catalog_resources(args.catalog)
    available_paths = load_tree_paths(args.tree)
    validate_candidate_suggestions(candidates, available_paths)
    state = load_review_state(args.decisions)

    if args.summary:
        print_summary(candidates, state["decisions"])
        return
    interactive_review(
        candidates,
        catalog_resources,
        available_paths,
        state,
        decisions_path,
        revisit_skipped=args.revisit_skipped,
        limit=args.limit,
    )


if __name__ == "__main__":
    try:
        run()
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        sys.exit(1)
