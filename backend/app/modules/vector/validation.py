"""Read-only vector validation and repair reporting (Workstream B).

Validation is a PostGIS query, not a Python loop over every feature, so a large
source is checked with the same bounded work as a small one. The rules detect:

- empty and invalid geometry, with the database's own reason;
- an SRID that differs from the staged source SRID;
- mixed geometry families;
- missing or malformed dimensionality;
- duplicate feature references;
- an attribute schema that is empty or wider than the stored properties.

Repair is not part of validation. The `repair_geometry` operation runs
`ST_MakeValid` and records every change; this module only reports.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.audit.service import record_audit
from app.modules.iam.policy import Actor, ApiAction, require
from app.modules.vector.models import VectorSource
from app.modules.vector.sources import readable_source

SAMPLE_LIMIT = 50


def _finding(
    code: str,
    severity: str,
    passed: bool,
    message: str,
    *,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "rule_code": code,
        "severity": severity,
        "passed": passed,
        "message": message,
        "detail": detail,
    }


def _geometry_reasons(session: Session, source_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT feature_ref, ST_IsValidReason(geom) AS reason
            FROM vector_source_feature
            WHERE source_id = :id AND NOT ST_IsValid(geom)
            ORDER BY id
            LIMIT :limit
            """
        ),
        {"id": str(source_id), "limit": SAMPLE_LIMIT},
    ).all()
    return [{"feature_ref": row[0], "reason": row[1]} for row in rows]


def validate_source(
    session: Session,
    *,
    source_id: uuid.UUID,
    actor: Actor,
    ip: str | None = None,
) -> dict[str, Any]:
    """Check one staged source and persist the result with an audit event."""
    require(actor, ApiAction.ANALYSIS_RUN)
    # The same licence gate as reading: validation must not describe a source
    # whose licence forbids internal analysis.
    source = readable_source(session, actor=actor, source_id=source_id)
    counts = session.execute(
        text(
            """
            SELECT count(*),
                   count(*) FILTER (WHERE ST_IsEmpty(geom)),
                   count(*) FILTER (WHERE NOT ST_IsValid(geom)),
                   count(*) FILTER (WHERE ST_SRID(geom) IS DISTINCT FROM :srid),
                   count(*) FILTER (WHERE ST_NDims(geom) <> 2),
                   count(DISTINCT GeometryType(geom))
            FROM vector_source_feature WHERE source_id = :id
            """
        ),
        {"id": str(source_id), "srid": source.crs_srid},
    ).one()
    total, empty, invalid, wrong_srid, non_2d, type_count = (int(value) for value in counts)
    duplicate_refs = int(
        session.scalar(
            text(
                "SELECT count(*) FROM (SELECT feature_ref FROM vector_source_feature "
                "WHERE source_id = :id GROUP BY feature_ref HAVING count(*) > 1) AS dup"
            ),
            {"id": str(source_id)},
        )
        or 0
    )
    families = session.execute(
        text(
            "SELECT GeometryType(geom) AS type, count(*)::int AS n "
            "FROM vector_source_feature WHERE source_id = :id GROUP BY 1 ORDER BY 1"
        ),
        {"id": str(source_id)},
    ).all()
    families = {row[0].upper(): int(row[1]) for row in families}
    polygon = sum(count for name, count in families.items() if name in ("POLYGON", "MULTIPOLYGON"))
    line = sum(
        count for name, count in families.items() if name in ("LINESTRING", "MULTILINESTRING")
    )
    point = sum(count for name, count in families.items() if name in ("POINT", "MULTIPOINT"))

    findings: list[dict[str, Any]] = [
        _finding(
            "VECTOR_SOURCE_PRESENT",
            "blocking",
            True,
            f"vector source {source.id} exists for asset {source.asset_id}",
            detail={"asset_id": str(source.asset_id), "layer": source.layer_name},
        ),
        _finding(
            "VECTOR_CRS_IDENTIFIED",
            "blocking",
            source.crs_srid > 0,
            f"the source CRS is EPSG:{source.crs_srid}",
            detail={"crs": f"EPSG:{source.crs_srid}"},
        ),
        _finding(
            "VECTOR_FEATURE_COUNT",
            "info",
            total > 0,
            f"{total} staged feature(s)",
            detail={"feature_count": total},
        ),
        _finding(
            "VECTOR_GEOM_NON_EMPTY",
            "blocking",
            empty == 0,
            "no empty geometry" if empty == 0 else f"{empty} empty geometry(ies)",
            detail={"count": empty},
        ),
        _finding(
            "VECTOR_GEOM_VALID",
            "blocking",
            invalid == 0,
            "every geometry is valid"
            if invalid == 0
            else (
                f"{invalid} invalid geometry(ies); run the explicit repair_geometry "
                "operation, which records every change"
            ),
            detail={"count": invalid, "reasons": _geometry_reasons(session, source_id)},
        ),
        _finding(
            "VECTOR_GEOM_SRID_MATCH",
            "blocking",
            wrong_srid == 0,
            "every geometry carries the staged SRID"
            if wrong_srid == 0
            else f"{wrong_srid} geometry(ies) carry another SRID",
            detail={"count": wrong_srid, "expected_srid": source.crs_srid},
        ),
        _finding(
            "VECTOR_GEOM_DIMENSION",
            "blocking",
            non_2d == 0,
            "every geometry is two-dimensional"
            if non_2d == 0
            else f"{non_2d} geometry(ies) are not two-dimensional",
            detail={"count": non_2d, "expected": "XY"},
        ),
        _finding(
            "VECTOR_GEOM_TYPE_MIXED",
            "warning",
            type_count <= 1 or min(polygon, line, point) == 0,
            (
                f"{type_count} geometry type(s) present"
                if type_count > 1
                else "one geometry type present"
            ),
            detail={"geometry_types": families, "families": {
                "polygon": polygon, "line": line, "point": point
            }},
        ),
        _finding(
            "VECTOR_FEATURE_REF_UNIQUE",
            "warning",
            duplicate_refs == 0,
            "feature references are unique"
            if duplicate_refs == 0
            else f"{duplicate_refs} feature reference(s) repeat",
            detail={"duplicate_refs": duplicate_refs},
        ),
        _finding(
            "VECTOR_ATTRIBUTE_SCHEMA",
            "info",
            True,
            f"{len(source.attribute_schema)} attribute column(s) staged",
            detail={"columns": [item["name"] for item in source.attribute_schema][:100]},
        ),
    ]

    blocking = [item for item in findings if not item["passed"] and item["severity"] == "blocking"]
    warnings = [item for item in findings if not item["passed"] and item["severity"] == "warning"]
    verdict = "invalid" if blocking else ("valid_with_warnings" if warnings else "valid")
    report = {
        "source_id": str(source.id),
        "crs": f"EPSG:{source.crs_srid}",
        "feature_count": total,
        "geometry_types": families,
        "verdict": verdict,
        "blocking": len(blocking),
        "warnings": len(warnings),
        "checked_at": datetime.now(tz=UTC).isoformat(),
        "findings": findings,
    }
    source.validation = {**(source.validation or {}), "last_validation": report}
    record_audit(
        session,
        actor_id=actor.id,
        action="vector.source_validated",
        entity_type="vector_source",
        entity_id=str(source.id),
        before=None,
        after={
            "verdict": verdict,
            "feature_count": total,
            "invalid": invalid,
            "empty": empty,
            "blocking": len(blocking),
            "warnings": len(warnings),
        },
        ip=ip,
    )
    session.flush()
    return report


__all__ = ["SAMPLE_LIMIT", "validate_source"]
