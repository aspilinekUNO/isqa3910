from fastapi import HTTPException, Request

from . import app_service
from ..users import IdentityConflict, find_active_user, provision_app_service_user


def require_session_user(request: Request):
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
        raise HTTPException(status_code=401, detail="Authentication required.")
    expected_user = request.headers.get("X-Expected-User")
    if expected_user and expected_user != user["user_id"]:
        raise HTTPException(status_code=409, detail="Your session changed. Reload the page.")
    return user
