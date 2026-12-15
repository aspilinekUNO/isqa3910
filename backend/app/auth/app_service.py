import base64
import binascii
import json

from fastapi import HTTPException, Request

from ..users import canonical_object_id


OID = ("oid", "http://schemas.microsoft.com/identity/claims/objectidentifier")
TID = ("tid", "http://schemas.microsoft.com/identity/claims/tenantid")
EMAIL = ("email", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress")
NAME = ("name", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name")


def identity_from_request(request: Request):
    header = request.headers.get("X-MS-CLIENT-PRINCIPAL")
    if not header:
        return None
    try:
        principal = json.loads(base64.b64decode(header, validate=True))
        if not isinstance(principal, dict) or principal.get("auth_typ", "").lower() != "aad":
            raise ValueError("Invalid identity provider")
        raw_claims = principal["claims"]
        if not isinstance(raw_claims, list):
            raise ValueError("Invalid claims")
        claims = {}
        for claim in raw_claims:
            if not isinstance(claim, dict):
                raise ValueError("Invalid claim")
            typ, val = claim["typ"], claim["val"]
            if not isinstance(typ, str) or not isinstance(val, str):
                raise ValueError("Invalid claim")
            claims.setdefault(typ, set()).add(val)

        def claim_value(names, combined=True):
            if not combined:
                for name in names:
                    value = claim_value((name,))
                    if value:
                        return value
                return None
            values = {value for name in names for value in claims.get(name, set()) if value}
            if len(values) > 1:
                raise ValueError("Ambiguous identity claim")
            return next(iter(values), None)

        tenant = canonical_object_id(claim_value(TID))
        object_id = canonical_object_id(claim_value(OID))
        email = claim_value(EMAIL, combined=False)
        name = claim_value(NAME, combined=False) or "Microsoft user"
        if len(name) > 255 or (email and len(email) > 255):
            raise ValueError("Profile claim too long")
        return {"tenant_id": tenant, "object_id": object_id, "email": email, "name": name}
    except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid Microsoft identity from App Service.") from exc
