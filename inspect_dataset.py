"""Inspect the local MPS Markdown snapshot without modifying its source files."""

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


CATEGORY_PATTERNS = {
    "Forms": re.compile(
        r"\bforms?\b|\bapplications?\b|\bregistration\b|\bpermissions?\b|"
        r"\bconsent\b|\brequests?\b",
        re.IGNORECASE,
    ),
    "Policies": re.compile(
        r"\bpolic(?:y|ies)\b|\bprocedures?\b|\bregulations?\b|"
        r"\bcode of conduct\b",
        re.IGNORECASE,
    ),
    "Handbooks": re.compile(r"\bhandbooks?\b", re.IGNORECASE),
    "Calendars": re.compile(
        r"\bcalendars?\b|\bschool hours\b|\bschedules?\b",
        re.IGNORECASE,
    ),
    "Staff resources": re.compile(
        r"\bstaff\b|\bemployees?\b|\bhuman resources\b|\bpayroll\b|"
        r"\bbenefits\b|\bteacher resources\b",
        re.IGNORECASE,
    ),
    "Department pages": re.compile(
        r"/departments?/|\bdepartments?\b",
        re.IGNORECASE,
    ),
}

OTHER_DESTINATION_PATTERN = re.compile(
    r"\benrollment\b|\btransportation\b|\bfood services\b|\btechnology\b|"
    r"\bhelp ?desk\b|\bstudent services\b|\blibrary services\b|"
    r"\bresource browser\b|\bservices\b",
    re.IGNORECASE,
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Summarize the local MPS Markdown snapshot and sample useful destinations."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Path to manifest.csv (default: discover it under the repository data directory).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of candidate rows to export (default: 50).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory (default: dataset_inspection_output beside this script).",
    )
    return parser.parse_args()


def find_manifest(explicit_path):
    if explicit_path:
        manifest = explicit_path.resolve()
        if not manifest.is_file():
            raise FileNotFoundError("Manifest not found: {}".format(manifest))
        return manifest

    repository = Path(__file__).resolve().parent
    data_dir = repository / "data"
    search_root = data_dir if data_dir.is_dir() else repository
    matches = sorted(search_root.rglob("manifest.csv"))
    if not matches:
        raise FileNotFoundError(
            "Could not find manifest.csv under {}".format(search_root)
        )
    if len(matches) > 1:
        paths = "\n".join(str(path) for path in matches)
        raise RuntimeError(
            "Found multiple manifest.csv files; select one with --manifest:\n{}".format(
                paths
            )
        )
    return matches[0].resolve()


def find_column(fieldnames, candidates):
    by_normalized_name = {
        name.strip().lower(): name for name in (fieldnames or []) if name
    }
    for candidate in candidates:
        if candidate in by_normalized_name:
            return by_normalized_name[candidate]
    return None


def resolve_document_path(dataset_root, relative_path):
    if not relative_path:
        return None
    candidate = Path(relative_path)
    if not candidate.is_absolute():
        candidate = dataset_root / candidate
    return candidate


def normalize_url(value):
    value = (value or "").strip()
    if not value:
        return ""
    parsed = urlsplit(value)
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            parsed.query,
            "",
        )
    )


def first_heading_and_frontmatter(path):
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], ""

    frontmatter_keys = []
    body_start = 0
    if lines and lines[0].strip() == "---":
        for index, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                body_start = index + 1
                break
            match = re.match(r"^([A-Za-z0-9_-]+)\s*:", line)
            if match:
                frontmatter_keys.append(match.group(1))

    heading = ""
    for line in lines[body_start:]:
        match = re.match(r"^#\s+(.+?)\s*#*\s*$", line)
        if match:
            heading = match.group(1)
            break
    return frontmatter_keys, heading


def classify_candidate(row, columns):
    title = (row.get(columns["title"]) or "").strip()
    url = (row.get(columns["url"]) or "").strip()
    path = (row.get(columns["path"]) or "").strip()
    metadata_text = " ".join((title, url, path))
    matches = []
    score = 0

    for category, pattern in CATEGORY_PATTERNS.items():
        match = pattern.search(metadata_text)
        if not match:
            continue
        title_match = pattern.search(title)
        location = "title" if title_match else "URL/path"
        evidence = title_match.group(0) if title_match else match.group(0)
        matches.append("{} ({}, {!r})".format(category, location, evidence))
        score += 3 if title_match else 2

    other_match = OTHER_DESTINATION_PATTERN.search(metadata_text)
    if other_match:
        location = (
            "title"
            if OTHER_DESTINATION_PATTERN.search(title)
            else "URL/path"
        )
        matches.append(
            "Other useful destination ({}, {!r})".format(
                location, other_match.group(0)
            )
        )
        score += 3 if location == "title" else 2

    if not matches:
        return None

    return {
        "score": score,
        "reason": "Heuristic matches: " + "; ".join(matches),
    }


