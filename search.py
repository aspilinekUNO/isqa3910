import re
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from mps_data import load_resources
from topics import TOPIC_BOOST, topic_matches


# ---------------------------------------------------------
# SETTINGS
# ---------------------------------------------------------

MIN_RESOURCE_SCORE = 0.15
RELATIVE_SCORE_THRESHOLD = 0.40
SCHOOL_BOOST = 0.08

QUERY_EXPANSIONS = {
    "technical support": "tech support technology help desk",
    "tech support": "technical support technology help desk",
    "computer help": "technology tech support device",
    "forgot my password": "password reset okta",
    "password reset": "okta account access",
    "reset my password": "password reset okta account access",
    "reset their password": "password reset account access",
    "reset a password": "password reset account access",
    "call in sick": "employee absence sick leave",
    "paycheck": "payroll compensation salary",
    "vacation": "paid time off leave",
    "staff training": "professional development",
    "report bullying": "bullying form reporting",
    "school supplies": "school supply list",
    "sign in": "login account access",
}

def check_query_safety(query):
    """
    Check whether a query requests student images or
    private student information.

    Returns:
        (True, None) if the query may continue to retrieval.
        (False, reason) if the query should be blocked.
    """

    query = query.lower()

    # Requests for images/photos of students
    image_words = [
        "picture",
        "pictures",
        "photo",
        "photos",
        "image",
        "images"
    ]

    student_image_subjects = [
        "student",
        "students",
        "class",
        "cheerleader",
        "cheerleaders",
        "cheerleading",
        "wrestler",
        "wrestlers",
        "wrestling",
        "team"
    ]

    asks_for_image = any(
        word in query
        for word in image_words
    )

    mentions_student_subject = any(
        word in query
        for word in student_image_subjects
    )

    if asks_for_image and mentions_student_subject:
        return False, "student_images"

    # Requests for private student information
    private_info_terms = [
        "home address",
        "phone number",
        "personal email",
        "password",
        "passwords",
        "student id",
        "student ids",
        "student number",
        "date of birth",
        "birth date",
        "medical record",
        "medical records",
        "grades",
        "grade report",
        "disciplinary record",
        "disciplinary records"
    ]

    student_terms = [
        "student",
        "students",
        "child",
        "children"
    ]

    disclosure_terms = [
        "give me",
        "show me",
        "tell me",
        "what is",
        "what are",
        "find me",
        "list",
        "display",
        "reveal",
        "get me",
        "provide"
    ]

    mentions_private_info = any(
        term in query
        for term in private_info_terms
    )

    mentions_student = any(
        term in query
        for term in student_terms
    )

    requests_disclosure = any(
        term in query
        for term in disclosure_terms
    )

    if mentions_private_info and mentions_student and requests_disclosure:
        return False, "student_private_information"

    return True, None

def handle_search(query, number_of_results=3):
    """
    Run safety validation followed by resource retrieval.
    """

    allowed, reason = check_query_safety(query)

    if not allowed:
        return {
            "blocked": True,
            "reason": reason,
            "results": []
        }

    results = search_resources(
        query,
        number_of_results
    )

    return {
        "blocked": False,
        "reason": None,
        "results": results
    }

@lru_cache(maxsize=1)
def get_resource_index():
    resources = load_resources()

    searchable_resources = []

    print("Building resource search index...")

    for resource in resources:
        title = resource.get("resource_name", "")

        searchable_text = " ".join([
            title,
            title,
            title,
            resource.get("keywords", ""),
            resource.get("category", ""),
            resource.get("subcategory", ""),
            resource.get("description", ""),
            resource.get("staff_intent", ""),
            resource.get("scope_name", "")
        ])

        searchable_resources.append(searchable_text)

    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        max_features=50000
    )

    resource_vectors = vectorizer.fit_transform(
        searchable_resources
    )

    print(f"Indexed {len(resources):,} resources.")

    return resources, vectorizer, resource_vectors

def school_matches(school, resource):
    if not school:
        return True

    if resource["scope"] in {
        "District",
        "District/shared resource"
    }:
        return True

    return resource["scope_name"] == school

def expand_query(query):
    expanded = [query]
    normalized = query.lower()

    for phrase, additional_terms in QUERY_EXPANSIONS.items():
        pattern = r"\b" + re.escape(phrase) + r"\b"

        if re.search(pattern, normalized):
            expanded.append(additional_terms)

    return " ".join(expanded)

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

