import csv
import json
import logging
from pathlib import Path
import os
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from topics import TOPICS

from pydantic import BaseModel
from search import search_resources, check_query_safety
from backend.app.admin import router as admin_router

from starlette.middleware.sessions import SessionMiddleware
from .auth.mock_provider import MockAuthProvider

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
PROJECT_ROOT = BASE_DIR.parent
INFORMATION_TREE_PATH = PROJECT_ROOT / "information_tree.json"
RESOURCE_CATALOG_CANDIDATE_PATH = PROJECT_ROOT / "resource_catalog_candidate.json"
logger = logging.getLogger(__name__)
auth_provider = MockAuthProvider()

app = FastAPI(
    title="Project Backend",
    version="0.1.0",
    description="Starter FastAPI backend for a Python + JavaScript web app.",
)

class SearchRequest(BaseModel):
    query: str
    topic: str | None = None
    school: str | None = None


@app.middleware("http")
async def always_revalidate_frontend(request, call_next):
    """Make browsers check for updated HTML/JS/CSS on every load so staff and
    admins never run an old cached copy after a change or redeploy."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path == "/api/admin" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

app.include_router(admin_router)

class MockLoginRequest(BaseModel):
    user_identifier: str

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv(
        "SESSION_SECRET",
        "development-only-secret-change-me"
    ),
    same_site="lax",
    https_only=False
)

@app.get("/api/schools")
def get_schools() -> list[dict[str, str]]:
    schools_csv = PROJECT_ROOT / "data" / "schools.csv"
    schools: list[dict[str, str]] = []

    if not schools_csv.is_file():
        # The frontend falls back to a default school when this list is empty.
        return schools

    with schools_csv.open("r", encoding="utf-8", newline="") as csv_file:
        reader = csv.reader(csv_file)
        for row in reader:
            if not row:
                continue

            name, url = row[0], row[1] if len(row) > 1 else ""
            name = name.strip()
            url = url.strip()

            if not name or not url:
                continue
            if "school name" in name.lower() and "website" in url.lower():
                continue

            schools.append({"name": name, "url": url})

    return schools


class InformationTreeDataError(ValueError):
    """Raised when the information tree or candidate catalog cannot be loaded."""


def _read_json_data(path: Path, label: str) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise InformationTreeDataError("{} file is missing.".format(label)) from error
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise InformationTreeDataError("{} file could not be read.".format(label)) from error
    if not isinstance(document, dict):
        raise InformationTreeDataError("{} file must contain a JSON object.".format(label))
    return document


def _tree_resource_link_kind(url: str) -> str:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if (
        parsed.scheme.casefold() not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return ""
    suffix = Path(parsed.path).suffix.casefold()
    if suffix in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv"}:
        return "downloadable_document"
    host = parsed.hostname.casefold().rstrip(".")
    if (
        host == "drive.google.com"
        and parsed.path.casefold().startswith("/file/")
    ) or (
        host == "docs.google.com"
        and parsed.path.casefold().startswith(
            ("/document/", "/spreadsheets/", "/presentation/")
        )
    ):
        return "hosted_document"
    return "webpage"


def load_information_tree_data(
    information_tree_path: Path | None = None,
    resource_catalog_path: Path | None = None,
) -> dict:
    information_tree_path = information_tree_path or INFORMATION_TREE_PATH
    resource_catalog_path = resource_catalog_path or RESOURCE_CATALOG_CANDIDATE_PATH
    tree = _read_json_data(information_tree_path, "Information tree")
    catalog = _read_json_data(resource_catalog_path, "Resource catalog")
    categories = tree.get("categories")
    resources = catalog.get("resources")
    if not isinstance(categories, list):
        raise InformationTreeDataError("Information tree categories must be an array.")
    if not isinstance(resources, list):
        raise InformationTreeDataError("Resource catalog resources must be an array.")

    resources_by_id = {}
    duplicate_catalog_ids = set()
    for resource in resources:
        if not isinstance(resource, dict):
            continue
        resource_id = resource.get("id")
        if not isinstance(resource_id, str) or not resource_id.strip():
            continue
        resource_id = resource_id.strip()
        if resource_id in resources_by_id or resource_id in duplicate_catalog_ids:
            duplicate_catalog_ids.add(resource_id)
            logger.warning("Duplicate resource ID in candidate catalog: %s", resource_id)
            continue
        url = resource.get("url")
        link_kind = _tree_resource_link_kind(url) if isinstance(url, str) else ""
        if not link_kind:
            logger.warning("Skipping catalog resource with invalid or missing URL: %s", resource_id)
            continue
        resources_by_id[resource_id] = {
            "id": resource_id,
            "title": resource.get("title") if isinstance(resource.get("title"), str) else resource_id,
            "description": resource.get("description") if isinstance(resource.get("description"), str) else "",
            "url": url,
            "resource_type": resource.get("resource_type"),
            "source_type": resource.get("source_type"),
            "link_type": resource.get("link_type"),
            "topics": resource.get("topics") if isinstance(resource.get("topics"), list) else [],
            "information_tree_paths": (
                resource.get("information_tree_paths")
                if isinstance(resource.get("information_tree_paths"), list)
                else []
            ),
            "keywords": resource.get("keywords") if isinstance(resource.get("keywords"), list) else [],
            "staff_intent": resource.get("staff_intent") if isinstance(resource.get("staff_intent"), str) else "",
            "access_note": resource.get("access_note") if isinstance(resource.get("access_note"), str) else "",
            "access_uncertain": resource.get("access_uncertain"),
            "link_verification": resource.get("link_verification"),
            "verification_warnings": (
                resource.get("verification_warnings")
                if isinstance(resource.get("verification_warnings"), list)
                else []
            ),
            "link_kind": link_kind,
        }

    missing_resource_ids = set()
    mapped_resource_ids = set()

    def resolve_topics(topic_list):
        if not isinstance(topic_list, list):
            raise InformationTreeDataError("Information tree topics must be arrays.")
        resolved_topics = []
        for topic in topic_list:
            if not isinstance(topic, dict):
                continue
            topic_copy = {key: value for key, value in topic.items() if key != "resource_ids"}
            ids = topic.get("resource_ids", [])
            if not isinstance(ids, list):
                logger.warning("Ignoring malformed resource_ids for information-tree topic %s", topic.get("label"))
                ids = []
            resolved_ids = []
            for resource_id in ids:
                if not isinstance(resource_id, str) or not resource_id.strip():
                    continue
                resource_id = resource_id.strip()
                if resource_id not in resources_by_id:
                    missing_resource_ids.add(resource_id)
                    continue
                mapped_resource_ids.add(resource_id)
                if resource_id not in resolved_ids:
                    resolved_ids.append(resource_id)
            topic_copy["resource_ids"] = resolved_ids
            resolved_topics.append(topic_copy)
        return resolved_topics

    resolved_categories = []
    for category in categories:
        if not isinstance(category, dict):
            continue
        children = category.get("children", [])
        if not isinstance(children, list):
            raise InformationTreeDataError("Information tree category children must be arrays.")
        category_copy = {key: value for key, value in category.items() if key != "children"}
        resolved_children = []
        for child in children:
            if not isinstance(child, dict):
                continue
            topics = child.get("topics", [])
            child_copy = {key: value for key, value in child.items() if key != "topics"}
            child_copy["topics"] = resolve_topics(topics)
            resolved_children.append(child_copy)
        category_copy["children"] = resolved_children
        resolved_categories.append(category_copy)

    if missing_resource_ids:
        logger.warning(
            "Information tree references resource IDs not available in the candidate catalog: %s",
            ", ".join(sorted(missing_resource_ids)),
        )
    return {
        "categories": resolved_categories,
        "resources": {
            resource_id: resource
            for resource_id, resource in resources_by_id.items()
            if resource_id in mapped_resource_ids
        },
        "missing_resource_ids": sorted(missing_resource_ids),
        "duplicate_catalog_ids": sorted(duplicate_catalog_ids),
    }


@app.get("/api/information-tree")
def get_information_tree(request: Request) -> dict:
    if request.session.get("user") is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    try:
        return load_information_tree_data()
    except InformationTreeDataError as error:
        logger.error("Unable to load information-tree data: %s", error)
        raise HTTPException(
            status_code=503,
            detail="Information-tree data is temporarily unavailable.",
        ) from error


@app.post("/api/search")
def search_mps(
    search_request: SearchRequest,
    request: Request
):
    # Require the user to be logged in
    user = request.session.get("user")

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    # Check the query for student privacy/safety concerns
    allowed, reason = check_query_safety(
        search_request.query
    )

    if not allowed:
        return {
            "query": search_request.query,
            "blocked": True,
            "reason": reason,
            "results": []
        }

    if search_request.topic is not None and search_request.topic not in TOPICS:
        raise HTTPException(
            status_code=422,
            detail="Unknown topic."
        )

    # Search for relevant MPS resources
    results = search_resources(
        search_request.query,
        number_of_results=3,
        topic=search_request.topic,
        school=search_request.school,
    )

    return {
        "query": search_request.query,
        "blocked": False,
        "results": results
    }

@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "message": "Backend is running",
    }

@app.post("/api/auth/mock-login")
def mock_login(login: MockLoginRequest, request: Request):

    user = auth_provider.authenticate(
        login.user_identifier
    )

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid development user."
        )

    request.session["user"] = {
        "user_id": user.user_id,
        "display_name": user.display_name,
        "email": user.email,
        "role": user.role,
        "school": user.school
    }

    return {
        "authenticated": True,
        "user": request.session["user"]
    }


@app.get("/api/auth/me")
def get_current_user(request: Request):

    user = request.session.get("user")

    if user is None:
        return {
            "authenticated": False,
            "user": None
        }

    return {
        "authenticated": True,
        "user": user
    }


@app.post("/api/auth/logout")
def logout(request: Request):

    request.session.clear()

    return {
        "authenticated": False
    }


@app.get("/")
async def serve_frontend() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
