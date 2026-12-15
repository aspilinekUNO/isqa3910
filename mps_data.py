"""Read-only MPS resource data adapter."""

import json
import re
from pathlib import Path
from functools import lru_cache

DATA_PATH = (
    Path(__file__).resolve().parent
    / "tree"
    / "information_catalog.jsonl"
)

def requires_privacy_review(record):
    title = record.get("title", "").lower()

    patterns = [
        r"\bresponses\b",
        r"\bsign[\s-]*in sheet\b",
        r"\bcheck[\s-]*in sheet\b",
        r"\bstudent rosters?\b",
        r"\bstudent records?\b",
        r"\bgradebook\b",
        r"\battendance records?\b",
        r"\bmedical records?\b",
        r"\bdisciplinary records?\b",
    ]

    return any(
        re.search(pattern, title)
        for pattern in patterns
    )

def is_numbered_policy(resource):
    title = resource["resource_name"]
    url = resource["source_url"]

    if "/board/policies/" in url.lower():
        return True

    if resource["scope"] != "District":
        return False

    if re.match(r"^(?:19|20)\d{2}\s", title):
        return False

    return bool(re.match(
        r"^[1-9]\d{3}(?:\.\d+)*\s*:?\s+",
        title
    ))

@lru_cache(maxsize=1)
def load_resources():
    """Load and cache the expanded resource catalog."""

    resources = []

    with DATA_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue

            record = json.loads(line)

            if requires_privacy_review(record):
                continue

            resource = {
                **record,
                "resource_id": record["id"],
                "resource_name": record["title"],
                "staff_intent": record["search_intent"],
                "keywords": " ".join(record["keywords"])
            }

            resources.append(resource)

    return resources


def get_resource(resource_id):
    """Return a resource by its stable ID, or None."""

    return next(
        (
            r for r in load_resources()
            if r["resource_id"] == resource_id
        ),
        None
    )


def get_categories():
    """Return sorted resource categories."""

    return sorted({
        r["category"] for r in load_resources()
    })