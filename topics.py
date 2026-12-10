"""Topic selector settings shared by search and feedback.

Each selectable topic in the staff page's Topic dropdown maps to the resource
categories (from mps_resources.json) that should be ranked higher when that
topic is selected. General is the no-preference mode and has no resource
category mapping. Topics only *boost* matching results; they never hide a
result, so choosing the wrong topic cannot block the right answer.

To change the mapping, edit TOPIC_CATEGORIES. Topic names must match the
data-topic values in frontend/index.html exactly.
"""

TOPIC_CATEGORIES = {
    "Students": ["Student Services", "Activities & Athletics", "Calendars & Scheduling"],
    "Academics": ["Teaching & Curriculum", "Calendars & Scheduling"],
    "Activities & Athletics": ["Activities & Athletics"],
    "Attendance": ["Student Services", "Calendars & Scheduling"],
    "Enrollment": ["Student Services"],
    "Health & Wellness": ["Student Services"],
    "Families": ["Student Services", "Calendars & Scheduling"],
    "Staff": ["Human Resources", "Staff Tools", "Technology", "Finance"],
    "Departments": ["Technology", "Human Resources", "Finance", "Student Services", "General Resources"],
    "Policies & Forms": ["Policies & Procedures", "Activities & Athletics"],
    "District Information": ["General Resources", "Calendars & Scheduling", "Policies & Procedures"],
}

TOPICS = ["General", *TOPIC_CATEGORIES]

# Added to a result's keyword score when its category belongs to the selected topic.
TOPIC_BOOST = 0.10


def topic_matches(topic, category):
    if not topic or topic == "General":
        return False
    return category in TOPIC_CATEGORIES.get(topic or "", [])
