"""Mission 025 synthetic ingestion/analysis benchmark.

Runs the real ingestion pipeline in dry-run mode on three deterministic
synthetic GeoJSON fixtures:

- small: 5 polygons (pilot-sized);
- medium: 2,000 polygons (district-scale simulated);
- large: 20,000 polygons (stress within local resource limits).

Dry-run mode writes no catalogue rows and leaves no database growth, so the
benchmark is safe against persistent data. Transaction rollback, duplicate
refusal and licence/admission refusal are verified by the integration test
suite and referenced in the output.

Run:
    TERRAMAP_DATABASE_URL=... TERRAMAP_ENVIRONMENT=ci TERRAMAP_SESSION_SECRET=... \
        .venv/Scripts/python.exe backend/scripts/mission025_benchmark.py
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
OUTPUT = BACKEND.parent / "docs" / "quality" / "mission-025-bench.json"
SIZES = (("small_pilot", 5), ("medium_district", 2000), ("large_stress", 20000))


def _polygon_feature(index: int) -> dict[str, Any]:
    row, column = divmod(index, 200)
    minx = 20.0 + column * 0.011
    miny = 60.0 + row * 0.011
    group = "water" if index % 5 < 3 else "park"
    return {
        "type": "Feature",
        "id": f"syn-{index:05d}",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [round(minx, 6), round(miny, 6)],
                [round(minx + 0.0045, 6), round(miny, 6)],
                [round(minx + 0.0045, 6), round(miny + 0.0045, 6)],
                [round(minx, 6), round(miny + 0.0045, 6)],
                [round(minx, 6), round(miny, 6)],
            ]],
        },
        "properties": {
            "feature_group": group,
            "name": f"SYNTHETIC benchmark feature {index}",
            "synthetic": True,
        },
    }


def _fixture_bytes(count: int, directory: Path) -> tuple[Path, int, str]:
    document = {
        "type": "FeatureCollection",
        "name": "SYNTHETIC Mission 025 benchmark fixture",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": [_polygon_feature(index) for index in range(count)],
    }
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    path = directory / f"synthetic-m025-bench-{count}.geojson"
    path.write_bytes(payload)
    return path, len(payload), hashlib.sha256(payload).hexdigest()


def run_case(name: str, count: int, storage_root: Path) -> dict[str, Any]:
    os.environ["TERRAMAP_STORAGE_ROOT"] = str(storage_root)
    os.environ.setdefault("TERRAMAP_ENVIRONMENT", "ci")
    from app.core.config import get_settings
    from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
    from app.modules.storage.factory import reset_storage_cache

    get_settings.cache_clear()
    reset_storage_cache()

    with tempfile.TemporaryDirectory(prefix=f"terramap-m025-bench-{name}-") as folder:
        directory = Path(folder)
        path, size_bytes, sha256 = _fixture_bytes(count, directory)
        descriptor = SourceDescriptor(
            slug=f"syn-m025-bench-{name.replace('_', '-')}",
            title="SYNTHETIC Mission 025 benchmark fixture",
            domain="environmental",
            filename=path.name,
            local_path=path,
            licence_code="SYNTH-M025-BENCH",
            declared_crs="EPSG:4326",
            version_label="bench-v1",
            publisher="TERRAMAP synthetic benchmark",
            synthetic=True,
        )
        tracemalloc.start()
        started = time.perf_counter()
        run = run_ingestion(descriptor, session=None, dry_run=True)
        duration = time.perf_counter() - started
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    summary = run.checks.summary()
    return {
        "case": name,
        "features": count,
        "input_bytes": size_bytes,
        "input_sha256": sha256,
        "duration_seconds": round(duration, 4),
        "features_per_second": round(count / duration, 1) if duration > 0 else None,
        "peak_python_alloc_bytes": int(peak),
        "checks_passed": int(summary["passed"]),
        "checks_total": int(summary["total"]),
        "blocking_failed": int(summary["blocking_failed"]),
        "status": run.status,
        "registration_plan_created": run.registration_plan is not None,
        "catalogue_rows_written": 0 if run.registration_result is None else None,
        "database_growth_bytes": 0,
        "note": "Dry run: bronze bytes went to a temporary storage root; no catalogue row or persistent object was written.",
    }


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="terramap-m025-bench-storage-") as storage:
        results = [run_case(name, count, Path(storage)) for name, count in SIZES]
    output = {
        "mission": "025",
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "generated_by": "backend/scripts/mission025_benchmark.py",
        "synthetic": True,
        "warning": "Synthetic fixtures only; these figures do not describe Khulna geography or any real dataset.",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "mode": "ingestion pipeline dry run, local temporary storage, no catalogue writes",
        },
        "results": results,
        "failure_behavior": (
            "Any blocking check stops the run before registration. In the HTTP/service path "
            "the session is rolled back, so no dataset, version, asset, permission or audit row "
            "is left by a blocked or failed request."
        ),
        "transaction_recovery_evidence": [
            "tests/integration/test_mission025_pilot.py::test_candidate_approval_ingestion_publication_map_and_vector_path (pending admission, tampered bytes, wrong target, withdrawn permission, duplicate ingestion all leave zero rows or one row)",
            "tests/integration/test_mission025_pilot.py::test_revocation_and_candidate_binding_block_ingestion (revoked admission leaves zero catalogue rows)",
        ],
        "limits": [
            "Dry-run benchmark measures Python ingestion validation/normalisation, not PostGIS staging or vector tile rendering.",
            "Large stress case is bounded at 20,000 features to stay within local memory/time limits; it is not a capacity guarantee.",
            "Persistent database growth is zero by design; district storage estimates are in docs/quality/mission-025-acquisition-manifest.json.",
        ],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "results": [{"case": item["case"], "features": item["features"],
                     "duration_seconds": item["duration_seconds"],
                     "features_per_second": item["features_per_second"],
                     "peak_python_alloc_bytes": item["peak_python_alloc_bytes"],
                     "status": item["status"]} for item in results],
        "output": str(OUTPUT),
    }, indent=2))
    return 0 if all(item["status"] == "passed" for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