def markdown_table(rows, headers):
    if not rows:
        return "_None._"
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(str(value).replace("|", "\\|") for value in row)
            + " |"
        )
    return "\n".join(lines)


def run():
    args = parse_args()
    if args.limit < 1:
        raise ValueError("--limit must be at least 1")

    manifest_path = find_manifest(args.manifest)
    dataset_root = manifest_path.parent
    contexts_dir = dataset_root / "contexts"
    if not contexts_dir.is_dir():
        raise FileNotFoundError(
            "Expected contexts directory beside manifest: {}".format(contexts_dir)
        )

    with manifest_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fieldnames = reader.fieldnames or []
        columns = {
            "path": find_column(fieldnames, ["path", "file_path", "local_path"]),
            "title": find_column(fieldnames, ["title", "name"]),
            "url": find_column(fieldnames, ["source_url", "url", "original_url"]),
            "partition": find_column(fieldnames, ["source_partition", "partition"]),
            "type": find_column(fieldnames, ["source_type", "document_type", "type"]),
        }
        if not columns["path"]:
            raise ValueError("Manifest needs a path/file_path/local_path column.")
        rows = list(reader)

    partition_counts = Counter()
    document_type_counts = Counter()
    missing_files = []
    missing_urls = []
    duplicate_urls = defaultdict(list)
    category_counts = Counter()
    candidates = []

    for row_number, row in enumerate(rows, start=2):
        partition = (row.get(columns["partition"]) or "").strip() if columns["partition"] else ""
        document_type = (row.get(columns["type"]) or "").strip() if columns["type"] else ""
        url = (row.get(columns["url"]) or "").strip() if columns["url"] else ""
        title = (row.get(columns["title"]) or "").strip() if columns["title"] else ""
        relative_path = (row.get(columns["path"]) or "").strip()
        local_path = resolve_document_path(dataset_root, relative_path)

        partition_counts[partition or "(missing)"] += 1
        document_type_counts[document_type or "(missing)"] += 1

        if local_path is None or not local_path.is_file():
            missing_files.append((row_number, title, relative_path))
        if not url:
            missing_urls.append((row_number, title, relative_path))
        else:
            duplicate_urls[normalize_url(url)].append((row_number, title, url))

        classified = classify_candidate(row, columns)
        if classified:
            for category in CATEGORY_PATTERNS:
                if category + " (" in classified["reason"]:
                    category_counts[category] += 1
            if "Other useful destination (" in classified["reason"]:
                category_counts["Other useful destinations"] += 1
            candidates.append(
                {
                    "score": classified["score"],
                    "title": title or "(missing title)",
                    "url": url,
                    "partition": partition,
                    "document_type": document_type,
                    "path": relative_path,
                    "reason": classified["reason"],
                }
            )

    duplicate_groups = [
        (url, entries)
        for url, entries in duplicate_urls.items()
        if len(entries) > 1
    ]
    duplicate_groups.sort(key=lambda item: (-len(item[1]), item[0]))
    duplicate_row_count = sum(len(entries) for _, entries in duplicate_groups)

    file_count = sum(1 for _ in contexts_dir.rglob("*.md"))
    sample_path = next(contexts_dir.rglob("*.md"), None)
    frontmatter_keys, first_heading = (
        first_heading_and_frontmatter(sample_path) if sample_path else ([], "")
    )

    candidates.sort(
        key=lambda item: (
            -item["score"],
            item["title"].casefold(),
            item["url"].casefold(),
        )
    )
    selected = candidates[: args.limit]

    output_dir = (
        args.output_dir.resolve()
        if args.output_dir
        else Path(__file__).resolve().parent / "dataset_inspection_output"
    )
    if output_dir == dataset_root or dataset_root in output_dir.parents:
        raise ValueError("Output directory must not be inside the snapshot.")
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "dataset_inspection_report.md"
    candidates_path = output_dir / "dataset_candidates.csv"

    partition_table = markdown_table(
        sorted(partition_counts.items(), key=lambda item: (-item[1], item[0])),
        ["Source partition", "Manifest rows"],
    )
    type_table = markdown_table(
        sorted(document_type_counts.items(), key=lambda item: (-item[1], item[0])),
        ["Document type (`source_type`)", "Manifest rows"],
    )
    category_table = markdown_table(
        [(name, category_counts[name]) for name in CATEGORY_PATTERNS]
        + [("Other useful destinations", category_counts["Other useful destinations"])],
        ["Heuristic category", "Matching documents"],
    )
    duplicate_table = markdown_table(
        [
            (url, len(entries), ", ".join(str(entry[0]) for entry in entries[:5]))
            for url, entries in duplicate_groups[:10]
        ],
        ["Normalized source URL", "Rows", "Manifest row numbers (first 5)"],
    )

    report = "\n".join(
        [
            "# MPS Snapshot Inspection",
            "",
            "## Dataset and format",
            "",
            "- Manifest: `{}`".format(manifest_path),
            "- Contexts directory: `{}`".format(contexts_dir),
            "- Manifest rows: **{}**".format(len(rows)),
            "- Markdown files found under `contexts`: **{}**".format(file_count),
            "- Manifest columns: `{}`".format("`, `".join(fieldnames)),
            "- Sample Markdown file: `{}`".format(sample_path or "(none found)"),
            "- Frontmatter keys: `{}`".format(", ".join(frontmatter_keys) or "(none detected)"),
            "- First Markdown heading: `{}`".format(first_heading or "(none detected)"),
            "",
            "The manifest's `source_type` values are reported as document-type metadata; "
            "they are not inferred classifications.",
            "",
            "## Manifest counts",
            "",
            "### Source partition",
            "",
            partition_table,
            "",
            "### Document type",
            "",
            type_table,
            "",
            "## File and URL checks",
            "",
            "- Manifest rows with missing/unreadable local files: **{}**".format(len(missing_files)),
            "- Manifest rows with missing source URLs: **{}**".format(len(missing_urls)),
            "- Duplicate URL groups after lowercasing scheme/host, removing fragments, "
            "and trimming trailing path slashes: **{}**".format(len(duplicate_groups)),
            "- Rows participating in those duplicate groups: **{}**".format(duplicate_row_count),
            "",
            "Duplicate examples:",
            "",
            duplicate_table,
            "",
            "## Potential resource categories",
            "",
            "These are overlapping heuristic counts based on manifest title, URL, and path. "
            "They are not verified resource classifications.",
            "",
            category_table,
            "",
            "## Candidate sample",
            "",
            "Exported **{}** of **{}** heuristic candidates to `{}`. "
            "The CSV preserves title, original URL, source partition, source type, "
            "manifest path, and the matched heuristic reason.".format(
                len(selected), len(candidates), candidates_path
            ),
            "",
            "Selection is deterministic: title matches rank ahead of URL/path matches; "
            "ties sort by title and URL. Review candidates before using them as catalog resources.",
            "",
            "## Traceability notes",
            "",
            "- Candidate reasons name the matched heuristic and whether it came from the title or URL/path.",
            "- A missing URL/file or duplicate URL is counted by manifest row, not silently discarded.",
            "- The inspection reads Markdown only to describe the sample file format; candidate classification "
            "uses manifest metadata (title, URL, path), not an LLM or a new model.",
            "",
        ]
    )
    report_path.write_text(report, encoding="utf-8")

    with candidates_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "title",
                "original_url",
                "source_partition",
                "document_type",
                "local_file_path",
                "reason_for_selection",
            ],
        )
        writer.writeheader()
        for item in selected:
            writer.writerow(
                {
                    "title": item["title"],
                    "original_url": item["url"],
                    "source_partition": item["partition"],
                    "document_type": item["document_type"],
                    "local_file_path": item["path"],
                    "reason_for_selection": item["reason"],
                }
            )

    print("MPS snapshot inspection complete.")
    print("Manifest rows: {}".format(len(rows)))
    print("Markdown files: {}".format(file_count))
    print("Missing files: {}".format(len(missing_files)))
    print("Missing source URLs: {}".format(len(missing_urls)))
    print(
        "Duplicate URL groups: {} ({} rows)".format(
            len(duplicate_groups), duplicate_row_count
        )
    )
    print("Heuristic candidates: {}; exported: {}".format(len(candidates), len(selected)))
    print("Report: {}".format(report_path))
    print("Candidate sample: {}".format(candidates_path))


if __name__ == "__main__":
    try:
        run()
    except (FileNotFoundError, RuntimeError, ValueError, csv.Error) as error:
        print("Error: {}".format(error), file=sys.stderr)
        sys.exit(1)
