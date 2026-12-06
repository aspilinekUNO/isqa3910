"""Build a deterministic, review-only resource candidate batch from the MPS snapshot."""

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


ROOT = Path(__file__).resolve().parent
DEFAULT_MANIFEST = ROOT / "data" / "MPS_Parsed_Content_2026-10-01" / "manifest.csv"
DEFAULT_CATALOG = ROOT / "resource_catalog_candidate.json"
DEFAULT_TREE = ROOT / "information_tree.json"
OUTPUT_DIR = ROOT / "resource_candidate_discovery_output"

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

CATEGORY_RULES = {
    "forms": (
        re.compile(r"\bforms?\b|\bapplications?\b|\bregistration\b|\bconsent\b", re.I),
        re.compile(r"\bform\b|\bapplication\b|\bsubmit\b|\bdownload\b|\bcomplete\b", re.I),
    ),
    "policies": (
        re.compile(r"\bpolic(?:y|ies)\b|\bcode of conduct\b|\bregulations?\b", re.I),
        re.compile(r"\bpolicy\b|\bpolicies\b|\bboard\b|\bregulation\b|\bshall\b", re.I),
    ),
    "handbooks": (
        re.compile(r"\bhandbooks?\b", re.I),
        re.compile(r"\bhandbook\b|\bcontents\b|\bsection\b|\bguide\b", re.I),
    ),
    "calendars": (
        re.compile(r"\bcalendars?\b|\bschool hours\b|\bschedules?\b", re.I),
        re.compile(
            r"\bcalendar\b|\bschedule\b|\bstart time\b|\bend time\b|"
            r"\bjan(?:uary)?\b|\bfeb(?:ruary)?\b|\bmar(?:ch)?\b|\bapr(?:il)?\b",
            re.I,
        ),
    ),
    "staff_tools": (
        re.compile(
            r"\bstaff\b|\bemployees?\b|\bteacher\b|\bpayroll\b|\bbenefits\b|"
            r"\bportal\b|\bhelp ?desk\b|\baccess center\b",
            re.I,
        ),
        re.compile(
            r"\bstaff\b|\bemployees?\b|\blog ?in\b|\bsign in\b|\baccount\b|"
            r"\bportal\b|\bsystem\b|\baccess\b|\bresources\b",
            re.I,
        ),
    ),
    "department_resources": (
        re.compile(r"/departments?/|\bdepartments?\b", re.I),
        re.compile(
            r"\bdepartment\b|\bservices\b|\bcontact\b|\bresources\b|"
            r"\bprogram\b|\bdivision\b",
            re.I,
        ),
    ),
    "procedures": (
        re.compile(r"\bprocedures?\b|\bhow to\b|\bsteps\b|\bguidelines\b", re.I),
        re.compile(r"\bprocedure\b|\bsteps\b|\bhow to\b|\bguidelines\b|\bprocess\b", re.I),
    ),
    "guides": (
        re.compile(r"\bguides?\b|\bmanuals?\b|\binstructions?\b", re.I),
        re.compile(r"\bguide\b|\binstructions?\b|\bhow to\b|\bmanual\b|\bsteps\b", re.I),
    ),
}

NAVIGATION_TITLE = re.compile(
    r"^(home|about|contact|search|site map|sitemap|directory|"
    r"announcements?|page not found|404)(\s*[|—-].*)?$",
    re.I,
)
ANNOUNCEMENT_TITLE = re.compile(
    r"\b(announcements?|newsletters?|weekly news|news update|bulletins?|updates?)\b",
    re.I,
)
DATE_IN_TITLE = re.compile(r"\b(?:19|20)\d{2}\b")

