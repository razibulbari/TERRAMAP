from __future__ import annotations

import pytest

from app.core.errors import AppError
from app.modules.iam.policy import (
    Actor,
    ApiAction,
    DataAction,
    ROLE_PERMISSIONS,
    can,
    effective_permissions,
    require,
    resolve_data_permission,
)


def actor(*roles: str, active: bool = True) -> Actor:
    return Actor(id="u1", email="a@b.c", roles=frozenset(roles), is_active=active)


def test_anonymous_cannot_do_anything():
    assert not can(None, ApiAction.CATALOG_READ)


def test_inactive_actor_is_denied():
    assert not can(actor("admin", active=False), ApiAction.USER_MANAGE)


def test_viewer_reads_but_does_not_publish():
    assert can(actor("viewer"), ApiAction.CATALOG_READ)
    assert not can(actor("viewer"), ApiAction.VERSION_PUBLISH)


def test_analyst_can_run_analysis_only():
    assert can(actor("analyst"), ApiAction.ANALYSIS_RUN)
    assert not can(actor("analyst"), ApiAction.PERMISSION_DECIDE)


def test_curator_can_decide_permissions_but_not_manage_users():
    assert can(actor("curator"), ApiAction.PERMISSION_DECIDE)
    assert not can(actor("curator"), ApiAction.USER_MANAGE)


def test_admin_covers_every_api_action():
    for action in ApiAction:
        assert can(actor("admin"), action), action


def test_roles_are_cumulative():
    assert can(actor("viewer", "curator"), ApiAction.VERSION_PUBLISH)


def test_require_raises_a_403_problem():
    with pytest.raises(AppError) as error:
        require(actor("viewer"), ApiAction.VERSION_PUBLISH)
    assert error.value.status == 403
    assert error.value.to_problem()["code"] == "DATA_ACCESS_DENIED"


def test_every_role_listed_in_matrix_is_known():
    assert set(ROLE_PERMISSIONS) == {"viewer", "analyst", "curator", "admin"}


def test_default_is_deny():
    decision = resolve_data_permission(DataAction.PUBLIC_VIEW)
    assert decision.allowed is False
    assert decision.source == "default_deny"


def test_licence_default_is_used_when_no_override():
    decision = resolve_data_permission(
        DataAction.INTERNAL_VIEW, licence_defaults={"internal_view": True}
    )
    assert decision.allowed is True
    assert decision.source == "licence_default"


def test_version_override_wins():
    decision = resolve_data_permission(
        DataAction.PUBLIC_VIEW,
        version_overrides={"public_view": False},
        licence_defaults={"public_view": True},
    )
    assert decision.allowed is False
    assert decision.source == "version_override"


def test_override_cannot_widen_the_licence():
    decision = resolve_data_permission(
        DataAction.PUBLIC_VIEW,
        version_overrides={"public_view": True},
        licence_defaults={"public_view": False},
    )
    assert decision.allowed is False
    assert decision.source == "licence_ceiling"


def test_override_cannot_widen_an_absent_licence_row():
    decision = resolve_data_permission(
        DataAction.PUBLIC_DOWNLOAD, version_overrides={"public_download": True}
    )
    assert decision.allowed is False
    assert decision.source == "licence_ceiling"


def test_override_applies_above_an_approving_licence():
    decision = resolve_data_permission(
        DataAction.INTERNAL_VIEW,
        version_overrides={"internal_view": True},
        licence_defaults={"internal_view": True},
    )
    assert decision.allowed is True
    assert decision.source == "version_override"


def test_redistribution_implies_public_download_only():
    decision = resolve_data_permission(
        DataAction.PUBLIC_DOWNLOAD, licence_defaults={"redistribution": True}
    )
    assert decision.allowed is True
    reverse = resolve_data_permission(
        DataAction.REDISTRIBUTION, licence_defaults={"public_download": True}
    )
    assert reverse.allowed is False


def test_internal_analysis_does_not_imply_redistribution():
    decision = resolve_data_permission(
        DataAction.REDISTRIBUTION, licence_defaults={"internal_analysis": True}
    )
    assert decision.allowed is False


def test_effective_permissions_covers_all_five_actions():
    resolved = effective_permissions(licence_defaults={"internal_view": True})
    assert set(resolved) == {action.value for action in DataAction}
    assert resolved["public_view"].allowed is False
