import secrets

import httpx2 as httpx
from fastapi import Depends, Header, HTTPException

from backend.config import get_settings

VIEW_ROLES = {"sre", "approver", "administrator", "stakeholder"}
APPROVE_ROLES = {"approver", "administrator"}


def require_dashboard_auth(authorization: str = Header(default="")) -> dict:
    s = get_settings()
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in required")
    if not s.supabase_url or not s.supabase_anon_key:
        raise HTTPException(503, "Authentication is not configured")
    try:
        r = httpx.get(
            f"{s.supabase_url.rstrip('/')}/auth/v1/user",
            headers={"apikey": s.supabase_anon_key, "Authorization": authorization},
            timeout=5,
        )
    except httpx.HTTPError:
        raise HTTPException(503, "Could not reach the auth server")
    if r.status_code != 200:
        raise HTTPException(401, "Session expired, sign in again")
    user = r.json()
    role = user.get("app_metadata", {}).get("role")
    if role not in VIEW_ROLES:
        raise HTTPException(403, "Your account has no Warden role")
    return {"email": user["email"], "role": role}


def require_approver(user: dict = Depends(require_dashboard_auth)) -> dict:
    if user["role"] not in APPROVE_ROLES:
        raise HTTPException(403, "Your role cannot approve or reject")
    return user


def require_internal_key(x_internal_key: str = Header(default="")) -> None:
    key = get_settings().internal_api_key
    if not key or not secrets.compare_digest(x_internal_key.encode(), key.encode()):
        raise HTTPException(401, "Invalid internal key")