PRIVACY_TITLE = re.compile(
    r"\b(student|pupil|child|children)\b.{0,50}\b("
    r"record|grade|address|phone|email|health|medical|iep|504|roster|"
    r"photo|picture|login|password|attendance)\b|"
    r"\b(passwords?|credentials?|student roster|class roster|student photos?)\b",
    re.I,
)
PRIVACY_CONTENT = re.compile(
    r"\b(student|pupil|child|children)\b.{0,70}\b("
    r"grade|address|phone number|email address|medical|diagnosis|"
    r"iep|504|roster|password|login credentials)\b",
    re.I,
)
PHOTO_CONTENT = re.compile(
    r"\b(student|pupil|child|children|team)\b.{0,50}\b("
    r"photos?|pictures?|images?|gallery|yearbook)\b|"
    r"\b(photos?|pictures?|images?|gallery|yearbook)\b.{0,50}\b"
    r"(student|pupil|child|children|team)\b",
    re.I,
)
SECRET_CONTENT = re.compile(
    r"\b(password|passcode|secret|api key|access token)\s*[:=]\s*\S+",
    re.I,
)

EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
)
SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
ADDRESS_PATTERN = re.compile(
    r"\b\d{1,5}\s+[\w.-]+(?:\s+[\w.-]+){0,3}\s+"
    r"(?:street|st|road|rd|avenue|ave|drive|dr|lane|ln|court|ct)\b",
    re.I,
)

TOPIC_SIGNALS = (
    ("Students", re.compile(r"\b(student|students|pupil|pupils)\b", re.I)),
    ("Academics", re.compile(r"\b(curriculum|academic|assessment|course|learning|instruction)\b", re.I)),
    ("Activities & Athletics", re.compile(r"\b(athletic|athletics|sports?|activities|clubs?|fine arts|performances?)\b", re.I)),
    ("Attendance", re.compile(r"\battendance\b", re.I)),
    ("Enrollment", re.compile(r"\b(enrollment|new student registration|school transfer|student registration)\b", re.I)),
    ("Health & Wellness", re.compile(r"\b(health|wellness|medical|mental health)\b", re.I)),
    ("Families", re.compile(r"\b(famil(?:y|ies)|parent|parents|guardian)\b", re.I)),
    ("Staff", re.compile(r"\b(staff|employee|employees|teacher|teachers|human resources|payroll)\b", re.I)),
    ("Departments", re.compile(r"/departments?/|\bdepartment\b", re.I)),
    ("Policies & Forms", re.compile(r"\b(policy|policies|form|forms|handbook|handbooks|procedure|procedures)\b", re.I)),
    ("District Information", re.compile(r"\b(district calendar|board of education|district-wide|district information)\b", re.I)),
)

