"""Build a deterministic, review-only resource candidate batch from the MPS snapshot."""

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "MPS_Parsed_Content_2026-10-01" / "manifest.csv"
DEFAULT_CATALOG = ROOT / "resource_catalog_candidate.json"
DEFAULT_TREE = ROOT / "information_tree.json"
OUTPUT_DIR = ROOT / "resource_candidate_discovery_output"
DEFAULT_SEED = 20261205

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
        re.compile(
            r"\bforms?\b|\bapplications?\b|\bregistration\b|\bconsent\b|"
            r"\bschool[- ]parent compacts?\b",
            re.I,
        ),
        re.compile(
            r"\bform\b|\bapplication\b|\bsubmit\b|\bdownload\b|\bcomplete\b|"
            r"\bagreement\b|\bcompact\b",
            re.I,
        ),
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
            r"\bpayroll\b|\bbenefits\b|\bportal\b|\bhelp ?desk\b|"
            r"\baccess center\b|\bstaff systems?\b|\bstaff tools?\b|"
            r"\bemployee resources?\b|\bhuman resources\b",
            re.I,
        ),
        re.compile(
            r"\blog ?in\b|\bsign in\b|\baccount\b|\bportal\b|"
            r"\bsystem\b|\baccess\b|\bresources\b",
            re.I,
        ),
    ),
    "staff_directories": (
        re.compile(
            r"\b(staff|faculty|employee|teacher)\s+(directory|roster|list)\b|"
            r"/(?:about/)?staff/?$|/staff-directory|"
            r"\b[a-z][\w'-]+\s+staff\s+(?:20\d{2}(?:-\d{2})?|"
            r"directory|roster)\b",
            re.I,
        ),
        re.compile(
            r"\b(principal|teacher|staff member|custodian|secretary|"
            r"nurse|librarian|para(?:professional)?|employee)\b",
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
        re.compile(
            r"\bguides?\b|\bmanuals?\b|\binstructions?\b|\bchecklists?\b",
            re.I,
        ),
        re.compile(
            r"\bguide\b|\binstructions?\b|\bhow to\b|\bmanual\b|"
            r"\bsteps\b|\bchecklist\b",
            re.I,
        ),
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
YEAR_RANGE_IN_TITLE = re.compile(
    r"\b(?P<start>(?:19|20)?\d{2})[-–/](?P<end>(?:19|20)?\d{2})\b"
)
ACADEMIC_MATERIAL_TITLE = re.compile(
    r"\b(worksheet|quiz|test|homework|assignment|practice|lesson|unit|chapter)\b|"
    r"\bvertex\s+form\b",
    re.I,
)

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
    parser.add_argument(
        "--sampling-strategy",
        choices=("stratified", "sequential"),
        default="stratified",
        help="Stratified sampling is reproducible and covers partition/type strata first.",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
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
        if category == "forms" and (
            ACADEMIC_MATERIAL_TITLE.search(title)
            or re.search(r"\bgoogle forms\b", title, re.I)
        ):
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
    if re.search(r"/(?:about/)?staff/[^/]+$", path):
        return "individual_staff_profile"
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


def potentially_outdated_resource(title, reference_date):
    range_match = YEAR_RANGE_IN_TITLE.search(title or "")
    if range_match:
        reference_year = reference_date.year

        def full_year(value):
            year = int(value)
            if len(value) == 2:
                year += (reference_year // 100) * 100
                if year > reference_year + 1:
                    year -= 100
            return year

        start_year = full_year(range_match.group("start"))
        end_year = full_year(range_match.group("end"))
        if end_year < start_year:
            end_year += 100
        return end_year < reference_year or (
            end_year == reference_year and reference_date.month >= 8
        )
    years = [int(value) for value in DATE_IN_TITLE.findall(title or "")]
    return bool(years and max(years) < reference_date.year - 1)


def stable_candidate_id(url, title, content_hash, reserved_ids=None):
    identity = "{}\n{}\n{}".format(
        normalize_url(url), normalize_title(title), content_hash
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    candidate_id = "CAND-" + digest.upper()
    if candidate_id in (reserved_ids or set()):
        fallback = hashlib.sha256(
            ("resource-candidate-id\0" + identity).encode("utf-8")
        ).hexdigest()
        candidate_id = "CAND-" + fallback.upper()
        if candidate_id in reserved_ids:
            raise RuntimeError("Unable to generate a candidate ID outside the catalog IDs.")
    return candidate_id


def _stable_rank(seed, *parts):
    value = "\0".join([str(seed)] + [str(part) for part in parts])
    return hashlib.sha256(value.encode("utf-8")).digest()


def _allocate_proportionally(capacities, slots, seed, label, ensure_coverage):
    eligible = [key for key, capacity in capacities.items() if capacity > 0]
    allocation = {key: 0 for key in capacities}
    if not eligible or slots <= 0:
        return allocation

    priority = sorted(
        eligible,
        key=lambda key: _stable_rank(seed, label, key),
    )
    if ensure_coverage:
        covered = priority[: min(slots, len(priority))]
        for key in covered:
            allocation[key] = 1

    remaining_slots = slots - sum(allocation.values())
    remaining_capacity = {
        key: capacities[key] - allocation[key]
        for key in eligible
    }
    capacity_total = sum(remaining_capacity.values())
    if remaining_slots <= 0 or capacity_total <= 0:
        return allocation

    fractional_parts = {}
    for key, capacity in remaining_capacity.items():
        quota = remaining_slots * capacity / capacity_total
        allocation[key] += min(capacity, int(quota))
        fractional_parts[key] = quota - int(quota)

    allocated = sum(allocation.values())
    fractional_order = sorted(
        eligible,
        key=lambda key: (
            -fractional_parts[key],
            _stable_rank(seed, label, "remainder", key),
        ),
    )
    for key in fractional_order:
        if allocated >= slots:
            break
        if allocation[key] < capacities[key]:
            allocation[key] += 1
            allocated += 1
    if allocated != min(slots, sum(capacities.values())):
        raise RuntimeError("Stratified sampler could not allocate the requested sample size.")
    return allocation


def select_batch(rows, partition_column, type_column, strategy, batch_size, offset, seed):
    if strategy == "sequential":
        return rows[offset : offset + batch_size]

    type_groups = defaultdict(list)
    for manifest_index, row in rows:
        document_type = (row.get(type_column) or "").strip() if type_column else ""
        type_groups[document_type].append((manifest_index, row))

    target_size = min(len(rows), offset + batch_size)
    type_allocations = _allocate_proportionally(
        {document_type: len(items) for document_type, items in type_groups.items()},
        target_size,
        seed,
        "document-type",
        ensure_coverage=True,
    )
    selected = []
    for document_type, type_quota in type_allocations.items():
        partition_groups = defaultdict(list)
        for item in type_groups[document_type]:
            row = item[1]
            partition = (row.get(partition_column) or "").strip() if partition_column else ""
            partition_groups[partition].append(item)
        partition_allocations = _allocate_proportionally(
            {partition: len(items) for partition, items in partition_groups.items()},
            type_quota,
            seed,
            "partition:{}".format(document_type),
            ensure_coverage=True,
        )
        for partition, count in partition_allocations.items():
            ranked_rows = sorted(
                partition_groups[partition],
                key=lambda item: _stable_rank(
                    seed,
                    "document",
                    partition,
                    document_type,
                    item[1].get("path", ""),
                    item[1].get("title", ""),
                    item[1].get("source_url", ""),
                ),
            )
            selected.extend(ranked_rows[:count])
    ordered_batch = sorted(
        selected,
        key=lambda item: _stable_rank(
            seed,
            "sample-order",
            item[1].get("path", ""),
            item[1].get("source_url", ""),
        ),
    )
    if len(ordered_batch) != target_size:
        raise RuntimeError("Stratified sampler did not allocate the requested sample size.")
    return ordered_batch[offset : offset + batch_size]


def duplicate_pair(url, title):
    return normalize_url(url), normalize_title(title)


def is_catalog_duplicate(url, title, existing_pairs):
    return duplicate_pair(url, title) in existing_pairs


def is_batch_duplicate(url, title, content_hash, seen_keys):
    pair = duplicate_pair(url, title)
    key = (pair[0], pair[1], content_hash)
    if key in seen_keys:
        return True
    seen_keys.add(key)
    return False


def counts_by_field(rows, field):
    return dict(sorted(Counter(row.get(field, "") for row in rows).items()))


def grouped_exclusion_counts(counts):
    return [
        {
            "source_partition": partition,
            "document_type": document_type,
            "reason": reason,
            "count": count,
        }
        for (partition, document_type, reason), count in sorted(counts.items())
    ]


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
    if args.sampling_strategy == "stratified" and args.offset:
        raise ValueError("--offset is supported only with --sampling-strategy sequential")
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
        if not columns["partition"]:
            raise ValueError("The manifest has no source_partition column to filter.")
        selected_source = [
            (index, row)
            for index, row in enumerate(all_rows)
            if (row.get(columns["partition"]) or "").strip().casefold()
            == args.partition.casefold()
        ]
    else:
        selected_source = list(enumerate(all_rows))
    batch = select_batch(
        selected_source,
        columns["partition"],
        columns["type"],
        args.sampling_strategy,
        args.batch_size,
        args.offset,
        args.seed,
    )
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
    exclusion_counts = Counter()
    exclusion_strata = Counter()
    duplicate_catalog = 0
    duplicate_batch = 0
    shared_url_review = 0
    seen_candidate_keys = set()
    seen_content_titles = {}
    uncertain = 0
    candidates_without_topics = 0
    candidates_without_tree_paths = 0
    candidates_unclassified = 0
    category_counts = Counter()
    privacy_flag_counts = Counter()
    privacy_flag_strata = Counter()
    candidate_classification_gaps = Counter()

    def exclude(reason, partition, document_type):
        exclusion_counts[reason] += 1
        exclusion_strata[(partition, document_type, reason)] += 1

    for manifest_index, row in batch:
        title = (row.get(columns["title"]) or "").strip()
        url = (row.get(columns["url"]) or "").strip()
        partition = (row.get(columns["partition"]) or "").strip() if columns["partition"] else ""
        document_type = (row.get(columns["type"]) or "").strip() if columns["type"] else ""
        relative_path = (row.get(columns["path"]) or "").strip()
        document_path = snapshot_root / relative_path
        if not document_path.is_file():
            exclude("missing_file", partition, document_type)
            continue
        if not url:
            exclude("missing_url", partition, document_type)
            continue

        content = read_markdown(document_path, title)
        flags = privacy_flags(title, url, document_type, content)
        if flags:
            privacy_rows.append(
                {
                    "manifest_row": manifest_index + 2,
                    "source_partition": partition,
                    "document_type": document_type,
                    "reason_codes": ";".join(flags),
                    "action": "excluded; manual privacy review required",
                }
            )
            privacy_flag_counts.update(flags)
            for flag in flags:
                privacy_flag_strata[(partition, document_type, flag)] += 1
            exclude("privacy_review", partition, document_type)
            continue

        low_value_reason = is_low_value(title, url)
        if low_value_reason:
            exclude(low_value_reason, partition, document_type)
            continue
        if outdated_announcement(title, reference_date):
            exclude("outdated_announcement", partition, document_type)
            continue

        categories, category_evidence = candidate_categories(
            title, url, document_type, content
        )
        if not categories:
            if len(re.sub(r"\s+", "", content)) < 180:
                exclude("insufficient_content", partition, document_type)
            else:
                exclude("unclassified_document", partition, document_type)
            continue

        url_key = normalize_url(url)
        pair = duplicate_pair(url, title)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if is_catalog_duplicate(url, title, existing_pairs):
            duplicate_catalog += 1
            exclude("duplicate_catalog_url_and_title", partition, document_type)
            continue
        if is_batch_duplicate(url, title, digest, seen_candidate_keys):
            duplicate_batch += 1
            exclude("duplicate_within_sample", partition, document_type)
            continue
        content_title = (digest, pair[1])
        previous_url = seen_content_titles.get(content_title)

        review_flags = []
        if potentially_outdated_resource(title, reference_date):
            review_flags.append(
                "dated_resource_may_be_outdated; verify_current_status"
            )
        if url_key in existing_urls:
            shared_url_review += 1
            review_flags.append(
                "shares_catalog_url_but_title_differs; verify this is not a hub-page duplicate"
            )
        if previous_url and previous_url != url_key:
            review_flags.append(
                "identical_content_at_different_url; retain separately pending review"
            )

        evidence_patterns = [
            rule[1] for category, rule in CATEGORY_RULES.items() if category in categories
        ]
        excerpt = evidence_excerpt(content, evidence_patterns, title)
        if not excerpt:
            excerpt = evidence_excerpt(content, [], title)
        if not excerpt:
            exclude("insufficient_content_no_excerpt", partition, document_type)
            continue
        seen_content_titles[content_title] = url_key

        signal_text = "{} {}".format(title, url)
        topics = topic_suggestions(signal_text)
        tree_paths = tree_suggestions(signal_text, available_tree_paths)
        if not topics:
            review_flags.append("broad_topic_uncertain")
            candidates_without_topics += 1
            candidate_classification_gaps["broad_topic"] += 1
        if not tree_paths:
            review_flags.append("tree_placement_uncertain")
            candidates_without_tree_paths += 1
            candidate_classification_gaps["tree_placement"] += 1
        if not topics and not tree_paths:
            candidates_unclassified += 1
        if review_flags:
            uncertain += 1
        for category in categories:
            category_counts[category] += 1

        reason = "Title/URL and document content support: {}. {}".format(
            ", ".join(categories), "; ".join(category_evidence)
        )
        candidate_id = stable_candidate_id(url, title, digest, existing_ids)
        candidates.append(
            {
                "candidate_id": candidate_id,
                "candidate_types": categories,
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

    sample_metadata = [
        {
            "source_partition": (row.get(columns["partition"]) or "").strip()
            if columns["partition"]
            else "",
            "document_type": (row.get(columns["type"]) or "").strip()
            if columns["type"]
            else "",
        }
        for _, row in batch
    ]
    duplicate_strata = Counter(
        {
            key: count
            for key, count in exclusion_strata.items()
            if key[2].startswith("duplicate_")
        }
    )
    summary = {
        "manifest": str(args.manifest.resolve()),
        "catalog": str(args.catalog.resolve()),
        "information_tree": str(args.tree.resolve()),
        "source_partition_filter": args.partition,
        "sampling_strategy": args.sampling_strategy,
        "sampling_seed": args.seed if args.sampling_strategy == "stratified" else None,
        "sampling_design": (
            "Allocate by document type proportionally to source volume, then by "
            "source partition; ensure coverage when a stratum's quota permits."
            if args.sampling_strategy == "stratified"
            else "Manifest order within the selected source-partition scope."
        ),
        "batch_size_requested": args.batch_size,
        "batch_offset": args.offset,
        "manifest_rows_in_scope": len(selected_source),
        "documents_in_batch": len(batch),
        "sample_manifest_rows": [index + 2 for index, _ in batch],
        "documents_by_source_partition": counts_by_field(sample_metadata, "source_partition"),
        "documents_by_document_type": counts_by_field(sample_metadata, "document_type"),
        "candidate_count": len(candidates),
        "candidates_by_source_partition": counts_by_field(candidates, "source_partition"),
        "candidates_by_document_type": counts_by_field(candidates, "document_type"),
        "candidate_types": dict(sorted(category_counts.items())),
        "duplicate_exclusions": {
            "against_catalog_exact_normalized_url_and_title": duplicate_catalog,
            "within_sample_exact_normalized_url_title_and_content": duplicate_batch,
            "by_partition_document_type_and_reason": grouped_exclusion_counts(duplicate_strata),
        },
        "possible_catalog_url_collisions_flagged": shared_url_review,
        "dated_resources_flagged_for_review": sum(
            "dated_resource_may_be_outdated; verify_current_status"
            in candidate["review_flags"]
            for candidate in candidates
        ),
        "identical_content_different_url_candidates_flagged": sum(
            "identical_content_at_different_url; retain separately pending review"
            in candidate["review_flags"]
            for candidate in candidates
        ),
        "exclusions_by_reason": dict(sorted(exclusion_counts.items())),
        "exclusions_by_partition_document_type_and_reason": grouped_exclusion_counts(
            exclusion_strata
        ),
        "possible_privacy_concerns_excluded": len(privacy_rows),
        "privacy_flags_by_reason": dict(sorted(privacy_flag_counts.items())),
        "privacy_flags_by_partition_document_type": grouped_exclusion_counts(
            privacy_flag_strata
        ),
        "unclassified_documents_not_selected": exclusion_counts["unclassified_document"],
        "unclassified_candidates": {
            "without_topics": candidates_without_topics,
            "without_tree_paths": candidates_without_tree_paths,
            "without_topics_or_tree_paths": candidates_unclassified,
            "gaps_by_type": dict(sorted(candidate_classification_gaps.items())),
        },
        "candidates_flagged_for_review": uncertain,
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
            stream,
            fieldnames=[
                "manifest_row",
                "source_partition",
                "document_type",
                "reason_codes",
                "action",
            ],
        )
        writer.writeheader()
        writer.writerows(privacy_rows)

    print("Resource candidate batch complete.")
    print("Partition filter: {}".format(args.partition or "(all partitions)"))
    print("Sampling strategy: {}".format(args.sampling_strategy))
    if args.sampling_strategy == "stratified":
        print("Random seed: {}".format(args.seed))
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
