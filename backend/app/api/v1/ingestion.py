"""Curator-only HTTP ingestion with the synthetic-only guard.

The request body is the raw file. The route streams it to a temporary file with
a configured byte limit, requires a synthetic licence code (`SYNTH-`), and runs
the same ingestion pipeline as the CLI. It never accepts a URL, so there is no
server-side fetch and no SSRF path.

Successful runs create draft rows only. A blocked run rolls back every catalogue
write and returns INGESTION_BLOCKED.
"""

from __future__ import annotations

import os
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, status as http_status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, require_csrf
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode, ValidationError
from app.db.session import get_session
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Asset, Dataset, DatasetVersion
from app.modules.iam.policy import Actor, ApiAction, require
from app.modules.ingestion.pipeline import (
    MAX_SOURCE_BYTES,
    SUPPORTED_SUFFIXES,
    SourceDescriptor,
    run_ingestion,
)
from app.modules.temporal.models import PilotAdmission

router = APIRouter(prefix="/curation", tags=["curation"])

_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,119}$")
_TILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "/ingestions",
    status_code=http_status.HTTP_201_CREATED,
    summary="Register one synthetic file through the guarded ingestion pipeline",
    dependencies=[Depends(require_csrf)],
)
async def submit_ingestion(
    request: Request,
    filename: str = Query(min_length=1, max_length=200),
    slug: str = Query(min_length=3, max_length=120),
    title: str = Query(min_length=1, max_length=300),
    domain: str = Query(min_length=1, max_length=40),
    licence_code: str = Query(min_length=6, max_length=40),
    version_label: str = Query(default="v0.1", min_length=1, max_length=40),
    publisher: str | None = Query(default=None, max_length=200),
    description: str | None = Query(default=None, max_length=2000),
    declared_crs: str | None = Query(default=None, max_length=40),
    tile_id: str | None = Query(default=None, max_length=80),
    source_url: str | None = Query(default=None, max_length=1000),
    pilot_admission_id: uuid.UUID | None = Query(default=None),
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    require(actor, ApiAction.VERSION_WRITE)

    errors: list[dict[str, str]] = []
    if not _FILENAME.fullmatch(filename) or ".." in filename or "/" in filename or "\\" in filename:
        errors.append({"field": "filename", "message": "must be a plain filename without a path"})
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        errors.append(
            {"field": "filename", "message": f"suffix must be one of {', '.join(SUPPORTED_SUFFIXES)}"}
        )
    is_synthetic = licence_code.upper().startswith("SYNTH-")
    if not _SLUG.fullmatch(slug):
        errors.append({"field": "slug", "message": "use 3-120 lowercase letters, digits or '-'"})
    if not is_synthetic and pilot_admission_id is None:
        errors.append(
            {
                "field": "licence_code",
                "message": (
                    "only a SYNTH- licence is accepted without approval; a non-synthetic "
                    "licence needs a curator-approved pilot_admission_id"
                ),
            }
        )
    if is_synthetic and pilot_admission_id is not None:
        errors.append(
            {
                "field": "pilot_admission_id",
                "message": "pilot_admission_id applies only to a non-synthetic licence",
            }
        )
    if tile_id is not None and not _TILE_ID.fullmatch(tile_id):
        errors.append({"field": "tile_id", "message": "must be a short identifier"})
    if errors:
        raise ValidationError("ingestion metadata is invalid", errors)

    limit = min(get_settings().ingestion_upload_max_bytes, MAX_SOURCE_BYTES)
    declared_length = request.headers.get("content-length")
    if declared_length and declared_length.isdigit() and int(declared_length) > limit:
        raise AppError(
            code=ErrorCode.PAYLOAD_TOO_LARGE,
            message=f"the payload exceeds the {limit}-byte upload limit",
            status=413,
        )

    temporary_path: Path | None = None
    size = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix="terramap-ingestion-", suffix=suffix, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            async for chunk in request.stream():
                if not chunk:
                    continue
                size += len(chunk)
                if size > limit:
                    raise AppError(
                        code=ErrorCode.PAYLOAD_TOO_LARGE,
                        message=f"the payload exceeds the {limit}-byte upload limit",
                        status=413,
                    )
                temporary.write(chunk)
        if size == 0:
            raise ValidationError(
                "the request body is empty", [{"field": "body", "message": "file bytes required"}]
            )

        admission = (
            session.get(PilotAdmission, pilot_admission_id)
            if pilot_admission_id is not None
            else None
        )
        if publisher is None:
            if is_synthetic:
                publisher = "TERRAMAP synthetic fixtures"
            elif admission is not None:
                publisher = admission.provider
            else:
                publisher = "TERRAMAP pilot"
        descriptor = SourceDescriptor(
            slug=slug,
            title=title,
            domain=domain,
            filename=filename,
            local_path=temporary_path,
            licence_code=licence_code,
            declared_crs=declared_crs,
            version_label=version_label,
            publisher=publisher,
            description=description,
            synthetic=is_synthetic,
            max_bytes=limit,
            tile_id=tile_id,
            source_url=source_url,
            pilot_admission_id=pilot_admission_id,
            observation_start=admission.observation_start if admission is not None else None,
            observation_end=admission.observation_end if admission is not None else None,
            observation_precision=(
                admission.observation_precision if admission is not None else "unknown"
            ),
            source_reference=(
                f"http-upload:{filename}"
                if is_synthetic
                else f"pilot-admission:{pilot_admission_id}:{filename}"
            ),
        )
        run = run_ingestion(descriptor, session=session, dry_run=False)
        if run.status != "passed" or run.registration_result is None:
            session.rollback()
            failures = [
                {"rule_code": check.rule_code, "message": check.message}
                for check in run.checks.blocking_failures
            ]
            raise AppError(
                code=ErrorCode.INGESTION_BLOCKED,
                message="the ingestion run was blocked; no catalogue row was written",
                status=409,
                errors=failures,
            )

        result = run.registration_result
        version = session.get(DatasetVersion, result.version_id)
        asset = session.get(Asset, result.asset_ids[0]) if result.asset_ids else None
        dataset_slug = version is not None and session.get(
            Dataset, version.dataset_id
        ).slug
        record_audit(
            session,
            actor_id=actor.id,
            action="ingestion.http_submitted",
            entity_type="dataset_version",
            entity_id=str(result.version_id),
            before=None,
            after={
                "dataset": dataset_slug,
                "dataset_id": str(result.dataset_id),
                "dataset_created": result.dataset_created,
                "version": version.version_label if version else None,
                "version_id": str(result.version_id),
                "status": version.status if version else None,
                "asset_id": str(asset.id) if asset else None,
                "filename": filename,
                "sha256": run.sha256,
                "size_bytes": run.size_bytes,
                "format": run.format,
                "synthetic": is_synthetic,
                "licence_code": licence_code,
                "pilot_admission_id": str(pilot_admission_id) if pilot_admission_id else None,
                "candidate_id": (
                    str(admission.candidate_id)
                    if admission is not None and admission.candidate_id
                    else None
                ),
                "curator_decision": (
                    {
                        "status": admission.status,
                        "decided_by": str(admission.decided_by) if admission.decided_by else None,
                        "decided_at": (
                            admission.decided_at.isoformat() if admission.decided_at else None
                        ),
                        "decision_note": admission.decision_note,
                    }
                    if admission is not None
                    else None
                ),
                "qualification_status": asset.qualification_status if asset else None,
                "permissions_granted": False,
            },
            ip=_ip(request),
        )
        return {
            "status": "draft_registered",
            "synthetic": is_synthetic,
            "pilot_admission_id": str(pilot_admission_id) if pilot_admission_id else None,
            "curator_decision": (
                {
                    "status": admission.status,
                    "decided_by": str(admission.decided_by) if admission.decided_by else None,
                    "decided_at": admission.decided_at.isoformat() if admission.decided_at else None,
                    "decision_note": admission.decision_note,
                }
                if admission is not None
                else None
            ),
            "dataset_id": str(result.dataset_id),
            "dataset": dataset_slug,
            "dataset_created": result.dataset_created,
            "version_id": str(result.version_id),
            "version": version.version_label if version else version_label,
            "version_status": version.status if version else "draft",
            "asset": (
                {
                    "asset_id": str(asset.id),
                    "role": asset.role,
                    "filename": asset.filename,
                    "format": asset.format,
                    "size_bytes": asset.size_bytes,
                    "sha256": asset.sha256,
                    "crs": f"EPSG:{asset.crs_srid}" if asset.crs_srid else None,
                    "qualification_status": asset.qualification_status,
                    "source_reference": asset.source_reference,
                    "tile_id": asset.tile_id,
                }
                if asset
                else None
            ),
            "checks": run.checks.summary(),
            "permissions_granted": False,
            "note": (
                "Synthetic draft only. No permission is granted and nothing is published. "
                "The upload ran through the same integrity, spatial validation and guard "
                "checks as the local ingestion pipeline."
                if is_synthetic
                else (
                    "Approved pilot draft registered with admission and curator decision "
                    "provenance. No permission is granted and nothing is published."
                )
            ),
        }
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


__all__ = ["router"]
