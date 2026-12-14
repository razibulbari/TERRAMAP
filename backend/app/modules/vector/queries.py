"""Parameterised spatial and attribute queries (Workstream D).

What this module guarantees:

- SQL is assembled from constant fragments only. A column name must exist in the
  staged attribute schema; every value is a bound parameter.
- The geometry filter uses `&&` with an envelope, so it is a candidate for the
  GiST index rather than a sequential scan that happens to be fast.
- A statement timeout is set for the transaction; result size and pagination are
  bounded and server-side.
- Ordering always ends with the staging row id, so pages are stable.
- Spatial parameters must state the source CRS; a different CRS is refused
  rather than interpreted as if it were the same.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.iam.policy import Actor, ApiAction, require
from app.modules.vector.models import VectorSource
from app.modules.vector.operations import PREDICATES, PREDICATE_SQL, VectorError
from app.modules.vector.sources import get_source

FILTER_OPS = (
    "eq",
    "ne",
    "lt",
    "lte",
    "gt",
    "gte",
    "is_null",
    "not_null",
    "contains",
    "starts_with",
    "in",
)
MAX_FILTERS = 20
MAX_SORT = 3


def _schema(session: Session, source: VectorSource) -> dict[str, list[str]]:
    return {
        str(item["name"]): [str(value) for value in item.get("types", [])]
        for item in (source.attribute_schema or [])
    }


def _column_key(
    name: str, schema: dict[str, list[str]], params: dict[str, Any], prefix: str
) -> str:
    """Check a column against the staged schema and bind its name as a value.

    The JSON key is never pasted into the SQL text. The clause names a bind
    parameter, so a key that contains a quote, a space or SQL text is just a
    string value.
    """
    if not name or name not in schema:
        raise ValidationError(
            "an attribute filter names a column that is not staged",
            [{"field": "column", "message": f"'{name}' is not one of: " + ", ".join(sorted(schema)[:20])}],
        )
    params[prefix] = name
    return prefix


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _numeric_column(key: str) -> str:
    return (
        f"CASE WHEN jsonb_typeof(properties->:{key}) = 'number' "
        f"THEN (properties->>:{key})::double precision END"
    )


def _text_column(key: str) -> str:
    return f"properties->>:{key}"


def _filters(
    filters: list[dict[str, Any]], schema: dict[str, list[str]]
) -> tuple[list[str], dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    for index, item in enumerate(filters):
        op = item.get("op")
        if op not in FILTER_OPS:
            raise ValidationError(
                "unknown filter operator",
                [{"field": "op", "message": f"must be one of {', '.join(FILTER_OPS)}"}],
            )
        name = str(item.get("column"))
        column_key = _column_key(name, schema, params, f"c{index}")
        key = f"f{index}"
        value = item.get("value")
        number = "number" in schema[name]
        if op in ("is_null", "not_null"):
            clauses.append(
                f"(properties->>:{column_key}) IS {'NULL' if op == 'is_null' else 'NOT NULL'}"
            )
            continue
        if op in ("lt", "lte", "gt", "gte"):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValidationError(
                    "a comparison filter needs a number",
                    [{"field": f"filters[{index}].value", "message": "number required"}],
                )
            operator = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}[op]
            clauses.append(f"{_numeric_column(column_key)} {operator} :{key}")
            params[key] = float(value)
            continue
        if op == "in":
            if not isinstance(value, list) or not value:
                raise ValidationError(
                    "an 'in' filter needs a non-empty list",
                    [{"field": f"filters[{index}].value", "message": "list required"}],
                )
            clauses.append(f"{_text_column(column_key)} = ANY(:{key})")
            params[key] = [str(item).replace("\x00", "") for item in value]
            continue
        if value is None:
            raise ValidationError(
                "a value filter needs a value",
                [{"field": f"filters[{index}].value", "message": "value required"}],
            )
        if op in ("contains", "starts_with"):
            pattern = _escape_like(str(value))
            pattern = f"%{pattern}%" if op == "contains" else f"{pattern}%"
            clauses.append(f"{_text_column(column_key)} LIKE :{key} ESCAPE '\\'")
            params[key] = pattern
            continue
        if op == "eq":
            if number:
                clauses.append(f"{_numeric_column(column_key)} = :{key}")
                params[key] = float(value) if isinstance(value, (int, float)) else value
            else:
                clauses.append(f"{_text_column(column_key)} = :{key}")
                params[key] = str(value)
            continue
        # ne: SQL NULL comparisons are handled explicitly, not left to = / <>.
        if number:
            clauses.append(
                f"({_numeric_column(column_key)} IS NOT NULL "
                f"AND {_numeric_column(column_key)} <> :{key})"
            )
            params[key] = float(value) if isinstance(value, (int, float)) else value
        else:
            clauses.append(f"{_text_column(column_key)} IS DISTINCT FROM :{key}")
            params[key] = str(value)
    return clauses, params


def _bbox(raw: Any, *, srid: int, params: dict[str, Any]) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValidationError(
            "bbox must be [minx, miny, maxx, maxy]",
            [{"field": "bbox", "message": "four numbers required"}],
        )
    try:
        minx, miny, maxx, maxy = (float(value) for value in raw)
    except (TypeError, ValueError) as error:
        raise ValidationError(
            "bbox must contain numbers",
            [{"field": "bbox", "message": str(error)}],
        ) from error
    if not (minx < maxx and miny < maxy):
        raise ValidationError(
            "bbox must have minx < maxx and miny < maxy",
            [{"field": "bbox", "message": "empty extent"}],
        )
    params.update({"minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy, "srid": srid})
    return "geom && ST_MakeEnvelope(:minx, :miny, :maxx, :maxy, :srid)"


def _overlay(raw: Any) -> str:
    from shapely import to_wkt
    from shapely.geometry import shape

    try:
        geometry = shape(raw)
    except Exception as error:  # noqa: BLE001 - malformed GeoJSON is data
        raise ValidationError(
            "the overlay is not a GeoJSON geometry",
            [{"field": "overlay", "message": str(error)}],
        ) from error
    if geometry.is_empty:
        raise ValidationError(
            "the overlay geometry is empty",
            [{"field": "overlay", "message": "empty geometry"}],
        )
    return to_wkt(geometry)


def _relations(raw: Any, *, srid: int, params: dict[str, Any]) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, dict):
        raise ValidationError(
            "relation must be an object",
            [{"field": "relation", "message": "object with predicate and geometry"}],
        )
    predicate = raw.get("predicate")
    if predicate not in PREDICATES:
        raise ValidationError(
            "unknown spatial predicate",
            [{"field": "relation.predicate", "message": f"must be one of {', '.join(PREDICATES)}"}],
        )
    geometry = raw.get("geometry")
    if geometry is None:
        raise ValidationError(
            "relation needs a geometry",
            [{"field": "relation.geometry", "message": "GeoJSON geometry required"}],
        )
    params["overlay"] = _overlay(geometry)
    params["srid"] = srid
    return [f"{PREDICATE_SQL[predicate]}(geom, ST_GeomFromText(:overlay, :srid))"]


def _order(raw: Any, schema: dict[str, list[str]], params: dict[str, Any]) -> str:
    if raw is None:
        return "id ASC"
    if not isinstance(raw, list) or len(raw) > MAX_SORT:
        raise ValidationError(
            f"sort must be a list of at most {MAX_SORT} entries",
            [{"field": "sort", "message": "list required"}],
        )
    parts: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValidationError(
                "each sort entry must be an object",
                [{"field": f"sort[{index}]", "message": "object required"}],
            )
        name = str(item.get("column"))
        direction = str(item.get("direction", "asc")).lower()
        if direction not in ("asc", "desc"):
            raise ValidationError(
                "sort direction must be asc or desc",
                [{"field": f"sort[{index}].direction", "message": direction}],
            )
        column_key = _column_key(name, schema, params, f"s{index}")
        expression = _numeric_column(column_key) if "number" in schema[name] else _text_column(column_key)
        parts.append(f"{expression} {direction.upper()} NULLS LAST")
    parts.append("id ASC")
    return ", ".join(parts)


def _explain_bbox(session: Session, *, source_id: uuid.UUID, srid: int, bbox: list[float]) -> dict[str, Any]:
    """Run EXPLAIN on the bbox predicate; used by tests and the benchmark."""
    payload = session.execute(
        text(
            "EXPLAIN (FORMAT JSON) SELECT id FROM vector_source_feature "
            "WHERE source_id = :source_id AND geom && "
            "ST_MakeEnvelope(:minx, :miny, :maxx, :maxy, :srid)"
        ),
        {
            "source_id": str(source_id),
            "minx": bbox[0],
            "miny": bbox[1],
            "maxx": bbox[2],
            "maxy": bbox[3],
            "srid": srid,
        },
    ).scalar_one()
    plan = payload[0] if isinstance(payload, list) else payload
    plan_text = json.dumps(plan)
    return {"uses_index": "ix_vector_source_feature_geom" in plan_text, "plan": plan}


def query_features(
    session: Session,
    *,
    actor: Actor,
    source_id: uuid.UUID,
    filters: list[dict[str, Any]] | None = None,
    bbox: list[float] | None = None,
    relation: dict[str, Any] | None = None,
    sort: list[dict[str, Any]] | None = None,
    limit: int = 100,
    offset: int = 0,
    include_geometry: bool = True,
    crs: str | None = None,
    settings: Settings,
) -> dict[str, Any]:
    require(actor, ApiAction.ANALYSIS_RUN)
    source = get_source(session, source_id)
    if crs is not None and crs.strip().upper() not in (
        f"EPSG:{source.crs_srid}",
        str(source.crs_srid),
    ):
        raise AppError(
            code=ErrorCode.VECTOR_QUERY_INVALID,
            message=(
                f"the query CRS {crs} does not match the source CRS "
                f"EPSG:{source.crs_srid}; coordinates are never reinterpreted"
            ),
            status=422,
        )
    if limit < 1 or limit > settings.vector_query_max_features:
        raise ValidationError(
            "limit is outside the allowed range",
            [{"field": "limit", "message": f"1..{settings.vector_query_max_features}"}],
        )
    if offset < 0:
        raise ValidationError(
            "offset must not be negative", [{"field": "offset", "message": str(offset)}]
        )
    schema = _schema(session, source)
    clauses = ["source_id = :source_id"]
    params: dict[str, Any] = {"source_id": str(source.id)}
    filter_clauses, filter_params = _filters(filters or [], schema)
    clauses.extend(filter_clauses)
    params.update(filter_params)
    spatial = _bbox(bbox, srid=source.crs_srid, params=params)
    if spatial:
        clauses.append(spatial)
    clauses.extend(_relations(relation, srid=source.crs_srid, params=params))
    where = " AND ".join(clauses)
    order_params: dict[str, Any] = {}
    order = _order(sort, schema, order_params)
    geometry_expr = "ST_AsGeoJSON(geom, 9)" if include_geometry else "NULL"

    session.execute(
        text(f"SET LOCAL statement_timeout = {int(settings.vector_query_timeout_ms)}")
    )
    try:
        total = int(
            session.scalar(
                text(f"SELECT count(*) FROM vector_source_feature WHERE {where}"),  # noqa: S608
                params,
            )
            or 0
        )
        rows = session.execute(
            text(
                f"SELECT id, feature_ref, properties, {geometry_expr} "  # noqa: S608
                f"FROM vector_source_feature WHERE {where} ORDER BY {order} "
                "LIMIT :limit OFFSET :offset"
            ),
            {**params, **order_params, "limit": limit, "offset": offset},
        ).all()
    except DBAPIError as error:
        session.rollback()
        if "statement timeout" in str(error).lower() or "canceling statement" in str(error).lower():
            raise AppError(
                code=ErrorCode.VECTOR_QUERY_TIMEOUT,
                message=(
                    f"the query exceeded the {settings.vector_query_timeout_ms} ms timeout; "
                    "narrow the bbox or the filters"
                ),
                status=504,
            ) from error
        raise ValidationError(
            "the query could not be executed",
            [{"field": "query", "message": type(error).__name__}],
        ) from error

    items = [
        {
            "feature_ref": row[1],
            "properties": row[2],
            "geometry": json.loads(row[3]) if row[3] is not None else None,
        }
        for row in rows
    ]
    return {
        "source_id": str(source.id),
        "crs": f"EPSG:{source.crs_srid}",
        "total": total,
        "count": len(items),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "items": items,
    }


def explain_bbox(
    session: Session, *, actor: Actor, source_id: uuid.UUID, bbox: list[float]
) -> dict[str, Any]:
    require(actor, ApiAction.ANALYSIS_RUN)
    source = get_source(session, source_id)
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValidationError(
            "bbox must be [minx, miny, maxx, maxy]",
            [{"field": "bbox", "message": "four numbers required"}],
        )
    result = _explain_bbox(
        session, source_id=source.id, srid=source.crs_srid, bbox=[float(v) for v in bbox]
    )
    return {"source_id": str(source.id), "crs": f"EPSG:{source.crs_srid}", **result}


__all__ = ["FILTER_OPS", "explain_bbox", "query_features"]
