"""Catalogue read service with licence enforcement.

Rules (ADR-008):
- Default deny. An absent permission row means "not allowed".
- Only published versions are visible through the read API.
- A dataset the caller may not see returns 404, not 403, so existence does
  not leak.
- Listing filters in SQL so pagination counts are correct.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, and_, exists, false, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.catalog.attribution import build_attribution
from app.modules.catalog.models import (
    ASSET_ROLES,
    DATASET_DOMAINS,
    VERSION_STATUSES,
    Asset,
    Dataset,
    DatasetRegion,
    DatasetVersion,
    VersionPermission,
)
from app.modules.catalog.schemas import (
    AssetOut,
    AttributionOut,
    AvailabilityOut,
    DatasetDetailOut,
    DatasetListOut,
    DatasetSummaryOut,
    LicenseOut,
    PermissionDecisionOut,
    PermissionSetOut,
    PublisherOut,
    VersionListOut,
    VersionOut,
)
from app.modules.iam.policy import Actor, DataAction, effective_permissions
from app.modules.reference.models import License, LicensePermission, Publisher

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

ACCESS_ROUTES = ("open", "registration", "request", "paid", "view_only")


@dataclass(frozen=True, slots=True)
class DatasetQuery:
    domain: str | None = None
    region_id: uuid.UUID | None = None
    status: str | None = "active"
    access_route: str | None = None
    legacy_code: str | None = None
    format: str | None = None
    q: str | None = None
    limit: int = DEFAULT_LIMIT
    cursor: str | None = None


def read_action(actor: Actor | None) -> DataAction:
    """Authenticated internal users read with internal_view; visitors public_view."""
    return DataAction.INTERNAL_VIEW if actor is not None else DataAction.PUBLIC_VIEW


def _permission_subquery(action: DataAction):
    """Effective permission for one action, for a correlated dataset_version row."""
    override = (
        select(VersionPermission.allowed)
        .where(
            VersionPermission.dataset_version_id == DatasetVersion.id,
            VersionPermission.action == action.value,
        )
        .limit(1)
        .scalar_subquery()
    )
    default = (
        select(LicensePermission.allowed)
        .where(
            LicensePermission.license_id == Dataset.license_id,
            LicensePermission.action == action.value,
        )
        .limit(1)
        .correlate(Dataset)
        .scalar_subquery()
    )
    return func.coalesce(override, default, false())


def _visibility_clause(action: DataAction):
    """Dataset is visible when at least one published version allows the action."""
    published = aliased(DatasetVersion)
    override = (
        select(VersionPermission.allowed)
        .where(
            VersionPermission.dataset_version_id == published.id,
            VersionPermission.action == action.value,
        )
        .limit(1)
        .correlate(published)
        .scalar_subquery()
    )
    default = (
        select(LicensePermission.allowed)
        .where(
            LicensePermission.license_id == Dataset.license_id,
            LicensePermission.action == action.value,
        )
        .limit(1)
        .correlate(Dataset)
        .scalar_subquery()
    )
    # The licence is a ceiling: an override may narrow it, never widen it.
    effective = and_(func.coalesce(default, false()), func.coalesce(override, true()))
    return exists(
        select(1).where(
            published.dataset_id == Dataset.id,
            published.status == "published",
            effective.is_(True),
        )
    )


def visible_dataset_clause(action: DataAction):
    """Public wrapper over the licence gate, for other read modules.

    `mapping` reuses it so a map layer cannot be discovered for a dataset the
    catalogue hides.
    """
    return _visibility_clause(action)


def _version_permission_allows(version: DatasetVersion, dataset: Dataset, action: DataAction):
    """SQL condition: effective permission for this version for an action."""
    override = (
        select(VersionPermission.allowed)
        .where(
            VersionPermission.dataset_version_id == version.id,
            VersionPermission.action == action.value,
        )
        .limit(1)
        .scalar_subquery()
    )
    default = (
        select(LicensePermission.allowed)
        .where(
            LicensePermission.license_id == dataset.license_id,
            LicensePermission.action == action.value,
        )
        .limit(1)
        .correlate(dataset)
        .scalar_subquery()
    )
    return and_(func.coalesce(default, false()), func.coalesce(override, true())).is_(True)


def version_visible(
    session: Session, version: DatasetVersion, actor: Actor | None
) -> bool:
    """A published version is visible only when the caller's action is allowed."""
    if version.status != "published":
        return False
    dataset = session.get(Dataset, version.dataset_id)
    if dataset is None or dataset.deleted_at is not None:
        return False
    action = read_action(actor)
    overrides = {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version.id
            )
        ).all()
    }
    defaults = {
        row.action: row.allowed
        for row in session.scalars(
            select(LicensePermission).where(
                LicensePermission.license_id == dataset.license_id
            )
        ).all()
    } if dataset.license_id else {}
    resolved = effective_permissions(version_overrides=overrides, licence_defaults=defaults)
    return resolved[action.value].allowed


