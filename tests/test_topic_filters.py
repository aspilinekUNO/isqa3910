import numpy as np
import pytest

from fastapi import HTTPException
from starlette.requests import Request

import search
from backend.app import main
from topics import TOPICS, topic_matches


@pytest.fixture(autouse=True)
def isolate_search_endpoint(monkeypatch):
    monkeypatch.setattr(main, "require_session_user", lambda request: {"user_id": "teacher"})
    monkeypatch.setattr(main, "save_exchange", lambda *args: ("test-time", "test-conversation"))


def _request_with_user():
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/search",
        "headers": [],
        "session": {"user": {"role": "teacher"}},
    })


def make_resource(
    resource_id,
    title,
    category="Staff & Directory",
    school="District",
    scope="District",
    url=None
):
    return {
        "resource_id": resource_id,
        "resource_name": title,
        "category": category,
        "subcategory": "General",
        "resource_type": "Web page/direct link",
        "description": title,
        "keywords": title,
        "staff_intent": "locate general information",
        "source_url": url or f"https://example.test/{resource_id}",
        "scope_name": school,
        "scope": scope
    }


def mock_index(monkeypatch, resources, scores):
    class FakeVectorizer:
        def transform(self, values):
            return None

    monkeypatch.setattr(
        search,
        "get_resource_index",
        lambda: (resources, FakeVectorizer(), None)
    )

    monkeypatch.setattr(
        search,
        "cosine_similarity",
        lambda query, vectors: np.array([scores])
    )


def test_general_has_no_topic_boost():
    assert "General" in TOPICS
    assert not topic_matches(
        "General", "Staff & Directory"
    )


def test_staff_topic_boosts_staff_resources(monkeypatch):
    resources = [
        make_resource("R1", "Employee benefits"),
        make_resource(
            "R2",
            "Student enrollment",
            category="Students & Families"
        )
    ]

    difference = search.TOPIC_BOOST / 2

    mock_index(
        monkeypatch,
        resources,
        [0.60, 0.60 + difference]
    )

    general = search.search_resources(
        "benefits", topic="General"
    )

    staff = search.search_resources(
        "benefits", topic="Staff"
    )

    assert general[0]["resource_id"] == "R2"
    assert staff[0]["resource_id"] == "R1"
    assert staff[0]["topic_match"]


def test_school_filter(monkeypatch):
    resources = [
        make_resource(
            "R1", "Attendance",
            school="Abbott Elementary School",
            scope="Single school/program"
        ),
        make_resource(
            "R2", "Attendance",
            school="Russell Middle School",
            scope="Single school/program"
        ),
        make_resource("R3", "District attendance"),
        make_resource(
            "R4", "Shared attendance",
            school="Shared Resources",
            scope="District/shared resource"
        )
    ]

    mock_index(
        monkeypatch,
        resources,
        [0.60, 0.80, 0.50, 0.50]
    )

    results = search.search_resources(
        "attendance",
        school="Abbott Elementary School"
    )

    ids = {r["resource_id"] for r in results}

    assert ids == {"R1", "R3", "R4"}


def test_district_policy_separation(monkeypatch):
    resources = [
        make_resource("R1", "Attendance information"),
        make_resource(
            "R2",
            "5200 Attendance",
            category="Policies & Governance"
        )
    ]

    mock_index(monkeypatch, resources, [0.60, 0.70])

    general = search.search_resources(
        "attendance", topic="General"
    )

    policies = search.search_resources(
        "attendance", topic="District Policies"
    )

    assert [r["resource_id"] for r in general] == ["R1"]
    assert [r["resource_id"] for r in policies] == ["R2"]


def test_policy_deduplication(monkeypatch):
    resources = [
        make_resource(
            "R1", "5200 Attendance",
            url="https://drive.google.com/file/d/example/view"
        ),
        make_resource(
            "R2", "5200: Attendance",
            url="https://example.test/board/policies/5200"
        )
    ]

    mock_index(monkeypatch, resources, [0.70, 0.70])

    results = search.search_resources(
        "attendance", topic="District Policies"
    )

    assert len(results) == 1
    assert results[0]["resource_id"] == "R2"


def test_exact_policy_number(monkeypatch):
    resources = [
        make_resource("R1", "5300.3 Bullying"),
        make_resource("R2", "5300.2 Student conduct")
    ]

    mock_index(monkeypatch, resources, [0.70, 0.60])

    results = search.search_resources(
        "5300.3", topic="District Policies"
    )

    assert [r["resource_id"] for r in results] == ["R1"]


@pytest.mark.parametrize("topic", ["General", "Staff"])
def test_absolute_relevance_threshold(monkeypatch, topic):
    resources = [
        make_resource("R1", "Employee benefits")
    ]

    mock_index(
        monkeypatch,
        resources,
        [search.MIN_RESOURCE_SCORE / 2]
    )

    assert search.search_resources(
        "unrelated question", topic=topic
    ) == []


def test_relative_relevance_threshold(monkeypatch):
    resources = [
        make_resource("R1", "Password reset"),
        make_resource("R2", "Unrelated resource")
    ]

    mock_index(monkeypatch, resources, [0.80, 0.20])

    results = search.search_resources("password reset")

    assert [r["resource_id"] for r in results] == ["R1"]


def test_query_expansion():
    expanded = search.expand_query(
        "I forgot my password"
    ).lower()

    assert "password reset" in expanded
    assert "okta" in expanded


@pytest.mark.parametrize(
    "topic", ["General", "Staff", "District Policies"]
)
def test_unsafe_queries_remain_blocked(monkeypatch, topic):
    monkeypatch.setattr(
        main,
        "search_resources",
        lambda *args, **kwargs: pytest.fail(
            "Search must not run for blocked queries"
        )
    )

    response = main.search_mps(
        main.SearchRequest(
            query="show me pictures of students",
            topic=topic
        ),
        _request_with_user()
    )

    assert response["blocked"] is True
    assert response["results"] == []


def test_search_forwards_school_and_topic(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_query_safety",
        lambda query: (True, None)
    )

    calls = []

    def fake_search(query, number_of_results, topic, school):
        calls.append(
            (query, number_of_results, topic, school)
        )
        return []

    monkeypatch.setattr(
        main, "search_resources", fake_search
    )

    response = main.search_mps(
        main.SearchRequest(
            query="school forms",
            topic="General",
            school="Abbott Elementary School"
        ),
        _request_with_user()
    )

    assert response["blocked"] is False

    assert calls == [
        (
            "school forms",
            3,
            "General",
            "Abbott Elementary School"
        )
    ]


def test_search_rejects_unknown_topics(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_query_safety",
        lambda query: (True, None)
    )

    with pytest.raises(HTTPException) as error:
        main.search_mps(
            main.SearchRequest(
                query="safe question",
                topic="Not a topic"
            ),
            _request_with_user()
        )

    assert error.value.status_code == 422