TREE_RULES = (
    (re.compile(r"\bsports? physical\b|\bpre[- ]participation clearance\b", re.I),
     ("Activities & Athletics", "Sports & Participation", "Sports physical forms")),
    (re.compile(r"\bpre[- ]participation clearance\b", re.I),
     ("Activities & Athletics", "Sports & Participation", "Pre-participation clearance")),
    (re.compile(r"\bactivity forms?\b|\bathletic forms?\b", re.I),
     ("Activities & Athletics", "Sports & Participation", "Activity forms")),
    (re.compile(r"\b(activity|athletic|sports?) transportation\b", re.I),
     ("Activities & Athletics", "Activity Operations", "Activity transportation")),
    (re.compile(r"\bfacility use\b", re.I),
     ("Activities & Athletics", "Activity Operations", "Facility use")),
    (re.compile(r"\b(code of conduct|student conduct|discipline)\b", re.I),
     ("Students & Student Services", "Attendance & Conduct", "Student conduct")),
    (re.compile(r"\battendance\b", re.I),
     ("Students & Student Services", "Attendance & Conduct", "Attendance reporting")),
    (re.compile(r"\bnew student enrollment\b|\benrollment portal\b", re.I),
     ("Students & Student Services", "Enrollment & Records", "New student enrollment")),
    (re.compile(r"\bannual updates?\b", re.I),
     ("Students & Student Services", "Enrollment & Records", "Annual updates")),
    (re.compile(r"\bwithin[- ]district transfer\b|\bschool transfers?\b", re.I),
     ("Students & Student Services", "Enrollment & Records", "School transfers")),
    (re.compile(r"\bstudent information system\b|\bgradebook\b", re.I),
     ("Students & Student Services", "Enrollment & Records", "Student information systems")),
    (re.compile(r"\bfree.{0,10}reduced meals?\b|\bmeal assistance\b", re.I),
     ("School Operations", "Food & Nutrition", "Free/reduced meals")),
    (re.compile(r"\bmenus?\b", re.I),
     ("School Operations", "Food & Nutrition", "Menus")),
    (re.compile(r"\bmeal payments?\b|\bmy school bucks\b", re.I),
     ("School Operations", "Food & Nutrition", "Meal payments")),
    (re.compile(r"\bfood services?\b", re.I),
     ("School Operations", "Food & Nutrition", "Food services")),
    (re.compile(r"\b(staff forms?|employee forms?|hr forms?|human resources documents?)\b", re.I),
     ("Policies, Forms & Compliance", "Forms & Documents", "Staff forms")),
    (re.compile(r"\b(student forms?|enrollment applications?)\b", re.I),
     ("Policies, Forms & Compliance", "Forms & Documents", "Student forms")),
    (re.compile(r"\bhandbooks?\b", re.I),
     ("Policies, Forms & Compliance", "Forms & Documents", "Handbooks")),
    (re.compile(r"\btechnology polic(?:y|ies)\b", re.I),
     ("Policies, Forms & Compliance", "Policies", "Technology policies")),
    (re.compile(r"/board/policies(?:/|$)|\bboard polic(?:y|ies)\b", re.I),
     ("Policies, Forms & Compliance", "Policies", "Board policies")),
    (re.compile(r"\bboard polic(?:y|ies)\b", re.I),
     ("Policies, Forms & Compliance", "Policies", "Board policies")),
    (re.compile(r"\bpersonnel polic(?:y|ies)\b", re.I),
     ("Policies, Forms & Compliance", "Policies", "Personnel policies")),
    (re.compile(r"\bstudent polic(?:y|ies)\b", re.I),
     ("Policies, Forms & Compliance", "Policies", "Student policies")),
    (re.compile(r"\b(administrative calendar)\b", re.I),
     ("Calendars & Communications", "Schedules", "Administrative calendar")),
    (re.compile(r"\bschool hours\b", re.I),
     ("Calendars & Communications", "Schedules", "School hours")),
    (re.compile(r"\bdistrict calendar\b|\bschool calendar\b", re.I),
     ("Calendars & Communications", "Schedules", "District calendar")),
    (re.compile(r"\bpayroll\b|\bpay statement\b", re.I),
     ("Staff & Employee Services", "Human Resources", "Payroll and pay statements")),
    (re.compile(r"\bbenefits?\b", re.I),
     ("Staff & Employee Services", "Human Resources", "Benefits and insurance")),
    (re.compile(r"\b(leave|fmla|absence)\b", re.I),
     ("Staff & Employee Services", "Human Resources", "Leave and absences")),
    (re.compile(r"\b(technology help ?desk|help ?desk ticket|tech support)\b", re.I),
     ("Technology & Digital Services", "Help & Support", "Technology Help Desk")),
    (re.compile(r"\b(submit a support ticket|support request)\b", re.I),
     ("Technology & Digital Services", "Help & Support", "Submit a support ticket")),
    (re.compile(r"\bclasslink\b|\bsingle sign[- ]on\b", re.I),
     ("Technology & Digital Services", "Systems & Security", "ClassLink")),
    (re.compile(r"\beFinance\b", re.I),
     ("School Operations", "Finance & Purchasing", "eFinance")),
    (re.compile(r"\bpurchasing\b|\btechnology ordering\b", re.I),
     ("School Operations", "Finance & Purchasing", "Purchasing")),
    (re.compile(r"\blibrary services\b", re.I),
     ("Teaching & Learning", "Classroom Resources", "Library services")),
    (re.compile(r"\brequired training\b", re.I),
     ("Staff & Employee Services", "Professional Learning", "Required training")),
    (re.compile(r"\b(staff development|professional learning)\b", re.I),
     ("Staff & Employee Services", "Professional Learning", "Staff development")),
    (re.compile(r"\belementary math\b|\bmath resources\b", re.I),
     ("Teaching & Learning", "Curriculum & Instruction", "Math resources")),
    (re.compile(r"\bscience resources?\b|\bscience curriculum\b", re.I),
     ("Teaching & Learning", "Curriculum & Instruction", "Science resources")),
    (re.compile(r"\bsocial studies\b", re.I),
     ("Teaching & Learning", "Curriculum & Instruction", "Social studies")),
    (re.compile(r"\bworld languages?\b", re.I),
     ("Teaching & Learning", "Curriculum & Instruction", "World languages")),
    (re.compile(r"\bfine arts\b|\bperformance calendar\b", re.I),
     ("Activities & Athletics", "Activity Operations", "Fine arts activities")),
    (re.compile(r"\belementary curriculum\b", re.I),
     ("Teaching & Learning", "Curriculum & Instruction", "Elementary curriculum")),
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate a review-only batch of MPS resource candidates."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--tree", type=Path, default=DEFAULT_TREE)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--partition", help="Optionally restrict the batch to one source_partition.")
    return parser.parse_args()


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


