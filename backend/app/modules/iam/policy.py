"""Authorisation policy.

The policy is pure: it takes identifiers and plain attributes, never ORM
objects. This keeps `iam` independent of `catalog` (architecture section 3).

Two decisions live here:
1. API actions by role.
2. Data access by licence permission (ADR-008), with default deny.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from app.core.errors import AppError, ErrorCode

ROLES = ("viewer", "analyst", "curator", "admin")


class ApiAction(StrEnum):
    CATALOG_READ = "catalog:read"
    LAYER_READ = "layer:read"
    ANALYSIS_RUN = "analysis:run"
    VERSION_WRITE = "version:write"
    VERSION_PUBLISH = "version:publish"
    JOB_CREATE = "job:create"
    PERMISSION_DECIDE = "permission:decide"
    LICENSE_MANAGE = "license:manage"
    GRID_VERIFY = "grid:verify"
    USER_MANAGE = "user:manage"
    SETTINGS_WRITE = "settings:write"
    AUDIT_READ = "audit:read"


class DataAction(StrEnum):
    INTERNAL_VIEW = "internal_view"
    INTERNAL_ANALYSIS = "internal_analysis"
    PUBLIC_VIEW = "public_view"
    PUBLIC_DOWNLOAD = "public_download"
    REDISTRIBUTION = "redistribution"


ROLE_PERMISSIONS: dict[str, frozenset[ApiAction]] = {
    "viewer": frozenset({ApiAction.CATALOG_READ, ApiAction.LAYER_READ}),
    "analyst": frozenset(
        {ApiAction.CATALOG_READ, ApiAction.LAYER_READ, ApiAction.ANALYSIS_RUN}
    ),
    "curator": frozenset(
        {
            ApiAction.CATALOG_READ,
            ApiAction.LAYER_READ,
            ApiAction.ANALYSIS_RUN,
            ApiAction.VERSION_WRITE,
            ApiAction.VERSION_PUBLISH,
            ApiAction.JOB_CREATE,
            ApiAction.PERMISSION_DECIDE,
            ApiAction.GRID_VERIFY,
        }
    ),
    "admin": frozenset(ApiAction),
}


@dataclass(frozen=True, slots=True)
class Actor:
    id: str
    email: str
    roles: frozenset[str] = field(default_factory=frozenset)
    is_active: bool = True
    is_service: bool = False

    def has_role(self, role: str) -> bool:
        return role in self.roles


@dataclass(frozen=True, slots=True)
class PermissionDecision:
    action: DataAction
    allowed: bool
    source: str  # licence_default | version_override | default_deny
    condition: str | None = None


def can(actor: Actor | None, action: ApiAction) -> bool:
    if actor is None or not actor.is_active:
        return False
    if not actor.roles:
        return False
    granted: set[ApiAction] = set()
    for role in actor.roles:
        granted.update(ROLE_PERMISSIONS.get(role, frozenset()))
    return action in granted


def require(actor: Actor | None, action: ApiAction) -> None:
    if not can(actor, action):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message=f"action '{action}' is not permitted for this actor",
            status=403,
        )


def _implications(allowed: set[DataAction]) -> set[DataAction]:
    """redistribution implies public_download; it never implies the reverse."""
    result = set(allowed)
    if DataAction.REDISTRIBUTION in result:
        result.add(DataAction.PUBLIC_DOWNLOAD)
    return result


def licence_default_decision(
    action: DataAction, licence_defaults: dict[str, bool] | None = None
) -> PermissionDecision:
    """The licence ceiling for one action, before any version override."""
    defaults = licence_defaults or {}

    # An explicit row always wins, including an explicit denial.
    if action.value in defaults:
        allowed = bool(defaults[action.value])
        return PermissionDecision(
            action=action,
            allowed=allowed,
            source="licence_default",
            condition=None if allowed else "denied by licence register",
        )

    # Otherwise apply implications: redistribution grants public download.
    implied = _implications({DataAction(key) for key, value in defaults.items() if value})
    if action in implied:
        return PermissionDecision(
            action=action,
            allowed=True,
            source="licence_default",
            condition="implied by redistribution",
        )
    return PermissionDecision(action=action, allowed=False, source="default_deny",
                              condition="no permission row; default deny")


def resolve_data_permission(
    action: DataAction,
    *,
    version_overrides: dict[str, bool] | None = None,
    licence_defaults: dict[str, bool] | None = None,
) -> PermissionDecision:
    """Resolution order: licence ceiling, version override, deny.

    A version override may narrow a licence. It may never widen one: when the
    override allows an action the licence denies, the licence wins.
    """
    overrides = version_overrides or {}
    default = licence_default_decision(action, licence_defaults)

    if action.value in overrides:
        if not bool(overrides[action.value]):
            return PermissionDecision(
                action=action,
                allowed=False,
                source="version_override",
                condition="denied by version override",
            )
        if not default.allowed:
            return PermissionDecision(
                action=action,
                allowed=False,
                source="licence_ceiling",
                condition="a version override cannot widen the licence",
            )
        return PermissionDecision(action=action, allowed=True, source="version_override")

    return default


def effective_permissions(
    *,
    version_overrides: dict[str, bool] | None = None,
    licence_defaults: dict[str, bool] | None = None,
) -> dict[str, PermissionDecision]:
    return {
        action.value: resolve_data_permission(
            action, version_overrides=version_overrides, licence_defaults=licence_defaults
        )
        for action in DataAction
    }


def require_data_access(
    actor: Actor | None,
    action: DataAction,
    *,
    version_overrides: dict[str, bool] | None = None,
    licence_defaults: dict[str, bool] | None = None,
) -> PermissionDecision:
    """Enforce licence rules. Used by services, never by routers."""
    if actor is None or not actor.is_active:
        raise AppError(
            code=ErrorCode.UNAUTHENTICATED, message="authentication required", status=401
        )
    public_actions = {DataAction.PUBLIC_VIEW, DataAction.PUBLIC_DOWNLOAD, DataAction.REDISTRIBUTION}
    if action in public_actions and not actor.is_service:
        # Public actions are also allowed for anonymous visitors; the caller
        # decides whether an actor is required. Here we only check the licence.
        pass
    decision = resolve_data_permission(
        action, version_overrides=version_overrides, licence_defaults=licence_defaults
    )
    if not decision.allowed:
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message=f"data access denied for action '{action.value}'",
            status=403,
        )
    return decision