def latest_published_version(
    session: Session, dataset_id: uuid.UUID, action: DataAction | None = None
) -> DatasetVersion | None:
    stmt = select(DatasetVersion).where(
        DatasetVersion.dataset_id == dataset_id,
        DatasetVersion.status == "published",
    )
    if action is not None:
        dataset = session.get(Dataset, dataset_id)
        if dataset is None or dataset.deleted_at is not None:
            return None
        stmt = stmt.join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(
            _version_permission_allows(DatasetVersion, Dataset, action)
        )
    return session.scalars(
        stmt.order_by(
            DatasetVersion.publication_date.desc().nulls_last(),
            DatasetVersion.created_at.desc(),
        ).limit(1)
    ).first()


def _published_versions_query(
    session: Session, dataset: Dataset, action: DataAction
):
    return (
        select(DatasetVersion)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.status == "published",
            _version_permission_allows(DatasetVersion, Dataset, action),
        )
        .order_by(DatasetVersion.publication_date.desc().nulls_last())
    )


def _version_out(version: DatasetVersion) -> VersionOut:
    return VersionOut(
        label=version.version_label,
        status=version.status,
        observation_start=version.observation_start,
        observation_end=version.observation_end,
        observation_precision=version.observation_precision,
        publication_date=version.publication_date,
        publication_precision=version.publication_precision,
        crs=f"EPSG:{version.crs_srid}" if version.crs_srid else None,
        vertical_datum=version.vertical_datum,
        resolution_text=version.resolution_text,
        native_resolution_m=float(version.native_resolution_m)
        if version.native_resolution_m is not None
        else None,
        access_route=version.access_route,
        delta_terrain_caution=version.delta_terrain_caution,
        quality_summary=version.quality_summary,
        source_url=version.source_url,
    )


def _license_out(session: Session, license_id: uuid.UUID | None) -> LicenseOut | None:
    if license_id is None:
        return None
    license_row = session.get(License, license_id)
    if license_row is None:
        return None
    return LicenseOut(
        code=license_row.code,
        name=license_row.name,
        url=license_row.url,
        attribution_required=license_row.attribution_required,
        review_status=license_row.review_status,
    )


def _publisher_out(session: Session, publisher_id: uuid.UUID | None) -> PublisherOut | None:
    if publisher_id is None:
        return None
    publisher = session.get(Publisher, publisher_id)
    if publisher is None:
        return None
    return PublisherOut(name=publisher.name, acronym=publisher.acronym, url=publisher.url)


def _effective_for(session: Session, dataset: Dataset, version: DatasetVersion):
    overrides = {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version.id
            )
        ).all()
    }
    defaults = (
        {
            row.action: row.allowed
            for row in session.scalars(
                select(LicensePermission).where(
                    LicensePermission.license_id == dataset.license_id
                )
            ).all()
        }
        if dataset.license_id
        else {}
    )
    return effective_permissions(version_overrides=overrides, licence_defaults=defaults)


def _availability(resolved: dict[str, Any]) -> AvailabilityOut:
    download = resolved[DataAction.PUBLIC_DOWNLOAD.value]
    reason = None
    if not download.allowed:
        reason = download.condition or download.source
    return AvailabilityOut(
        viewable=True,
        public=bool(resolved[DataAction.PUBLIC_VIEW.value].allowed),
        analyzable=bool(resolved[DataAction.INTERNAL_ANALYSIS.value].allowed),
        downloadable=bool(download.allowed),
        redistributable=bool(resolved[DataAction.REDISTRIBUTION.value].allowed),
        download_reason=reason,
        note=(
            "Download availability is a separate licence permission from viewing "
            "or analysis; the access route label does not grant download rights."
        ),
    )


