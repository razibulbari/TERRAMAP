"""Mission 016 query-plan analysis: the 100 000-feature join.

This script reproduces the Mission 015 join timeout on the staged synthetic
sources, captures the real plan, and measures the candidate optimisations. It
writes `docs/quality/mission-016-plans.json` and prints a short summary.

Run (local environment, live PostgreSQL + PostGIS):
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission016_plan_analysis
"""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.vector import service  # noqa: E402
from app.modules.vector.schemas import VectorJoinIn  # noqa: E402

REPORT = Path(__file__).resolve().parents[2] / "docs" / "quality" / "mission-016-plans.json"
ACTOR = Actor(
    id="00000000-0000-0000-0000-000000000000",
    email="plan-analysis@terramap.local",
    roles=frozenset({"curator"}),
)


def _nodes(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if "Node Type" in node:
            keep = (
                "Node Type",
                "Relation Name",
                "Index Name",
                "Index Cond",
                "Filter",
                "Join Type",
                "Plan Rows",
                "Plan Width",
                "Actual Rows",
                "Actual Loops",
                "Actual Total Time",
                "Rows Removed by Filter",
                "Sort Method",
                "Sort Key",
                "Sort Space Used",
                "Workers Planned",
                "Workers Launched",
                "Heap Fetches",
            )
            out.append({key: node[key] for key in keep if key in node})
        for value in node.values():
            _nodes(value, out)
    elif isinstance(node, list):
        for value in node:
            _nodes(value, out)


def _explain(session, sql: str, params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    payload = session.execute(
        text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql), params
    ).scalar_one()
    wall = round((time.perf_counter() - started) * 1000.0, 2)
    plan = payload[0] if isinstance(payload, list) else payload
    nodes: list[dict[str, Any]] = []
    _nodes(plan["Plan"], nodes)
    return {
        "sql": " ".join(sql.split()),
        "wall_ms": wall,
        "planning_ms": plan.get("Planning Time"),
        "execution_ms": plan.get("Execution Time"),
        "nodes": nodes,
        "seq_scan": any(
            node["Node Type"] == "Seq Scan" and node.get("Relation Name") == "vector_source_feature"
            for node in nodes
        ),
        "gist_index": any(node.get("Index Name") == "ix_vector_source_feature_geom" for node in nodes),
    }


def _timed(fn) -> tuple[dict[str, Any] | None, float, str | None]:
    started = time.perf_counter()
    try:
        value = fn()
    except Exception as error:  # noqa: BLE001 - a refusal is a measurement
        return None, round((time.perf_counter() - started) * 1000.0, 2), f"{type(error).__name__}: {error}"
    return value, round((time.perf_counter() - started) * 1000.0, 2), None


def main() -> int:
    settings = get_settings()
    session = get_session_factory()()
    report: dict[str, Any] = {
        "mission": "016",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": __import__("os").cpu_count(),
        },
        "config": {
            "vector_query_timeout_ms": settings.vector_query_timeout_ms,
            "vector_join_max_pairs": settings.vector_join_max_pairs,
        },
        "database": {},
        "sources": {},
        "plans": {},
        "service": {},
    }
    versions = session.execute(text("SELECT version(), postgis_full_version()")).one()
    report["database"] = {
        "postgresql": versions[0],
        "postgis": versions[1],
        "settings": dict(
            session.execute(
                text(
                    "SELECT name, setting FROM pg_settings WHERE name IN"
                    " ('work_mem','maintenance_work_mem','shared_buffers','max_parallel_workers_per_gather')"
                )
            ).all()
        ),
    }

    big = session.execute(
        text(
            "SELECT id, feature_count FROM vector_source WHERE feature_count = 100000 ORDER BY created_at LIMIT 1"
        )
    ).one_or_none()
    zones = session.execute(
        text(
            "SELECT id, feature_count FROM vector_source WHERE feature_count BETWEEN 10 AND 40"
            " ORDER BY feature_count DESC LIMIT 1"
        )
    ).one_or_none()
    if big is None or zones is None:
        raise SystemExit("the 100 000-feature source and a small polygon source are required")
    source_id, target_id = str(big[0]), str(zones[0])
    report["sources"] = {
        "points": {"id": source_id, "features": int(big[1])},
        "polygons": {"id": target_id, "features": int(zones[1])},
    }

    # Statistics are part of the diagnosis: stale statistics produced a poor
    # estimate in Mission 015. Measure before and after ANALYZE.
    stats = session.execute(
        text(
            "SELECT relname, n_live_tup, last_analyze, last_autoanalyze FROM pg_stat_user_tables"
            " WHERE relname = 'vector_source_feature'"
        )
    ).one()
    report["statistics_before_analyze"] = {
        "live_tuples": int(stats[1]),
        "last_analyze": str(stats[2]),
        "last_autoanalyze": str(stats[3]),
    }

    session.execute(text("SET statement_timeout = '120s'"))
    count_sql = (
        "SELECT count(*) FROM vector_source_feature s JOIN vector_source_feature t"
        " ON t.source_id = :target AND ST_Intersects(t.geom, s.geom)"
        " WHERE s.source_id = :source"
    )
    count_bbox_sql = (
        "SELECT count(*) FROM vector_source_feature s JOIN vector_source_feature t"
        " ON t.source_id = :target AND t.geom && s.geom AND ST_Intersects(t.geom, s.geom)"
        " WHERE s.source_id = :source"
    )
    page_sql = (
        "SELECT s.feature_ref, t.feature_ref FROM vector_source_feature s"
        " JOIN vector_source_feature t"
        " ON t.source_id = :target AND ST_Intersects(t.geom, s.geom)"
        " WHERE s.source_id = :source ORDER BY s.id, t.id LIMIT 100 OFFSET 0"
    )
    keyset_sql = (
        "SELECT s.feature_ref, t.feature_ref FROM vector_source_feature s"
        " JOIN vector_source_feature t"
        " ON t.source_id = :target AND t.geom && s.geom AND ST_Intersects(t.geom, s.geom)"
        " WHERE s.source_id = :source AND s.id > 0 ORDER BY s.id, t.id LIMIT 100 OFFSET 0"
    )
    params = {"source": source_id, "target": target_id}
    report["plans"]["before_analyze"] = {
        "count_exact": _explain(session, count_sql, params),
        "page": _explain(session, page_sql, params),
    }

    session.execute(text("ANALYZE vector_source_feature"))
    session.commit()
    session.execute(text("SET statement_timeout = '120s'"))
    report["plans"]["after_analyze"] = {
        "count_exact": _explain(session, count_sql, params),
        "count_bbox_prefilter": _explain(session, count_bbox_sql, params),
        "page": _explain(session, page_sql, params),
        "page_bbox_keyset": _explain(session, keyset_sql, params),
    }

    for predicate in ("intersects", "within", "nearest"):
        value, elapsed, error = _timed(
            lambda: service.join(
                session,
                payload=VectorJoinIn(
                    source_id=source_id, target_id=target_id, predicate=predicate, limit=100
                ),
                actor=ACTOR,
            )
        )
        report["service"][predicate] = {
            "service_ms": elapsed,
            "error": error,
            "total": (value or {}).get("total"),
            "count": (value or {}).get("count"),
        }
        session.rollback()

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "plans"}, indent=2))
    for name, plan in report["plans"]["after_analyze"].items():
        print(
            f"{name}: exec {plan['execution_ms']} ms wall {plan['wall_ms']} ms"
            f" seq_scan={plan['seq_scan']} gist={plan['gist_index']}"
        )
    print(f"report: {REPORT}")
    session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
