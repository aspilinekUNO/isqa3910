from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from mps_data import load_resources, is_numbered_policy


ROOT = Path(__file__).resolve().parents[1]


def _authenticated_client():
    client = TestClient(main.app)

    response = client.post(
        "/api/auth/mock-login",
        json={"user_identifier": "teacher"},
    )

    assert response.status_code == 200
    return client


@pytest.fixture
def tree():
    with _authenticated_client() as client:
        response = client.get("/api/information-tree")

    assert response.status_code == 200
    return response.json()


def walk_resources(node):
    yield from node.get("resources", [])

    for child in node.get("children", {}).values():
        yield from walk_resources(child)


def validate_counts(node):
    actual_count = len(node.get("resources", []))

    for child in node.get("children", {}).values():
        actual_count += validate_counts(child)

    assert node["count"] == actual_count

    return actual_count


def test_information_tree_requires_authentication():
    with TestClient(main.app) as client:
        response = client.get("/api/information-tree")

    assert response.status_code == 401


def test_information_tree_contains_resources(tree):
    assert tree["count"] > 0
    assert tree["children"]
    assert "District" in tree["children"]


def test_information_tree_counts_are_accurate(tree):
    assert validate_counts(tree) == tree["count"]


def test_information_tree_resource_ids_are_unique(tree):
    ids = [
        resource["id"]
        for resource in walk_resources(tree)
    ]

    assert ids
    assert len(ids) == len(set(ids))


def test_information_tree_resources_match_catalog(tree):
    catalog = {
        resource["resource_id"]: resource
        for resource in load_resources()
    }

    for resource in walk_resources(tree):
        assert resource["id"] in catalog

        original = catalog[resource["id"]]

        assert resource["title"] == original["resource_name"]
        assert resource["url"] == original["source_url"]


def test_numbered_policies_have_separate_category(tree):
    catalog = {
        resource["resource_id"]: resource
        for resource in load_resources()
    }

    policy_count = 0

    for scope in tree["children"].values():
        for category, node in scope["children"].items():
            for resource in walk_resources(node):
                numbered = is_numbered_policy(
                    catalog[resource["id"]]
                )

                if numbered:
                    policy_count += 1
                    assert category == "District Policies"

                if category == "District Policies":
                    assert numbered

    assert policy_count > 0


@pytest.mark.parametrize(
    "error",
    [FileNotFoundError, ValueError]
)
def test_unavailable_catalog_returns_503(monkeypatch, error):
    def unavailable():
        raise error("Test catalog failure")

    main.load_information_tree_data.cache_clear()

    monkeypatch.setattr(
        main,
        "load_resources",
        unavailable
    )

    try:
        with _authenticated_client() as client:
            response = client.get("/api/information-tree")

        assert response.status_code == 503

    finally:
        main.load_information_tree_data.cache_clear()


def test_frontend_tree_is_data_driven():
    html = (
        ROOT / "frontend" / "index.html"
    ).read_text(encoding="utf-8")

    app_js = (
        ROOT / "frontend" / "app.js"
    ).read_text(encoding="utf-8")

    assert 'id="information-tree"' in html
    assert 'data-resource-id="' not in html
    assert "/api/information-tree" in app_js
    assert "renderInformationTree" in app_js
    assert "showTreeFeedback" in app_js
