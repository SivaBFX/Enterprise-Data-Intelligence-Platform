"""Databricks Apps end-user authentication and OBO client helpers."""

from dataclasses import dataclass, field
import hashlib
import os
import re
import time
from typing import Dict, Mapping, Optional, Tuple

from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config
import streamlit as st

from utils.database import _get_config_value
from utils.monitoring import record_event


@dataclass(frozen=True)
class UserIdentity:
    """Immutable representation of the authenticated end user for the current request."""

    user_id: str
    email: str
    display_name: str
    initials: str
    access_token: Optional[str] = field(default=None, repr=False)
    auth_source: str = "unauthenticated"
    is_authenticated: bool = False
    cache_key: str = "anon"
    scim_groups: Tuple[str, ...] = ()


def _hash_value(raw: str) -> str:
    """Return a stable SHA-256 hex digest for cache scoping and redacted telemetry."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _derive_initials(display_name: str, email: str) -> str:
    """Derive 1-2 uppercase initials from display name or email local-part."""
    cleaned_name = (display_name or "").strip()
    if cleaned_name and "@" not in cleaned_name:
        parts = [p for p in re.split(r"[\s._-]+", cleaned_name) if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        if len(parts) == 1:
            return parts[0][:2].upper()

    local_part = (email or "").split("@")[0]
    parts = [p for p in re.split(r"[\s._-]+", local_part) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if parts:
        return parts[0][:2].upper()
    return "U"


def extract_request_headers(
    headers: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """Return lowercased HTTP request headers from explicit mapping or st.context.headers."""
    source = headers
    if source is None:
        ctx = getattr(st, "context", None)
        source = getattr(ctx, "headers", None) if ctx is not None else None

    if not source:
        return {}

    normalized: Dict[str, str] = {}
    try:
        for k, v in dict(source).items():
            if k is not None and v is not None:
                normalized[str(k).strip().lower()] = str(v).strip()
    except Exception:
        return {}
    return normalized


def create_obo_workspace_client(access_token: str) -> WorkspaceClient:
    """Instantiate a WorkspaceClient strictly scoped to the user's OBO access token."""
    cleaned_token = (access_token or "").strip()
    if not cleaned_token:
        raise ValueError("User OBO access token is required.")

    host = _get_config_value("DATABRICKS_HOST")
    if not host:
        try:
            host = Config().host or ""
        except Exception:
            host = ""

    if host:
        return WorkspaceClient(host=host, token=cleaned_token, auth_type="pat")
    return WorkspaceClient(token=cleaned_token, auth_type="pat")


def _extract_group_names(scim_groups: object) -> Tuple[str, ...]:
    """Normalize SCIM group entries from databricks-sdk objects or dicts."""
    names = []
    for item in scim_groups or []:
        if isinstance(item, dict):
            val = item.get("display") or item.get("displayName") or item.get("value")
        else:
            val = (
                getattr(item, "display", None)
                or getattr(item, "display_name", None)
                or getattr(item, "value", None)
            )
        if val:
            names.append(str(val).strip())
    return tuple(dict.fromkeys(names))


def _fetch_obo_scim_profile(
    access_token: str,
) -> Tuple[Optional[str], Optional[str], Optional[str], Tuple[str, ...]]:
    """Fetch user profile metadata via iam.current-user:read, cached per token hash."""
    token_hash = _hash_value(access_token)[:24]
    cache_slot = "_auth_scim_profile_cache"
    try:
        cached = st.session_state.get(cache_slot)
        if isinstance(cached, dict) and cached.get("token_hash") == token_hash:
            return (
                cached.get("user_id"),
                cached.get("user_name"),
                cached.get("display_name"),
                tuple(cached.get("groups", ())),
            )
    except Exception:
        pass

    try:
        client = create_obo_workspace_client(access_token)
        me = client.current_user.me()
        user_id = str(getattr(me, "id", "") or "").strip() or None
        user_name = str(getattr(me, "user_name", "") or "").strip() or None
        display_name = str(getattr(me, "display_name", "") or "").strip() or None
        groups = _extract_group_names(getattr(me, "groups", None))
        try:
            st.session_state[cache_slot] = {
                "token_hash": token_hash,
                "user_id": user_id,
                "user_name": user_name,
                "display_name": display_name,
                "groups": list(groups),
            }
        except Exception:
            pass
        return user_id, user_name, display_name, groups
    except Exception:
        return None, None, None, ()


