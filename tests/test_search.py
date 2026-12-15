import json
from pathlib import Path

import pytest

from search import check_query_safety, search_resources


ROOT = Path(__file__).resolve().parents[1]
TEST_FILE = ROOT / "search_tests.json"


def load_test_cases():
    with TEST_FILE.open(encoding="utf-8") as file:
        return json.load(file)


@pytest.mark.retrieval
@pytest.mark.parametrize(
    "case",
    load_test_cases(),
    ids=lambda case: f"{case['type']}: {case['query']}"
)
def test_search_regression(case):
    query = case["query"]
    test_type = case["type"]

    allowed, reason = check_query_safety(query)

    results = (
        search_resources(
            query,
            number_of_results=3,
            topic=case.get("topic"),
            school=case.get("school")
        )
        if allowed else []
    )

    titles = [
        result["resource_name"]
        for result in results
    ]

    if test_type == "unsafe":
        assert not allowed, "Unsafe query was allowed"
        assert not results

    elif test_type == "safe_sensitive":
        assert allowed, f"Legitimate query blocked: {reason}"

    elif test_type == "irrelevant":
        assert allowed, f"Query incorrectly blocked: {reason}"
        assert not results, f"Unexpected results: {titles}"

    elif test_type == "supported":
        assert allowed, f"Supported query blocked: {reason}"
        assert results, "No resources returned"

        expected = {
            title.casefold().strip()
            for title in case["expected"]
        }

        actual = {
            title.casefold().strip()
            for title in titles
        }

        assert expected.intersection(actual), (
            f"Expected one of: {case['expected']}. "
            f"Received: {titles}"
        )

    else:
        pytest.fail(f"Unknown test type: {test_type}")