def _summary(session: Session, dataset: Dataset, version: DatasetVersion | None) -> DatasetSummaryOut:
    attribution = build_attribution(session, dataset, version)
    availability = None
    if version is not None:
        availability = _availability(_effective_for(session, dataset, version))
    return DatasetSummaryOut(
        slug=dataset.slug,
        title=dataset.title,
        domain=dataset.domain,
        legacy_code=dataset.legacy_code,
        publisher=_publisher_out(session, dataset.publisher_id),
        license=_license_out(session, dataset.license_id),
        current_version=version.version_label if version else None,
        access_route=version.access_route if version else None,
        updated_at=dataset.updated_at,
        availability=availability,
        attribution=AttributionOut(**attribution),
    )


def list_datasets(session: Session, query: DatasetQuery, actor: Actor | None) -> DatasetListOut:
    limit = max(1, min(query.limit, MAX_LIMIT))
    if query.domain is not None and query.domain not in DATASET_DOMAINS:
        raise ValidationError(
            "unknown domain",
            [{"field": "domain", "message": f"must be one of {', '.join(DATASET_DOMAINS)}"}],
        )
    if query.status is not None and query.status not in ("active", "deprecated", "deleted"):
        raise ValidationError("unknown status", [{"field": "status", "message": "invalid status"}])
    if query.access_route is not None and query.access_route not in ACCESS_ROUTES:
        raise ValidationError(
            "unknown access route",
            [{"field": "access_route", "message": f"must be one of {', '.join(ACCESS_ROUTES)}"}],
        )

    cursor = decode_cursor(query.cursor)
    action = read_action(actor)

    def filtered(stmt: Select) -> Select:
        stmt = stmt.where(Dataset.deleted_at.is_(None), _visibility_clause(action))
        if query.domain:
            stmt = stmt.where(Dataset.domain == query.domain)
        if query.legacy_code:
            stmt = stmt.where(Dataset.legacy_code == query.legacy_code)
        if query.region_id:
            stmt = stmt.where(
                exists(
                    select(1).where(
                        DatasetRegion.dataset_id == Dataset.id,
                        DatasetRegion.region_id == query.region_id,
                    )
                )
            )
        if query.format:
            stmt = stmt.where(
                exists(
                    select(1)
                    .select_from(DatasetVersion)
                    .join(Asset, Asset.dataset_version_id == DatasetVersion.id)
                    .where(
                        DatasetVersion.dataset_id == Dataset.id,
                        DatasetVersion.status == "published",
                        func.lower(Asset.format) == query.format.lower(),
                    )
                )
            )
        if query.q:
            pattern = f"%{query.q.strip()}%"
            stmt = stmt.where(
                or_(Dataset.title.ilike(pattern), Dataset.slug.ilike(pattern))
            )
        return stmt

    stmt = filtered(select(Dataset))
    total = session.scalar(filtered(select(func.count()).select_from(Dataset)))

    if cursor:
        last_title = cursor.get("title")
        last_id = cursor.get("id")
        if not isinstance(last_title, str) or not isinstance(last_id, str):
            raise ValidationError("cursor is not valid")
        stmt = stmt.where(
            or_(
                Dataset.title > last_title,
                (Dataset.title == last_title) & (Dataset.id > uuid.UUID(last_id)),
            )
        )

    stmt = stmt.order_by(Dataset.title, Dataset.id).limit(limit + 1)
    rows = list(session.scalars(stmt).all())

    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor({"title": rows[-1].title, "id": str(rows[-1].id)})

    items: list[DatasetSummaryOut] = []
    for dataset in rows:
        items.append(_summary(session, dataset, latest_published_version(session, dataset.id, action)))

    return DatasetListOut(items=items, next_cursor=next_cursor, total_estimate=total)


