from __future__ import annotations

from dataclasses import dataclass

import jwt
from flask import current_app, g, has_request_context, request, session
from flask_login import current_user

from .extensions import db
from .jwt_utils import decode_token
from .models import AdminUser, canonical_role

ADMIN_ACTOR_ROLES = {"ops", "admin", "superadmin"}


class BearerActorResolutionError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = int(status_code)


@dataclass(frozen=True)
class AdminActor:
    admin_id: int | None
    role: str | None
    structure_id: int | None
    is_authenticated: bool
    is_platform_global: bool
    auth_source: str | None
    raw_admin: AdminUser | None

    @property
    def is_admin(self) -> bool:
        return self.is_authenticated and self.role in ADMIN_ACTOR_ROLES

    @property
    def is_structure_attached(self) -> bool:
        return self.structure_id is not None

    @property
    def is_ops(self) -> bool:
        return self.role == "ops"

    @property
    def has_founder_global_access(self) -> bool:
        return (
            self.is_authenticated
            and self.role == "superadmin"
            and self.is_platform_global
        )

    @property
    def tenant_scope_id(self) -> int | None:
        if self.is_platform_global:
            return None
        return self.structure_id


def _anonymous_actor(auth_source: str | None) -> AdminActor:
    return AdminActor(
        admin_id=None,
        role=None,
        structure_id=None,
        is_authenticated=False,
        is_platform_global=False,
        auth_source=auth_source,
        raw_admin=None,
    )


def _normalize_int(raw_value: object) -> int | None:
    if raw_value in (None, ""):
        return None
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return None


def load_admin_user(admin_id: object) -> AdminUser | None:
    normalized_id = _normalize_int(admin_id)
    if normalized_id is None:
        return None
    return db.session.get(AdminUser, normalized_id)


def admin_organization_is_suspended(admin_user: AdminUser | None) -> bool:
    if admin_user is None or admin_user.structure_id is None:
        return False
    structure = admin_user.structure
    return structure is not None and structure.status == "suspended"


def _session_admin_user() -> AdminUser | None:
    admin_user = load_admin_user(
        session.get("admin_user_id")
        or session.get("admin_id")
        or session.get("user_id")
    )
    if admin_user is None and isinstance(current_user, AdminUser):
        return current_user
    return admin_user


def admin_session_organization_is_suspended() -> bool:
    # Flask-Login is also used during interactive MFA, before admin_logged_in.
    if isinstance(current_user, AdminUser) and admin_organization_is_suspended(
        current_user
    ):
        return True
    if session.get("admin_logged_in"):
        return admin_organization_is_suspended(_session_admin_user())
    if session.get("pending_email_2fa"):
        return admin_organization_is_suspended(
            load_admin_user(session.get("pending_admin_user_id"))
        )
    return False


def _build_actor(admin_user: AdminUser | None, *, auth_source: str) -> AdminActor:
    if admin_user is None or not bool(getattr(admin_user, "is_active", False)):
        return _anonymous_actor(auth_source)

    role = canonical_role(getattr(admin_user, "role", None))
    structure_id = _normalize_int(getattr(admin_user, "structure_id", None))
    return AdminActor(
        admin_id=_normalize_int(getattr(admin_user, "id", None)),
        role=role,
        structure_id=structure_id,
        is_authenticated=True,
        is_platform_global=role == "superadmin" and structure_id is None,
        auth_source=auth_source,
        raw_admin=admin_user,
    )


def _bearer_actor_requires_mfa(actor: AdminActor) -> bool:
    """Fail closed: bearer JWTs do not carry an MFA proof."""
    return bool(
        current_app.config.get("MFA_ENABLED", False)
        and current_app.config.get("REQUIRE_ADMIN_MFA", True)
        and actor.role in {"admin", "superadmin"}
    )


def resolve_session_admin_actor() -> AdminActor:
    cached = getattr(g, "_session_admin_actor", None)
    if cached is not None:
        return cached

    if not session.get("admin_logged_in"):
        actor = _anonymous_actor("session")
        g._session_admin_actor = actor
        return actor

    admin_user = _session_admin_user()
    actor = (
        _anonymous_actor("session")
        if admin_organization_is_suspended(admin_user)
        else _build_actor(admin_user, auth_source="session")
    )
    g._session_admin_actor = actor
    return actor


def _decode_bearer_claims() -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise BearerActorResolutionError("Missing Bearer token", 401)

    token = auth.split(" ", 1)[1].strip()
    try:
        return decode_token(token, "access")
    except jwt.ExpiredSignatureError as exc:
        raise BearerActorResolutionError("Token expired", 401) from exc
    except jwt.InvalidTokenError as exc:
        raise BearerActorResolutionError("Invalid token", 401) from exc


def resolve_bearer_admin_actor() -> AdminActor:
    cached = getattr(g, "_bearer_admin_actor", None)
    if cached is not None:
        return cached

    claims = getattr(g, "api_claims", None)
    if claims is None:
        claims = _decode_bearer_claims()
        g.api_claims = claims

    g.api_user_id = claims.get("sub")
    admin_user = load_admin_user(claims.get("sub"))
    if admin_organization_is_suspended(admin_user):
        raise BearerActorResolutionError("Invalid token", 401)
    actor = _build_actor(admin_user, auth_source="bearer")
    if actor.is_authenticated and _bearer_actor_requires_mfa(actor):
        raise BearerActorResolutionError("MFA required", 401)
    g._bearer_admin_actor = actor
    return actor


def resolve_current_admin_actor() -> AdminActor:
    if not has_request_context():
        return AdminActor(
            admin_id=None,
            role=None,
            structure_id=None,
            is_authenticated=False,
            is_platform_global=False,
            auth_source="none",
            raw_admin=None,
        )

    cached = getattr(g, "_current_admin_actor", None)
    if cached is not None:
        return cached

    auth = ""
    auth = request.headers.get("Authorization", "")
    actor = (
        resolve_bearer_admin_actor()
        if auth.startswith("Bearer ")
        else resolve_session_admin_actor()
    )
    g._current_admin_actor = actor
    return actor
