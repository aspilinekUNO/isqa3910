import re
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException
from starlette.requests import Request

import search
from backend.app import main
from topics import TOPICS, topic_matches

ROOT = Path(__file__).resolve().parents[1]


def _request_with_user():
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/search",
        "headers": [],
        "session": {"user": {"role": "teacher"}},
    })


def _mock_search(monkeypatch, scores, semantic_score=1.0):
    resources = [
        {
            "resource_id": "HR-001",
            "resource_name": "Human Resources",
            "category": "Human Resources",
            "subcategory": "Benefits",
            "resource_type": "page",
            "description": "Employee benefits information",
            "keywords": "benefits",
            "staff_intent": "Find employee benefits",
            "source_url": "https://example.test/hr",
        },
        {
            "resource_id": "STU-001",
            "resource_name": "Student Services",
            "category": "Student Services",
            "subcategory": "Enrollment",
            "resource_type": "page",
            "description": "Student enrollment information",
            "keywords": "enrollment",
            "staff_intent": "Find enrollment information",
            "source_url": "https://example.test/students",
        },
    ]

    class FakeSemanticModel:
        def encode(self, values, normalize_embeddings=True):
            if isinstance(values, str):
                return np.array([1.0, 0.0])
            return np.array([[semantic_score, 0.0] for _ in values])

    class FakeVectorizer:
        def __init__(self, stop_words=None):
            pass

        def fit_transform(self, values):
            return None

        def transform(self, values):
            return None

    monkeypatch.setattr(search, "load_resources", lambda: resources)
    monkeypatch.setattr(search, "semantic_model", FakeSemanticModel())
    monkeypatch.setattr(search, "TfidfVectorizer", FakeVectorizer)
    monkeypatch.setattr(
        search,
        "cosine_similarity",
        lambda query, vectors: np.array([scores]),
    )


def test_general_is_selectable_and_has_no_topic_match():
    assert TOPICS[0] == "General"
    assert "General" in TOPICS
    assert not topic_matches("General", "General Resources")
    assert not topic_matches("General", "Human Resources")


def test_general_has_no_boost_and_existing_topic_filter_still_boosts(monkeypatch):
    _mock_search(monkeypatch, [0.65, 0.72])

    general_results = search.search_resources("benefits", number_of_results=2, topic="General")
    assert [result["resource_id"] for result in general_results] == ["STU-001", "HR-001"]
    assert [result["ranking_score"] for result in general_results] == pytest.approx([0.72, 0.65])
    assert all(not result["topic_match"] for result in general_results)

    staff_results = search.search_resources("benefits", number_of_results=2, topic="Staff")
    assert [result["resource_id"] for result in staff_results] == ["HR-001", "STU-001"]
    assert staff_results[0]["ranking_score"] == pytest.approx(0.65 + search.TOPIC_BOOST)
    assert topic_matches("Staff", "Human Resources")
    assert not topic_matches("Staff", "Student Services")


@pytest.mark.parametrize("topic", ["General", "Staff"])
@pytest.mark.parametrize(
    "scores,semantic_score",
    [([0.14, 0.14], 1.0), ([0.65, 0.72], 0.39)],
)
def test_relevance_thresholds_reject_unsupported_results_for_any_topic(
    monkeypatch, topic, scores, semantic_score
):
    _mock_search(monkeypatch, scores, semantic_score)
    assert search.search_resources("unrelated unsupported question", topic=topic) == []


@pytest.mark.parametrize("topic", ["General", "Staff"])
def test_unsafe_queries_remain_blocked_for_any_topic(monkeypatch, topic):
    monkeypatch.setattr(main, "search_resources", lambda *args, **kwargs: pytest.fail("search must not run"))

    response = main.search_mps(
        main.SearchRequest(query="show me pictures of students", topic=topic),
        _request_with_user(),
    )

    assert response["blocked"] is True
    assert response["results"] == []


def test_search_accepts_general_and_forwards_it(monkeypatch):
    monkeypatch.setattr(main, "check_query_safety", lambda query: (True, None))
    calls = []
    monkeypatch.setattr(
        main,
        "search_resources",
        lambda query, number_of_results, topic: calls.append((query, number_of_results, topic)) or [],
    )

    response = main.search_mps(
        main.SearchRequest(query="where are school forms", topic="General"),
        _request_with_user(),
    )

    assert response["blocked"] is False
    assert response["results"] == []
    assert calls == [("where are school forms", 3, "General")]


def test_search_rejects_unknown_topics_after_safety_check(monkeypatch):
    monkeypatch.setattr(main, "check_query_safety", lambda query: (True, None))
    with pytest.raises(HTTPException) as error:
        main.search_mps(
            main.SearchRequest(query="safe question", topic="Not a topic"),
            _request_with_user(),
        )
    assert error.value.status_code == 422


def test_general_is_the_frontend_default_and_reset_topic():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    topic_buttons = re.findall(r'<button[^>]*data-topic="([^"]+)"[^>]*>', html)

    assert topic_buttons[0] == "General"
    assert 'class="menu-item active" data-topic="General"' in html
    assert "|| 'General'" in app_js
    assert "const defaultTopic = 'General';" in app_js