def _load_visible_dataset(session: Session, slug: str, actor: Actor | None) -> Dataset:
    action = read_action(actor)
    dataset = session.scalars(
        select(Dataset).where(
            Dataset.slug == slug, Dataset.deleted_at.is_(None), _visibility_clause(action)
        )
    ).first()
    if dataset is None:
        # 404 whether it is missing or forbidden: no existence leak.
        raise NotFoundError("dataset not found")
    return dataset


def get_dataset(session: Session, slug: str, actor: Actor | None) -> DatasetDetailOut:
    dataset = _load_visible_dataset(session, slug, actor)
    action = read_action(actor)
    version = latest_published_version(session, dataset.id, action)
    versions = list(session.scalars(_published_versions_query(session, dataset, action)).all())
    regions = list(
        session.scalars(
            select(DatasetRegion.region_id).where(DatasetRegion.dataset_id == dataset.id)
        ).all()
    )
    base = _summary(session, dataset, version)
    return DatasetDetailOut(
        **base.model_dump(),
        description=dataset.description,
        status=dataset.status,
        versions=[_version_out(item) for item in versions],
        regions=[str(item) for item in regions],
    )


def list_versions(session: Session, slug: str, actor: Actor | None) -> VersionListOut:
    dataset = _load_visible_dataset(session, slug, actor)
    action = read_action(actor)
    rows = list(session.scalars(_published_versions_query(session, dataset, action)).all())
    return VersionListOut(
        items=[_version_out(row) for row in rows], next_cursor=None, total_estimate=len(rows)
    )


def get_version(session: Session, slug: str, label: str, actor: Actor | None) -> VersionOut:
    dataset = _load_visible_dataset(session, slug, actor)
    action = read_action(actor)
    version = session.scalars(
        _published_versions_query(session, dataset, action).where(
            DatasetVersion.version_label == label
        )
    ).first()
    if version is None:
        raise NotFoundError("version not found")
    return _version_out(version)


def list_assets(session: Session, slug: str, label: str, actor: Actor | None) -> list[AssetOut]:
    dataset = _load_visible_dataset(session, slug, actor)
    action = read_action(actor)
    version = session.scalars(
        _published_versions_query(session, dataset, action).where(
            DatasetVersion.version_label == label
        )
    ).first()
    if version is None:
        raise NotFoundError("version not found")
    rows = list(
        session.scalars(select(Asset).where(Asset.dataset_version_id == version.id)).all()
    )
    return [
        AssetOut(
            id=item.id,
            role=item.role,
            filename=item.filename,
            format=item.format,
            size_bytes=item.size_bytes,
            sha256=item.sha256,
            crs=f"EPSG:{item.crs_srid}" if item.crs_srid else None,
            tile_id=item.tile_id,
            qualification_status=item.qualification_status,
        )
        for item in rows
        if item.role in ASSET_ROLES
    ]


def get_permissions(
    session: Session, slug: str, label: str, actor: Actor | None
) -> PermissionSetOut:
    """Effective permissions. Requires internal_view; never public."""
    if actor is None:
        raise AppError(
            code=ErrorCode.UNAUTHENTICATED, message="authentication required", status=401
        )

    dataset = session.scalars(
        select(Dataset).where(Dataset.slug == slug, Dataset.deleted_at.is_(None))
    ).first()
    if dataset is None:
        raise NotFoundError("dataset not found")

    version = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id, DatasetVersion.version_label == label
        )
    ).first()
    if version is None:
        raise NotFoundError("version not found")

    overrides = {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(VersionPermission.dataset_version_id == version.id)
        ).all()
    }
    defaults = {}
    if dataset.license_id is not None:
        defaults = {
            row.action: row.allowed
            for row in session.scalars(
                select(LicensePermission).where(
                    LicensePermission.license_id == dataset.license_id
                )
            ).all()
        }

    resolved = effective_permissions(version_overrides=overrides, licence_defaults=defaults)

    decision = DataAction.INTERNAL_VIEW.value
    if not resolved[decision].allowed:
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="access denied for action 'internal_view'",
            status=403,
        )

    return PermissionSetOut(
        dataset=dataset.slug,
        version=version.version_label,
        status=version.status,
        **{
            action: PermissionDecisionOut(
                allowed=value.allowed, source=value.source, condition=value.condition
            )
            for action, value in resolved.items()
        },
    )