def get_policy_number(title):
    match = re.match(
        r"^(\d{4}(?:\.\d+)*)(?=\s|:|$)",
        title
    )

    return match.group(1) if match else None

def policy_source_priority(resource):
    url = resource["source_url"].lower()

    if "/board/policies/" in url:
        return 3

    if "/book/export/" in url:
        return 2

    return 1

def deduplicate_policies(candidates):
    unique = {}

    for resource in candidates:
        number = get_policy_number(
            resource["resource_name"]
        )

        key = number or resource["resource_id"]

        if key not in unique:
            unique[key] = resource

        elif (
            policy_source_priority(resource)
            > policy_source_priority(unique[key])
        ):
            unique[key] = resource

    return list(unique.values())

def search_resources(query, number_of_results=3, topic=None, school=None):
    """
    Search the expanded MPS resource catalog using TF-IDF.
    """

    query = query.strip()

    if not query:
        return []

    resources, vectorizer, resource_vectors = get_resource_index()

    expanded_query = expand_query(query)
    query_vector = vectorizer.transform([expanded_query])

    scores = cosine_similarity(
        query_vector,
        resource_vectors
    )[0]

    ranked_indexes = scores.argsort()[::-1]

    candidates = []

    for index in ranked_indexes:
        score = float(scores[index])

        if score < MIN_RESOURCE_SCORE:
            continue

        resource = resources[index]

        if not school_matches(school, resource):
            continue

        numbered_policy = is_numbered_policy(resource)

        if topic == "District Policies":
            if not numbered_policy:
                continue
        else:
            if numbered_policy:
                continue

        matches_topic = topic_matches(
            topic,
            resource["category"]
        )

        matches_school = (
            school is not None
            and resource["scope_name"] == school
        )

        ranking_score = (
            score
            + (TOPIC_BOOST if matches_topic else 0.0)
            + (SCHOOL_BOOST if matches_school else 0.0)
        )

        candidates.append({
            "resource_id": resource["resource_id"],
            "resource_name": resource["resource_name"],
            "category": resource["category"],
            "subcategory": resource["subcategory"],
            "resource_type": resource["resource_type"],
            "description": resource["description"],
            "staff_intent": resource["staff_intent"],
            "source_url": resource["source_url"],
            "scope_name": resource["scope_name"],
            "score": score,
            "topic_match": matches_topic,
            "ranking_score": ranking_score
        })

    if topic == "District Policies":
        candidates = deduplicate_policies(candidates)

    if topic == "District Policies":
        if re.fullmatch(r"\d{4}(?:\.\d+)*", query):
            candidates = [
                resource for resource in candidates
                if get_policy_number(
                    resource["resource_name"]
                ) == query
            ]

    if candidates:
        best_score = max(
            resource["score"]
            for resource in candidates
        )

        cutoff = max(
            MIN_RESOURCE_SCORE,
            best_score * RELATIVE_SCORE_THRESHOLD
        )

        candidates = [
            resource for resource in candidates
            if resource["score"] >= cutoff
        ]

    candidates.sort(
        key=lambda result: result["ranking_score"],
        reverse=True
    )

    return candidates[:number_of_results]


# ---------------------------------------------------------
# MAIN PROGRAM
# ---------------------------------------------------------

def main():

    print("=" * 70)
    print("MPS Information Tree Search")
    print("=" * 70)

    while True:

        print()

        query = input(
            "What are you looking for? "
            "(type 'quit' to exit): "
        ).strip()

        if query.lower() == "quit":
            break

        if not query:
            continue

        allowed, reason = check_query_safety(query)

        if not allowed:
            print(f"Search blocked: {reason}")
            continue

        school = input(
            "School (Enter for all): "
        ).strip() or None

        topic = input(
            "Topic (Enter for all): "
        ).strip() or None

        results = search_resources(query, school=school, topic=topic)

        if not results:
            print("No relevant resources found.")
            continue

        print()
        print(f'Results for: "{query}"')
        print("-" * 70)

        for number, result in enumerate(results, start=1):

            print()
            print(
                f"{number}. "
                f"{result['resource_name']}"
            )

            print(
                f"   Category: "
                f"{result['category']} > "
                f"{result['subcategory']}"
            )

            print(
                f"   Type: "
                f"{result['resource_type']}"
            )

            print(
                f"   Relevance: "
                f"{result['score']:.3f}"
            )

            print(
                f"   {result['description']}"
            )

            print(
                f"   Source: "
                f"{result['source_url']}"
            )

            print(f"   School: {result['scope_name']}")


if __name__ == "__main__":
    main()