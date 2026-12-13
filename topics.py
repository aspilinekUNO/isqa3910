"""Topic selector settings shared by search and feedback.

Each selectable topic in the staff page's Topic dropdown maps to the resource
categories (from tree/information_catalog.jsonl) that should be ranked higher when that
topic is selected. General is the no-preference mode and has no resource
category mapping. Topics only *boost* matching results; they never hide a
result, so choosing the wrong topic cannot block the right answer.

To change the mapping, edit TOPIC_CATEGORIES. Topic names must match the
data-topic values in frontend/index.html exactly.
"""

TOPIC_CATEGORIES = {
    "General": [],
    "Students": [
        "Students & Families",
        "Programs & Support",
        "Activities & Athletics"
    ],
    "Academics": [
        "Academics & Curriculum"
    ],
    "Activities & Athletics": [
        "Activities & Athletics"
    ],
    "Attendance": [
        "Students & Families",
        "Policies & Governance"
    ],
    "Enrollment": [
        "Students & Families"
    ],
    "Health & Wellness": [
        "Programs & Support"
    ],
    "Families": [
        "Students & Families",
        "Programs & Support"
    ],
    "Staff": [
        "Staff & Directory",
        "Operations & Services"
    ],
    "Departments": [
        "Operations & Services",
        "Programs & Support",
        "Staff & Directory"
    ],
    "Policies & Forms": [
        "Policies & Governance",
        "Forms & Documents"
    ],
    "District Information": [
        "About & Leadership",
        "Policies & Governance",
        "News & Communications",
        "Operations & Services"
    ],
    "District Policies": ["Policies & Governance"],
}

TOPICS = list(TOPIC_CATEGORIES)

# Added to a result's keyword score when its category belongs to the selected topic.
TOPIC_BOOST = 0.05


def topic_matches(topic, category):
    if not topic or topic == "General":
        return False
    return category in TOPIC_CATEGORIES.get(topic or "", [])
