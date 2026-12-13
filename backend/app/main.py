import csv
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
from functools import lru_cache
from mps_data import load_resources, is_numbered_policy

from starlette.middleware.sessions import SessionMiddleware
from .auth.mock_provider import MockAuthProvider

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
PROJECT_ROOT = BASE_DIR.parent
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


@lru_cache(maxsize=1)
def load_information_tree_data():
    tree = {
        "count": 0,
        "children": {}
    }

    try:
        resources = load_resources()
    except (OSError, ValueError) as error:
        raise InformationTreeDataError(
            "Resource catalog could not be loaded."
        ) from error

    for resource in resources:
        url = resource["source_url"]
        link_kind = _tree_resource_link_kind(url)

        if not link_kind:
            continue

        hierarchy = list(resource["hierarchy"])

        if is_numbered_policy(resource):
            hierarchy = [
                resource["scope_name"],
                "District Policies",
                "Numbered Policies"
            ]

        node = tree
        node["count"] += 1

        for name in hierarchy:
            node = node["children"].setdefault(
                name,
                {
                    "count": 0,
                    "children": {}
                }
            )

            node["count"] += 1

        node.setdefault("resources", []).append({
            "id": resource["resource_id"],
            "title": resource["resource_name"],
            "url": url,
            "resource_type": resource["resource_type"],
            "link_kind": link_kind
        })

    return tree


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
