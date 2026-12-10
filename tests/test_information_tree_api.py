import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import main


ROOT = Path(__file__).resolve().parents[1]


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def _tree_data():
    return {
        "schema_version": "2.0",
        "categories": [
            {
                "label": "Staff",
                "children": [
                    {
                        "label": "Human Resources",
                        "topics": [
                            {
                                "label": "Handbooks",
                                "resource_ids": ["R-001", "MISSING-001", "R-001"],
                            },
                            {"label": "Benefits", "resource_ids": []},
                            {"label": "Other placement", "resource_ids": ["R-001"]},
                        ],
                    }
                ],
            }
        ],
    }


def _catalog_data():
    return {
        "schema_version": "2.0",
        "resources": [
            {
                "id": "R-001",
                "title": "Staff Handbook",
                "description": "Staff guidance.",
                "url": "https://example.test/handbook.pdf",
                "resource_type": "Handbook",
                "source_type": "district_website",
                "link_type": "direct_destination",
                "topics": ["Staff"],
                "information_tree_paths": ["Staff > Human Resources > Handbooks"],
                "keywords": ["staff", "handbook"],
                "staff_intent": "Find the staff handbook.",
                "access_note": "Public document.",
                "access_uncertain": False,
                "verification_warnings": [],
            },
            {
                "id": "UNMAPPED-001",
                "title": "Not mapped",
                "url": "https://example.test/unused",
            },
        ],
    }


def _authenticated_client():
    client = TestClient(main.app)
    response = client.post(
        "/api/auth/mock-login",
        json={"user_identifier": "teacher"},
    )
    assert response.status_code == 200
    return client


def _set_data_paths(monkeypatch, tmp_path, tree=None, catalog=None):
    tree_path = tmp_path / "information_tree.json"
    catalog_path = tmp_path / "resource_catalog_candidate.json"
    if tree is not None:
        _write_json(tree_path, tree)
    if catalog is not None:
        _write_json(catalog_path, catalog)
    monkeypatch.setattr(main, "INFORMATION_TREE_PATH", tree_path)
    monkeypatch.setattr(main, "RESOURCE_CATALOG_CANDIDATE_PATH", catalog_path)
    return tree_path, catalog_path


def test_information_tree_endpoint_resolves_unique_resources_and_missing_ids(
    monkeypatch, tmp_path
):
    _set_data_paths(monkeypatch, tmp_path, _tree_data(), _catalog_data())
    with _authenticated_client() as client:
        response = client.get("/api/information-tree")

    assert response.status_code == 200
    payload = response.json()
    topics = payload["categories"][0]["children"][0]["topics"]
    assert [topic["resource_ids"] for topic in topics] == [
        ["R-001"],
        [],
        ["R-001"],
    ]
    assert payload["missing_resource_ids"] == ["MISSING-001"]
    assert list(payload["resources"]) == ["R-001"]
    assert "UNMAPPED-001" not in payload["resources"]
    assert payload["resources"]["R-001"]["title"] == "Staff Handbook"
    assert payload["resources"]["R-001"]["description"] == "Staff guidance."
    assert payload["resources"]["R-001"]["url"] == "https://example.test/handbook.pdf"
    assert payload["resources"]["R-001"]["link_kind"] == "downloadable_document"


def test_information_tree_endpoint_preserves_empty_topics(monkeypatch, tmp_path):
    tree = _tree_data()
    tree["categories"][0]["children"][0]["topics"] = [
        {"label": "Empty topic", "resource_ids": []}
    ]
    _set_data_paths(monkeypatch, tmp_path, tree, _catalog_data())

    with _authenticated_client() as client:
        payload = client.get("/api/information-tree").json()

    topic = payload["categories"][0]["children"][0]["topics"][0]
    assert topic["label"] == "Empty topic"
    assert topic["resource_ids"] == []


@pytest.mark.parametrize("missing_file", ["tree", "catalog"])
def test_information_tree_endpoint_reports_missing_data_as_unavailable(
    monkeypatch, tmp_path, missing_file
):
    tree_path, catalog_path = _set_data_paths(
        monkeypatch, tmp_path, _tree_data(), _catalog_data()
    )
    (tree_path if missing_file == "tree" else catalog_path).unlink()

    with _authenticated_client() as client:
        response = client.get("/api/information-tree")

    assert response.status_code == 503
    assert response.json()["detail"] == "Information-tree data is temporarily unavailable."


@pytest.mark.parametrize("malformed_file", ["tree", "catalog"])
def test_information_tree_endpoint_reports_malformed_json_as_unavailable(
    monkeypatch, tmp_path, malformed_file
):
    tree_path, catalog_path = _set_data_paths(
        monkeypatch, tmp_path, _tree_data(), _catalog_data()
    )
    (tree_path if malformed_file == "tree" else catalog_path).write_text(
        "{malformed", encoding="utf-8"
    )

    with _authenticated_client() as client:
        response = client.get("/api/information-tree")

    assert response.status_code == 503


def test_information_tree_endpoint_requires_existing_session():
    with TestClient(main.app) as client:
        response = client.get("/api/information-tree")
    assert response.status_code == 401


def test_frontend_tree_is_data_driven_and_preserves_resource_feedback():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")

    assert 'id="information-tree"' in html
    assert 'data-resource-id="' not in html
    assert "fetch('/api/information-tree')" in app_js
    assert "renderInformationTree(await response.json())" in app_js
    assert "resources[resourceId]" in app_js
    assert "No resources mapped" in app_js
    assert "Downloadable document" in app_js
    assert "Hosted document" in app_js
    assert "accessMethod: 'tree'" in app_js
