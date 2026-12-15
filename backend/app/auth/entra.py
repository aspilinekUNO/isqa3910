import os
from functools import lru_cache
from urllib.parse import urlparse
from uuid import UUID

import msal
import jwt


def configuration():
    names = ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET", "ENTRA_REDIRECT_URI")
    values = {name: os.getenv(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise RuntimeError("Missing Entra configuration: " + ", ".join(missing))
    for name in ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID"):
        try:
            values[name] = str(UUID(values[name]))
        except ValueError as exc:
            raise RuntimeError(f"{name} must be a GUID") from exc
    uri = urlparse(values["ENTRA_REDIRECT_URI"])
    local_http = uri.scheme == "http" and uri.hostname in ("localhost", "127.0.0.1", "::1")
    if ((uri.scheme != "https" and not local_http) or not uri.hostname
            or uri.username or uri.password or uri.query or uri.fragment
            or uri.path != "/api/auth/callback"):
        raise RuntimeError("ENTRA_REDIRECT_URI must be the HTTPS /api/auth/callback URL (HTTP allowed on localhost).")
    if os.getenv("SESSION_HTTPS_ONLY", "true").lower() == "false" and not local_http:
        raise RuntimeError("SESSION_HTTPS_ONLY=false is only permitted for an HTTP localhost redirect.")
    return values


def create_client(config):
    return msal.ConfidentialClientApplication(
        config["ENTRA_CLIENT_ID"],
        authority=f"https://login.microsoftonline.com/{config['ENTRA_TENANT_ID']}",
        client_credential=config["ENTRA_CLIENT_SECRET"],
    )


@lru_cache(maxsize=4)
def signing_keys(tenant_id):
    return jwt.PyJWKClient(f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys")


def verify_id_token(result, config):
    token = result.get("id_token")
    if not token or not result.get("id_token_claims"):
        raise jwt.InvalidTokenError("Missing ID token or nonce-validated claims")
    key = signing_keys(config["ENTRA_TENANT_ID"]).get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        audience=config["ENTRA_CLIENT_ID"],
        issuer=f"https://login.microsoftonline.com/{config['ENTRA_TENANT_ID']}/v2.0",
        leeway=120,
        options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce", "tid", "oid"]},
    )
    if claims != result["id_token_claims"]:
        raise jwt.InvalidTokenError("ID token claims differ from nonce-validated claims")
    return claims
