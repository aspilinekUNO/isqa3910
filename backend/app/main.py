import csv
import logging
from functools import lru_cache
from pathlib import Path
import os
from urllib.parse import urlsplit

import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from topics import TOPICS

from pydantic import BaseModel
from search import search_resources, check_query_safety
from mps_data import get_resource, is_numbered_policy, load_resources
from backend.app.admin import PRIVACY_PLACEHOLDER, router as admin_router
from backend.app.chat_history import (
    ConversationNotFound, add_bookmark, get_history, list_bookmarks,
    list_conversations, remove_bookmark, save_exchange,
)
from backend.app.users import (
    IdentityConflict, canonical_object_id, find_active_user,
    provision_app_service_user, update_last_login,
)

from starlette.middleware.sessions import SessionMiddleware
from .auth import app_service, entra
from .auth.current_user import require_session_user

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
PROJECT_ROOT = BASE_DIR.parent
logger = logging.getLogger(__name__)
app = FastAPI(
    title="Project Backend",
    version="0.1.0",
    description="Starter FastAPI backend for a Python + JavaScript web app.",
)

class SearchRequest(BaseModel):
    query: str
    topic: str | None = None
    school: str | None = None
    conversation_id: str | None = None


@app.middleware("http")
async def always_revalidate_frontend(request, call_next):
    """Make browsers check for updated HTML/JS/CSS on every load so staff and
    admins never run an old cached copy after a change or redeploy."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path == "/api/admin" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    elif path in ("/api/search", "/api/feedback") or path.startswith(
        ("/api/auth/", "/api/chat/", "/api/bookmarks", "/api/admin/")
    ):
        response.headers["Cache-Control"] = "no-store"
    return response

app.include_router(admin_router)

platform_auth_enabled = os.getenv("WEBSITE_AUTH_ENABLED", "").lower() == "true"
auth_mode = os.getenv("AUTH_MODE", "app_service" if platform_auth_enabled else "entra")
if auth_mode not in ("app_service", "entra"):
    raise RuntimeError("AUTH_MODE must be 'app_service' or 'entra'.")
app.state.auth_mode = auth_mode
if auth_mode == "app_service":
    if not platform_auth_enabled or not os.getenv("WEBSITE_SITE_NAME"):
        raise RuntimeError("App Service authentication must be enabled before using app_service mode.")
else:
    session_secret = os.getenv("SESSION_SECRET", "")
    if len(session_secret) < 32 or session_secret == "development-only-secret-change-me":
        raise RuntimeError("Set SESSION_SECRET to a unique random value of at least 32 characters.")
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        same_site="lax",
        https_only=os.getenv("SESSION_HTTPS_ONLY", "true").lower() != "false"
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
    require_session_user(request)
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
    user = require_session_user(request)
    if search_request.topic and search_request.topic not in TOPICS:
        raise HTTPException(status_code=422, detail="Unknown topic.")

    # Check the query for student privacy/safety concerns
    allowed, reason = check_query_safety(
        search_request.query
    )

    results = []
    if allowed:
        results = search_resources(
            search_request.query,
            number_of_results=3,
            topic=search_request.topic,
            school=search_request.school,
        )

    try:
        created_at, conversation_id = save_exchange(
            user["user_id"],
            search_request.query if allowed else PRIVACY_PLACEHOLDER,
            search_request.topic,
            not allowed,
            results,
            search_request.conversation_id,
            search_request.query if not allowed else None,
            reason if not allowed else None,
        )
    except ConversationNotFound as error:
        raise HTTPException(status_code=404, detail="Conversation not found.") from error

    return {
        "query": search_request.query,
        "blocked": not allowed,
        "reason": reason,
        "results": results,
        "created_at": created_at,
        "conversation_id": conversation_id,
    }


@app.get("/api/chat/history")
def chat_history(request: Request):
    user = require_session_user(request)
    return {"exchanges": get_history(user["user_id"])}


@app.get("/api/chat/conversations")
def conversations(request: Request):
    user = require_session_user(request)
    return {"conversations": list_conversations(user["user_id"])}


@app.get("/api/chat/conversations/{conversation_id}")
def conversation_history(conversation_id: str, request: Request):
    user = require_session_user(request)
    try:
        return {"exchanges": get_history(user["user_id"], conversation_id)}
    except ConversationNotFound as error:
        raise HTTPException(status_code=404, detail="Conversation not found.") from error


@app.get("/api/bookmarks")
def bookmarks(request: Request):
    user = require_session_user(request)
    resources = []
    for resource_id in list_bookmarks(user["user_id"]):
        resource = get_resource(resource_id)
        if resource and _tree_resource_link_kind(resource["source_url"]):
            resources.append({
                "resource_id": resource_id, "resource_name": resource["resource_name"],
                "source_url": resource["source_url"],
            })
        else:
            resources.append({"resource_id": resource_id, "resource_name": "Resource unavailable", "source_url": None})
    return {"bookmarks": resources}


@app.put("/api/bookmarks/{resource_id}")
def bookmark_resource(resource_id: str, request: Request):
    user = require_session_user(request)
    resource = get_resource(resource_id)
    if not resource or not _tree_resource_link_kind(resource["source_url"]):
        raise HTTPException(status_code=404, detail="Resource not found.")
    add_bookmark(user["user_id"], resource_id)
    return {"saved": True}


@app.delete("/api/bookmarks/{resource_id}")
def unbookmark_resource(resource_id: str, request: Request):
    user = require_session_user(request)
    remove_bookmark(user["user_id"], resource_id)
    return {"saved": False}

@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "message": "Backend is running",
    }

@app.get("/api/auth/login")
def login(request: Request):
    if request.app.state.auth_mode == "app_service":
        return RedirectResponse("/.auth/login/aad?post_login_redirect_uri=/", status_code=302)
    config = entra.configuration()
    flow = entra.create_client(config).initiate_auth_code_flow(
        scopes=[], redirect_uri=config["ENTRA_REDIRECT_URI"]
    )
    request.session.clear()
    request.session["auth_flow"] = flow
    return RedirectResponse(flow["auth_uri"], status_code=302)


@app.get("/api/auth/callback")
def auth_callback(request: Request):
    if request.app.state.auth_mode == "app_service":
        raise HTTPException(status_code=404, detail="Not found.")
    flow = request.session.pop("auth_flow", None)
    if not flow:
        raise HTTPException(status_code=400, detail="Sign-in session expired. Please sign in again.")
    config = entra.configuration()
    try:
        result = entra.create_client(config).acquire_token_by_auth_code_flow(flow, dict(request.query_params))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid sign-in response.") from exc
    if result.get("error"):
        raise HTTPException(status_code=401, detail="Microsoft sign-in failed.")
    try:
        claims = entra.verify_id_token(result, config)
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(status_code=503, detail="Microsoft signing keys are unavailable.") from exc
    except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
        raise HTTPException(status_code=401, detail="Microsoft sign-in failed.") from exc
    if claims.get("tid") != config["ENTRA_TENANT_ID"]:
        raise HTTPException(status_code=401, detail="Microsoft sign-in failed.")
    try:
        object_id = canonical_object_id(claims["oid"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=401, detail="Microsoft sign-in failed.") from exc
    user = find_active_user(object_id)
    if user is None or not update_last_login(object_id):
        raise HTTPException(status_code=403, detail="This account is not authorized. Contact an administrator.")
    request.session.clear()
    request.session["entra_object_id"] = object_id
    return RedirectResponse("/", status_code=303)


@app.get("/api/auth/me")
def get_current_user(request: Request):
    if request.app.state.auth_mode == "app_service":
        identity = app_service.identity_from_request(request)
        try:
            user = provision_app_service_user(identity) if identity else None
        except IdentityConflict as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    else:
        object_id = request.session.get("entra_object_id")
        user = find_active_user(object_id) if object_id else None

    if user is None:
        return {
            "authenticated": False,
            "user": None
        }

    return {
        "authenticated": True,
        "user": {key: value for key, value in user.items() if key != "entra_object_id"}
    }


@app.post("/api/auth/logout")
def logout(request: Request):
    if request.app.state.auth_mode == "app_service":
        return {"authenticated": False, "logout_url": "/.auth/logout?post_logout_redirect_uri=/"}
    request.session.clear()
    return {"authenticated": False}


@app.get("/")
async def serve_frontend() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
