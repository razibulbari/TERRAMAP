"""Spatial joins with explicit predicates (Workstream E).

Semantics are part of the contract:

- `intersects`: the target feature intersects the source feature; many-to-many.
- `within`: the target feature lies within the source feature; many-to-many.
- `nearest`: exactly one target feature per source feature, the one with the
  smallest distance, ties broken by the target staging id.

An optional attribute match adds equality predicates on named columns. Results
are ordered by (source id, target id), so the same query returns the same rows
in the same order. Both sources must share one CRS; a mismatch is refused rather
than transformed.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.iam.policy import Actor, ApiAction, require
from app.modules.vector.measurement import geometry_column_sql, measurement_plan
from app.modules.vector.sources import get_source

JOIN_PREDICATES = ("intersects", "within", "nearest")
MAX_ATTRIBUTE_MATCHES = 3


def _attribute_match(
    raw: Any,
    *,
    left_schema: dict[str, list[str]],
    right_schema: dict[str, list[str]],
) -> tuple[list[str], dict[str, str]]:
    if raw is None:
        return [], {}
    if not isinstance(raw, list) or len(raw) > MAX_ATTRIBUTE_MATCHES:
        raise ValidationError(
            f"attribute_match must be a list of at most {MAX_ATTRIBUTE_MATCHES} entries",
            [{"field": "attribute_match", "message": "list required"}],
        )
    clauses: list[str] = []
    params: dict[str, str] = {}
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValidationError(
                "each attribute_match entry must be an object",
                [{"field": f"attribute_match[{index}]", "message": "object required"}],
            )
        left = str(item.get("left"))
        right = str(item.get("right"))
        if left not in left_schema:
            raise ValidationError(
                "the left column is not staged",
                [{"field": f"attribute_match[{index}].left", "message": left}],
            )
        if right not in right_schema:
            raise ValidationError(
                "the right column is not staged",
                [{"field": f"attribute_match[{index}].right", "message": right}],
            )
        left_key = f"a{index}left"
        right_key = f"a{index}right"
        # Column names are bound values. A name that contains a quote, a space
        # or SQL text stays a string; it is never part of the SQL text.
        clauses.append(
            f"(s.properties->>:{left_key} IS NOT NULL "
            f"AND s.properties->>:{left_key} = t.properties->>:{right_key})"
        )
        params[left_key] = left
        params[right_key] = right
    return clauses, params


def _schemas(source, target) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    def build(item) -> dict[str, list[str]]:
        return {
            str(entry["name"]): [str(value) for value in entry.get("types", [])]
            for entry in (item.attribute_schema or [])
        }

    return build(source), build(target)


def run_join(
    session: Session,
    *,
    actor: Actor,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    predicate: str,
    attribute_match: list[dict[str, Any]] | None = None,
    limit: int = 100,
    offset: int = 0,
    settings: Settings,
) -> dict[str, Any]:
    require(actor, ApiAction.ANALYSIS_RUN)
    if predicate not in JOIN_PREDICATES:
        raise ValidationError(
            "unknown join predicate",
            [{"field": "predicate", "message": f"must be one of {', '.join(JOIN_PREDICATES)}"}],
        )
    if source_id == target_id and predicate == "nearest":
        raise ValidationError(
            "a nearest join of a source with itself is not defined",
            [{"field": "target_id", "message": "choose another source"}],
        )
    if limit < 1 or limit > settings.vector_join_max_pairs:
        raise ValidationError(
            "limit is outside the allowed range",
            [{"field": "limit", "message": f"1..{settings.vector_join_max_pairs}"}],
        )
    if offset < 0:
        raise ValidationError(
            "offset must not be negative", [{"field": "offset", "message": str(offset)}]
        )
    source = get_source(session, source_id)
    target = get_source(session, target_id)
    if source.crs_srid != target.crs_srid:
        raise AppError(
            code=ErrorCode.VECTOR_JOIN_INVALID,
            message=(
                f"the sources are in different CRS values (EPSG:{source.crs_srid} and "
                f"EPSG:{target.crs_srid}); a join never reprojects silently"
            ),
            status=422,
        )
    plan = measurement_plan(source.crs_srid)
    left_schema, right_schema = _schemas(source, target)
    attribute_clauses, attribute_params = _attribute_match(
        attribute_match, left_schema=left_schema, right_schema=right_schema
    )

    params: dict[str, Any] = {
        "source_id": str(source.id),
        "target_id": str(target.id),
        "limit": limit,
        "offset": offset,
    }
    params.update(attribute_params)
    distance = (
        f"ST_Distance({geometry_column_sql(plan, 's.geom')}, "
        f"{geometry_column_sql(plan, 't.geom')})"
    )
    session.execute(
        text(f"SET LOCAL statement_timeout = {int(settings.vector_query_timeout_ms)}")
    )
    candidate_pairs: int | None = None
    try:
        if predicate != "nearest":
            # Count the candidate pairs before the exact predicate runs. A join
            # that would examine more pairs than the configured budget is
            # refused with a named limit instead of a timeout.
            candidate_pairs = int(
                session.scalar(
                    text(
                        "SELECT count(*) FROM vector_source_feature s "
                        "JOIN vector_source_feature t "
                        "ON t.source_id = :target_id AND t.geom && s.geom "
                        "WHERE s.source_id = :source_id"
                    ),
                    {"source_id": str(source.id), "target_id": str(target.id)},
                )
                or 0
            )
            if candidate_pairs > settings.vector_join_max_candidates:
                raise AppError(
                    code="VECTOR_JOIN_CANDIDATE_LIMIT",
                    message=(
                        f"the join would examine {candidate_pairs} candidate pairs, above "
                        f"the {settings.vector_join_max_candidates} pair limit; narrow a "
                        "source with an attribute match or a smaller target"
                    ),
                    status=422,
                    errors=[
                        {
                            "field": "candidate_pairs",
                            "message": f"limit {settings.vector_join_max_candidates}",
                        }
                    ],
                )
        if predicate == "nearest":
            lateral_predicate = " AND ".join(["TRUE", *attribute_clauses])
            sql = text(
                f"""
                SELECT s.feature_ref, n.feature_ref, n.distance
                FROM vector_source_feature s
                CROSS JOIN LATERAL (
                    SELECT t.feature_ref AS feature_ref, {distance} AS distance
                    FROM vector_source_feature t
                    WHERE t.source_id = :target_id AND {lateral_predicate}
                    ORDER BY {distance}, t.id
                    LIMIT 1
                ) AS n
                WHERE s.source_id = :source_id
                ORDER BY s.id
                LIMIT :limit OFFSET :offset
                """
            )
            total = int(
                session.scalar(
                    text(
                        "SELECT count(*) FROM vector_source_feature WHERE source_id = :source_id"
                    ),
                    {"source_id": str(source.id)},
                )
                or 0
            )
        else:
            spatial = "ST_Intersects(t.geom, s.geom)" if predicate == "intersects" else "ST_Within(t.geom, s.geom)"
            # The bounding-box test is a prefilter only: it lets the GiST index
            # drop pairs before the exact predicate runs. ST_Within implies a
            # contained box, so the candidate set is a superset of the exact
            # answer and the exact predicate below still decides every row.
            where = " AND ".join(["t.geom && s.geom", spatial, *attribute_clauses])
            sql = text(
                f"""
                SELECT s.feature_ref, t.feature_ref
                FROM vector_source_feature s
                JOIN vector_source_feature t
                  ON t.source_id = :target_id AND {where}
                WHERE s.source_id = :source_id
                ORDER BY s.id, t.id
                LIMIT :limit OFFSET :offset
                """
            )
            total = int(
                session.scalar(
                    text(
                        f"SELECT count(*) FROM vector_source_feature s "
                        f"JOIN vector_source_feature t "
                        f"ON t.source_id = :target_id AND {where} "
                        f"WHERE s.source_id = :source_id"
                    ),
                    params,
                )
                or 0
            )
        rows = session.execute(sql, params).all()
    except DBAPIError as error:
        session.rollback()
        if "canceling statement" in str(error).lower() or "statement timeout" in str(error).lower():
            raise AppError(
                code=ErrorCode.VECTOR_QUERY_TIMEOUT,
                message=(
                    f"the join exceeded the {settings.vector_query_timeout_ms} ms query "
                    "timeout (a time limit, not a row limit); the database work was "
                    "cancelled. Narrow the sources or the attribute match"
                ),
                status=504,
            ) from error
        raise ValidationError(
            "the join could not be executed",
            [{"field": "join", "message": type(error).__name__}],
        ) from error

    pairs = [
        {
            "source_ref": row[0],
            "target_ref": row[1],
            **({"distance": float(row[2])} if predicate == "nearest" else {}),
        }
        for row in rows
    ]
    return {
        "source_id": str(source.id),
        "target_id": str(target.id),
        "predicate": predicate,
        "attribute_match": attribute_match or [],
        "crs": f"EPSG:{source.crs_srid}",
        "units": plan.linear_unit,
        "total": total,
        "candidate_pairs": candidate_pairs,
        "count": len(pairs),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(pairs) < total,
        "pairs": pairs,
        "provenance": {
            "source_sha256": source.source_sha256,
            "target_sha256": target.source_sha256,
            "measurement_mode": plan.mode,
        },
    }


__all__ = ["JOIN_PREDICATES", "run_join"]