def get_authenticated_user(
    headers: Optional[Mapping[str, str]] = None,
    enrich_from_scim: bool = True,
) -> UserIdentity:
    """Resolve authenticated user identity from Databricks Apps proxy headers.

    Never trusts session_state, URL query parameters, or UI selections.
    Fails closed when identity headers are absent unless explicit local-dev mode is enabled.
    """
    started = time.perf_counter()
    hdrs = extract_request_headers(headers)

    email = hdrs.get("x-forwarded-email", "").strip()
    preferred_username = hdrs.get("x-forwarded-preferred-username", "").strip()
    forwarded_user = hdrs.get("x-forwarded-user", "").strip()
    access_token = hdrs.get("x-forwarded-access-token", "").strip() or None

    scim_id: Optional[str] = None
    scim_username: Optional[str] = None
    scim_display: Optional[str] = None
    scim_groups: Tuple[str, ...] = ()

    if access_token and enrich_from_scim:
        scim_id, scim_username, scim_display, scim_groups = _fetch_obo_scim_profile(
            access_token
        )

    resolved_email = email or (
        scim_username if scim_username and "@" in scim_username else ""
    ) or (
        preferred_username if "@" in preferred_username else ""
    )
    resolved_id = scim_id or forwarded_user or preferred_username or resolved_email
    resolved_display = (
        scim_display
        or (preferred_username if preferred_username and "@" not in preferred_username else "")
        or (resolved_email.split("@")[0] if resolved_email else "")
        or resolved_id
    )

    if access_token and (resolved_id or resolved_email):
        token_fp = _hash_value(access_token)[:16]
        cache_key = _hash_value(f"databricks_obo|{resolved_id}|{resolved_email}|{token_fp}")[:24]
        identity = UserIdentity(
            user_id=resolved_id,
            email=resolved_email or resolved_id,
            display_name=resolved_display,
            initials=_derive_initials(resolved_display, resolved_email),
            access_token=access_token,
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key=cache_key,
            scim_groups=scim_groups,
        )
        record_event(
            category="auth",
            target=cache_key[:10],
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail="source=databricks_obo obo=True",
        )
        return identity

    if resolved_email or forwarded_user or preferred_username:
        cache_key = _hash_value(f"databricks_headers|{resolved_id}|{resolved_email}")[:24]
        identity = UserIdentity(
            user_id=resolved_id,
            email=resolved_email or resolved_id,
            display_name=resolved_display,
            initials=_derive_initials(resolved_display, resolved_email),
            access_token=None,
            auth_source="databricks_headers",
            is_authenticated=True,
            cache_key=cache_key,
            scim_groups=(),
        )
        record_event(
            category="auth",
            target=cache_key[:10],
            status="warning",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail="source=databricks_headers obo=False",
        )
        return identity

    # Optional explicit local-development override (never active inside Databricks Apps)
    in_databricks_app = bool(os.getenv("DATABRICKS_APP_NAME", "").strip())
    allow_local_dev = (
        os.getenv("ALLOW_LOCAL_DEV_AUTH", "").strip().lower() in {"1", "true", "yes"}
    )
    local_email = os.getenv("LOCAL_DEV_USER_EMAIL", "").strip()
    if not in_databricks_app and allow_local_dev and local_email:
        local_token = os.getenv("LOCAL_DEV_ACCESS_TOKEN", "").strip() or None
        local_display = os.getenv("LOCAL_DEV_USER_NAME", "").strip() or local_email.split("@")[0]
        cache_key = _hash_value(f"local_dev|{local_email}")[:24]
        identity = UserIdentity(
            user_id=local_email,
            email=local_email,
            display_name=local_display,
            initials=_derive_initials(local_display, local_email),
            access_token=local_token,
            auth_source="local_dev",
            is_authenticated=True,
            cache_key=cache_key,
            scim_groups=(),
        )
        record_event(
            category="auth",
            target=cache_key[:10],
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail="source=local_dev",
        )
        return identity

    record_event(
        category="auth",
        target="unauth",
        status="warning",
        duration_ms=(time.perf_counter() - started) * 1000.0,
        detail="source=unauthenticated",
    )
    return UserIdentity(
        user_id="",
        email="",
        display_name="Unauthenticated User",
        initials="--",
        access_token=None,
        auth_source="unauthenticated",
        is_authenticated=False,
        cache_key="anon",
        scim_groups=(),
    )