def normalize_title(value):
    value = re.sub(r"\s*[|—-]\s*Millard Public Schools\s*$", "", value or "", flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def column(fieldnames, *names):
    lookup = {name.strip().casefold(): name for name in (fieldnames or []) if name}
    for name in names:
        if name.casefold() in lookup:
            return lookup[name.casefold()]
    return None


def strip_frontmatter(text):
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                return "\n".join(lines[index + 1 :])
    return text


def clean_document_body(text, title):
    lines = strip_frontmatter(text).splitlines()
    title_key = normalize_title(title)
    matching_headings = [
        index
        for index, line in enumerate(lines)
        if line.startswith("# ")
        and normalize_title(line[2:].strip()) == title_key
    ]
    if matching_headings:
        lines = lines[matching_headings[-1] + 1 :]
    else:
        first_heading = next(
            (index for index, line in enumerate(lines) if line.startswith("# ")),
            None,
        )
        if first_heading is not None:
            lines = lines[first_heading + 1 :]

    kept = []
    for line in lines:
        value = line.strip()
        if re.match(r"^(updated date|select a language|close menu)\b", value, re.I):
            continue
        if value.startswith("## Contact emails on this page"):
            break
        if normalize_title(value) == title_key:
            continue
        if not value:
            kept.append("")
            continue
        if re.fullmatch(r"(menu|close menu|open submenu|search|contact|language)", value, re.I):
            continue
        if re.fullmatch(r"[-*]\s*(about|board of education|departments|schools|parentvue|resources|careers|contact|search|language)\s*", value, re.I):
            continue
        if "open submenu" in value.casefold():
            continue
        kept.append(value)
    return "\n".join(kept)


def privacy_flags(title, url, document_type, content):
    flags = []
    header = "{} {}".format(title, url)
    if PRIVACY_TITLE.search(header):
        flags.append("sensitive_title")
    if PRIVACY_CONTENT.search(content):
        flags.append("student_sensitive_content")
    if PHOTO_CONTENT.search(header) or PHOTO_CONTENT.search(content):
        flags.append("possible_student_photos")
    if SECRET_CONTENT.search(content) or re.search(r"\b(password|credentials?|access token)\b", header, re.I):
        flags.append("possible_credentials")
    if document_type.casefold() == "md_images" and re.search(
        r"\b(student|pupil|child|team|photo|picture|yearbook)\b", header + " " + content, re.I
    ):
        flags.append("image_document_manual_review")
    return sorted(set(flags))


def redact_excerpt(value):
    value = EMAIL_PATTERN.sub("[email redacted]", value)
    value = PHONE_PATTERN.sub("[phone redacted]", value)
    value = SSN_PATTERN.sub("[number redacted]", value)
    value = ADDRESS_PATTERN.sub("[address redacted]", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > 280:
        value = value[:277].rsplit(" ", 1)[0] + "..."
    return value


def evidence_excerpt(content, patterns, title):
    navigation_terms = re.compile(
        r"\b(menu|about|board of education|departments|schools|parentvue|"
        r"resources|careers|contact|search|language|superintendent|"
        r"strategic plan|history of millard|annual report|financial information|"
        r"community involvement|district news|open submenu|close submenu)\b",
        re.I,
    )
    normalized_title = normalize_title(title)
    paragraphs = re.split(r"\n\s*\n", content)
    for paragraph in paragraphs:
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", paragraph)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"^[#>*\-\s]+", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 60 or len(text.split()) < 9:
            continue
        if normalize_title(text) == normalized_title:
            continue
        if len(navigation_terms.findall(text)) >= 4:
            continue
        if patterns and not any(pattern.search(text) for pattern in patterns):
            continue
        if re.fullmatch(r"(menu|about|contact|search|resources|schools)\b.*", text, re.I):
            continue
        return redact_excerpt(text)

    lines = [re.sub(r"^[#>*\-\s]+", "", line).strip() for line in content.splitlines()]
    for index, line in enumerate(lines):
        if len(line) < 20 or not any(pattern.search(line) for pattern in patterns or []):
            continue
        excerpt = " ".join(part for part in lines[index : index + 4] if part)
        if len(excerpt) >= 40 and len(navigation_terms.findall(excerpt)) < 4:
            return redact_excerpt(excerpt)
    return ""


def candidate_categories(title, url, document_type, content):
    title_url = "{} {}".format(title, url)
    categories = []
    evidence = []
    for category, (identity_pattern, corroboration_pattern) in CATEGORY_RULES.items():
        identity = identity_pattern.search(title_url)
        body_evidence = corroboration_pattern.search(content)
        if not identity or not body_evidence:
            continue
        if len(re.sub(r"\s+", "", content)) < 180:
            continue
        if category == "policies":
            paragraphs = re.split(r"\n\s*\n", content)
            has_policy_prose = any(
                len(paragraph.split()) >= 15
                and len(paragraph) >= 100
                and re.search(r"[.!?]", paragraph)
                and not paragraph.lstrip().startswith(("-", "*"))
                for paragraph in paragraphs
            )
            if not has_policy_prose:
                continue
        categories.append(category)
        evidence.append(
            "{}: title/URL {!r}; body {!r}".format(
                category, identity.group(0), body_evidence.group(0)
            )
        )
    return categories, evidence


def topic_suggestions(text):
    return [topic for topic, pattern in TOPIC_SIGNALS if pattern.search(text)]


def tree_suggestions(text, existing_paths):
    suggestions = []
    for pattern, key in TREE_RULES:
        if not pattern.search(text):
            continue
        path_text = " > ".join(key)
        if path_text in existing_paths and path_text not in suggestions:
            suggestions.append(path_text)
    return suggestions


def is_low_value(title, url):
    if NAVIGATION_TITLE.match((title or "").strip()):
        return "navigation_or_landing_page"
    path = urlsplit(url or "").path.casefold().rstrip("/")
    if "/district-news/" in path or "/announcements/" in path:
        return "news_or_announcement_page"
    if path in ("", "/"):
        return "homepage"
    if re.search(r"/(search|sitemap|site-map|login|user/login)$", path):
        return "navigation_or_login_page"
    return ""


def outdated_announcement(title, reference_date):
    if not ANNOUNCEMENT_TITLE.search(title or ""):
        return False
    years = [int(value) for value in DATE_IN_TITLE.findall(title or "")]
    return bool(years and max(years) < reference_date.year)


def stable_candidate_id(url, title, content_hash, used_ids):
    identity = "{}\n{}\n{}".format(
        normalize_url(url), normalize_title(title), content_hash
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    for length in (12, 16, 20, 24, 32, 64):
        candidate_id = "CAND-" + digest[:length].upper()
        if candidate_id not in used_ids:
            used_ids.add(candidate_id)
            return candidate_id
    raise RuntimeError("Unable to generate a unique candidate ID.")


def load_tree_paths(tree):
    paths = set()
    for category in tree.get("categories", []):
        for child in category.get("children", []):
            for topic in child.get("topics", []):
                paths.add(" > ".join((category["label"], child["label"], topic["label"])))
    return paths


def read_markdown(path, title):
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return clean_document_body(raw, title)


def run():
    args = parse_args()
    if args.batch_size < 1 or args.offset < 0:
        raise ValueError("--batch-size must be positive and --offset cannot be negative")
    for required in (args.manifest, args.catalog, args.tree):
        if not required.is_file():
            raise FileNotFoundError("Required input file not found: {}".format(required))

    snapshot_root = args.manifest.resolve().parent
    contexts = snapshot_root / "contexts"
    if not contexts.is_dir():
        raise FileNotFoundError("Expected contexts directory: {}".format(contexts))
    if OUTPUT_DIR == snapshot_root or snapshot_root in OUTPUT_DIR.parents:
        raise ValueError("Candidate output directory must be separate from the snapshot.")

    with args.manifest.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        columns = {
            "path": column(fields, "path", "file_path", "local_path"),
            "title": column(fields, "title", "name"),
            "url": column(fields, "source_url", "url", "original_url"),
            "partition": column(fields, "source_partition", "partition"),
            "type": column(fields, "source_type", "document_type", "type"),
            "modified": column(fields, "file_modified_utc", "modified", "fetched_at"),
            "hash": column(fields, "sha256", "content_hash"),
        }
        if not columns["path"] or not columns["title"] or not columns["url"]:
            raise ValueError("Manifest must provide path, title, and source_url columns.")
        all_rows = list(reader)

    if args.partition:
        selected_source = [
            (index, row)
            for index, row in enumerate(all_rows)
            if (row.get(columns["partition"]) or "").strip().casefold()
            == args.partition.casefold()
        ]
    else:
        selected_source = list(enumerate(all_rows))
    batch = selected_source[args.offset : args.offset + args.batch_size]
    if not batch:
        raise ValueError("The requested batch is empty.")

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    existing_resources = catalog.get("resources", [])
    existing_ids = {item.get("id") for item in existing_resources if item.get("id")}
    existing_pairs = {
        (normalize_url(item.get("url", "")), normalize_title(item.get("title", "")))
        for item in existing_resources
        if item.get("url") and item.get("title")
    }
    existing_urls = {
        normalize_url(item.get("url", ""))
        for item in existing_resources
        if item.get("url")
    }
    tree = json.loads(args.tree.read_text(encoding="utf-8"))
    available_tree_paths = load_tree_paths(tree)

    file_dates = []
    if columns["modified"]:
        for row in all_rows:
            raw_date = (row.get(columns["modified"]) or "").strip()
            try:
                file_dates.append(datetime.fromisoformat(raw_date.replace("Z", "+00:00")))
            except ValueError:
                continue
    reference_date = max(file_dates).date() if file_dates else datetime.utcnow().date()

    candidates = []
    privacy_rows = []
    low_value_excluded = 0
    outdated_excluded = 0
    insufficient_content_excluded = 0
    duplicate_catalog = 0
    duplicate_batch = 0
    shared_url_review = 0
    missing_files_skipped = 0
    missing_urls_skipped = 0
    seen_content_hashes = set()
    seen_url_titles = set()
    used_ids = set(existing_ids)
    uncertain = 0
    category_counts = defaultdict(int)

    for manifest_index, row in batch:
        title = (row.get(columns["title"]) or "").strip()
        url = (row.get(columns["url"]) or "").strip()
        partition = (row.get(columns["partition"]) or "").strip() if columns["partition"] else ""
        document_type = (row.get(columns["type"]) or "").strip() if columns["type"] else ""
        relative_path = (row.get(columns["path"]) or "").strip()
        document_path = snapshot_root / relative_path
        if not document_path.is_file():
            missing_files_skipped += 1
            continue
        if not url:
            missing_urls_skipped += 1
            continue

        content = read_markdown(document_path, title)
        flags = privacy_flags(title, url, document_type, content)
        if flags:
            privacy_rows.append(
                {
                    "manifest_row": manifest_index + 2,
                    "reason_codes": ";".join(flags),
                    "action": "excluded; manual privacy review required",
                }
            )
            continue

        low_value_reason = is_low_value(title, url)
        if low_value_reason:
            low_value_excluded += 1
            continue
        if outdated_announcement(title, reference_date):
            outdated_excluded += 1
            continue

        categories, category_evidence = candidate_categories(
            title, url, document_type, content
        )
        if not categories:
            if len(re.sub(r"\s+", "", content)) < 180:
                insufficient_content_excluded += 1
            continue

        url_key = normalize_url(url)
        title_key = normalize_title(title)
        pair = (url_key, title_key)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if pair in existing_pairs:
            duplicate_catalog += 1
            continue
        if pair in seen_url_titles or digest in seen_content_hashes:
            duplicate_batch += 1
            continue
        seen_url_titles.add(pair)
        seen_content_hashes.add(digest)

        review_flags = []
        if url_key in existing_urls:
            shared_url_review += 1
            review_flags.append(
                "shares_catalog_url_but_title_differs; verify this is not a hub-page duplicate"
            )

        evidence_patterns = [
            rule[1] for category, rule in CATEGORY_RULES.items() if category in categories
        ]
        excerpt = evidence_excerpt(content, evidence_patterns, title)
        if not excerpt:
            excerpt = evidence_excerpt(content, [], title)
        if not excerpt:
            insufficient_content_excluded += 1
            continue

        signal_text = "{} {}".format(title, url)
        topics = topic_suggestions(signal_text)
        tree_paths = tree_suggestions(signal_text, available_tree_paths)
        if not topics:
            review_flags.append("broad_topic_uncertain")
        if not tree_paths:
            review_flags.append("tree_placement_uncertain")
        if review_flags:
            uncertain += 1
        for category in categories:
            category_counts[category] += 1

        reason = "Title/URL and document content support: {}. {}".format(
            ", ".join(categories), "; ".join(category_evidence)
        )
        candidate_id = stable_candidate_id(url, title, digest, used_ids)
        candidates.append(
            {
                "candidate_id": candidate_id,
                "title": title,
                "source_url": url,
                "source_partition": partition,
                "document_type": document_type,
                "local_document_path": relative_path,
                "evidence_excerpt": excerpt,
                "suggested_topics": [topic for topic in ALLOWED_TOPICS if topic in topics],
                "suggested_tree_paths": tree_paths,
                "reason_for_selection": reason,
                "review_status": "pending",
                "review_flags": review_flags,
            }
        )

    summary = {
        "manifest": str(args.manifest.resolve()),
        "catalog": str(args.catalog.resolve()),
        "information_tree": str(args.tree.resolve()),
        "source_partition_filter": args.partition,
        "batch_size_requested": args.batch_size,
        "batch_offset": args.offset,
        "manifest_rows_in_scope": len(selected_source),
        "documents_in_batch": len(batch),
        "missing_files_skipped": missing_files_skipped,
        "missing_urls_skipped": missing_urls_skipped,
        "candidate_count": len(candidates),
        "duplicates_excluded_against_catalog": duplicate_catalog,
        "duplicate_documents_excluded_within_batch": duplicate_batch,
        "possible_catalog_url_collisions_flagged": shared_url_review,
        "low_value_navigation_excluded": low_value_excluded,
        "outdated_announcements_excluded": outdated_excluded,
        "insufficient_content_excluded": insufficient_content_excluded,
        "possible_privacy_concerns_excluded": len(privacy_rows),
        "uncertain_classifications": uncertain,
        "candidate_categories": dict(sorted(category_counts.items())),
        "allowed_topics": list(ALLOWED_TOPICS),
        "generated_at_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    candidate_output = OUTPUT_DIR / "resource_candidates.json"
    summary_output = OUTPUT_DIR / "discovery_summary.json"
    privacy_output = OUTPUT_DIR / "privacy_review.csv"
    candidate_output.write_text(
        json.dumps({"schema_version": "1.0", "candidates": candidates}, indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    with privacy_output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["manifest_row", "reason_codes", "action"]
        )
        writer.writeheader()
        writer.writerows(privacy_rows)

    print("Resource candidate batch complete.")
    print("Partition filter: {}".format(args.partition or "(all partitions)"))
    print("Documents scanned: {}".format(len(batch)))
    print("Candidates found: {}".format(len(candidates)))
    print(
        "Duplicates excluded: {} catalog / {} within batch".format(
            duplicate_catalog, duplicate_batch
        )
    )
    print("Uncertain classifications: {}".format(uncertain))
    print("Possible privacy concerns excluded: {}".format(len(privacy_rows)))
    print("Candidates: {}".format(candidate_output))
    print("Summary: {}".format(summary_output))
    print("Privacy review flags (no document content): {}".format(privacy_output))


if __name__ == "__main__":
    try:
        run()
    except (csv.Error, FileNotFoundError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        sys.exit(1)
