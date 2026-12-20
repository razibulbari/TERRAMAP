"""End-to-end pipeline behaviour with synthetic fixtures only."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
from app.modules.ingestion.synthetic import (
    write_geojson,
    write_geopackage,
    write_geotiff,
)
from app.modules.storage.base import ImmutableObjectError, ObjectExistsError
from app.modules.storage.factory import get_storage

pytestmark = pytest.mark.unit

LICENCE = "SYNTH-DEV-FIXTURE-1.0"


def _descriptor(path: Path, slug: str, **kwargs) -> SourceDescriptor:
    base = {
        "slug": slug,
        "title": "SYNTHETIC ingestion fixture",
        "domain": "admin",
        "filename": path.name,
        "local_path": path,
        "licence_code": LICENCE,
        "expected_geometry": "polygon",
    }
    base.update(kwargs)
    return SourceDescriptor(**base)


def _storage():
    return get_storage()


def test_vector_run_reaches_every_stage(tmp_path):
    path = write_geojson(tmp_path / "synthetic-grid.geojson")
    run = run_ingestion(_descriptor(path, "syn-09-unit-vector"))

    assert run.status == "passed"
    assert [stage.name for stage in run.stages] == [
        "discovery",
        "acquisition",
        "integrity",
        "spatial_validation",
        "normalisation",
        "registration",
    ]
    assert all(
        stage.status in ("passed", "planned") for stage in run.stages
    ), [stage.describe() for stage in run.stages]
    assert run.bronze_key is not None and run.bronze_key.startswith("bronze/")
    assert run.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(run.normalised) == 6
    assert run.transform is not None and run.transform.executable
    assert run.bbox_4326 is not None
    west, south, east, north = run.bbox_4326
    assert 1.0 < west < east < 2.0
    assert 44.0 < south < north < 46.0
    assert run.registration_plan is not None
    assert run.registration_plan.version.describe()["status"] == "draft"
    assert run.registration_plan.version.describe()["crs_srid"] == 32631
    assert run.registration_result is None  # dry run


def test_geopackage_run_passes_and_reuses_the_reader(tmp_path):
    path = write_geopackage(tmp_path / "synthetic-grid.gpkg")
    run = run_ingestion(_descriptor(path, "syn-09-unit-gpkg"))
    assert run.status == "passed"
    assert run.format == "GEOPACKAGE"
    assert len(run.normalised) == 4
    assert run.registration_plan is not None
    assert run.registration_plan.assets[0].crs_source == "header"


def test_invalid_geometry_is_repaired_and_reported(tmp_path):
    path = write_geojson(tmp_path / "synthetic-invalid.geojson", invalid=True)
    run = run_ingestion(_descriptor(path, "syn-09-unit-repair"))
    assert run.status == "passed"
    assert len(run.repairs) == 1
    assert run.repairs[0]["after_valid"] is True
    check = next(item for item in run.checks.items if item.rule_code == "PIPELINE_REPAIR_REPORT")
    assert check.message.startswith("1 geometry repair")


def test_raster_run_is_inspected_and_not_reprojected(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-raster.tif")
    run = run_ingestion(
        _descriptor(path, "syn-09-unit-raster", domain="physical", expected_geometry=None)
    )
    assert run.status == "passed"
    assert run.format == "GEOTIFF"
    assert run.normalised == []
    stage = next(item for item in run.stages if item.name == "normalisation")
    assert stage.status == "skipped"
    assert run.bbox_4326 is not None
    assert run.registration_plan is not None
    assert run.registration_plan.raster_profile is not None
    assert run.registration_plan.raster_profile.tile_size == 32


def test_retry_reuses_the_bronze_object(tmp_path):
    path = write_geojson(tmp_path / "synthetic-retry.geojson")
    descriptor = _descriptor(path, "syn-09-unit-retry")
    first = run_ingestion(descriptor)
    second = run_ingestion(descriptor)

    assert first.status == second.status == "passed"
    assert first.sha256 == second.sha256
    acquisition = next(item for item in second.stages if item.name == "acquisition")
    assert acquisition.detail["reused"] is True

    root = _storage().root
    objects = [item for item in (root / "bronze" / "syn-09-unit-retry").rglob("*") if item.is_file()]
    assert len(objects) == 1


def test_bronze_objects_cannot_be_overwritten_or_deleted(tmp_path):
    path = write_geojson(tmp_path / "synthetic-immutable.geojson")
    run = run_ingestion(_descriptor(path, "syn-09-unit-immutable"))
    storage = _storage()
    key = run.bronze_key
    assert key is not None

    with pytest.raises(ObjectExistsError):
        storage.put(key, b"different bytes")
    with pytest.raises(ImmutableObjectError):
        storage.delete(key)


def test_tampered_bronze_object_is_detected(tmp_path):
    path = write_geojson(tmp_path / "synthetic-tamper.geojson")
    descriptor = _descriptor(path, "syn-09-unit-tamper")
    run = run_ingestion(descriptor)
    assert run.status == "passed"

    stored = _storage().root / (run.bronze_key or "")
    stored.write_bytes(b'{"type": "FeatureCollection", "features": []}')

    second = run_ingestion(descriptor)
    assert second.status == "blocked"
    failed = {check.rule_code for check in second.checks.blocking_failures}
    assert "INTEGRITY_SHA256_MATCHES_STORED" in failed


def test_interrupted_acquisition_leaves_no_bronze_object(tmp_path):
    path = write_geojson(tmp_path / "synthetic-interrupted.geojson")
    descriptor = _descriptor(path, "syn-09-unit-interrupted")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    key = f"bronze/{descriptor.slug}/{digest}/{descriptor.filename}"

    class FailingStorage:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, item):
            return getattr(self._inner, item)

        def put(self, *args, **kwargs):
            raise OSError("simulated disk failure")

    run = run_ingestion(descriptor, storage=FailingStorage(_storage()))
    assert run.status == "blocked"
    acquisition = next(item for item in run.stages if item.name == "acquisition")
    assert acquisition.status == "failed"
    assert _storage().head(key) is None

    retry = run_ingestion(descriptor)
    assert retry.status == "passed"
    assert _storage().head(key) is not None


def test_non_synthetic_source_is_refused(tmp_path):
    path = write_geojson(tmp_path / "synthetic-guard.geojson")
    descriptor = _descriptor(path, "syn-09-unit-guard", synthetic=False)
    run = run_ingestion(descriptor)
    assert run.status == "blocked"
    assert run.bronze_key is None
    assert "INGEST_SYNTHETIC_ONLY" in {
        check.rule_code for check in run.checks.blocking_failures
    }
    assert [stage.name for stage in run.stages] == ["discovery"]


def test_missing_file_is_refused_without_a_download(tmp_path):
    descriptor = _descriptor(tmp_path / "absent.geojson", "syn-09-unit-absent")
    run = run_ingestion(descriptor)
    assert run.status == "blocked"
    codes = {check.rule_code for check in run.checks.blocking_failures}
    assert "INGEST_SOURCE_LOCAL" in codes


def test_geoparquet_is_refused_at_discovery(tmp_path):
    path = tmp_path / "synthetic.parquet"
    path.write_bytes(b"PAR1")
    run = run_ingestion(_descriptor(path, "syn-09-unit-parquet"))
    assert run.status == "blocked"
    check = next(
        item for item in run.checks.blocking_failures if item.rule_code == "INGEST_FORMAT_SUPPORTED"
    )
    assert "GeoParquet" in check.message


def test_pinned_checksum_mismatch_is_blocking(tmp_path):
    path = write_geojson(tmp_path / "synthetic-pinned.geojson")
    descriptor = _descriptor(
        path, "syn-09-unit-pinned", expected_sha256="0" * 64
    )
    run = run_ingestion(descriptor)
    assert run.status == "blocked"
    assert "INTEGRITY_SHA256_MATCHES_SOURCE" in {
        check.rule_code for check in run.checks.blocking_failures
    }


def _migration_rule_codes() -> tuple[set[str], set[str], str]:
    import importlib.util

    path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "0020_temporal_gis.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0013", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return set(module.RULE_CODES), set(module.LEGACY_RULE_CODES), module.NAMESPACE_PATTERN


def test_every_emitted_rule_code_is_registered(tmp_path):  # noqa: C901
    from app.modules.ingestion.checks import RULE_CODES

    vector_path = write_geojson(
        tmp_path / "synthetic-codes.geojson", invalid=True, duplicate=True
    )
    vector_run = run_ingestion(_descriptor(vector_path, "syn-09-unit-codes"))
    raster_path = write_geotiff(tmp_path / "synthetic-codes.tif", with_geokeys=False)
    raster_run = run_ingestion(
        _descriptor(raster_path, "syn-09-unit-codes-r", domain="physical", expected_geometry=None)
    )

    emitted = {check.rule_code for check in vector_run.checks.items} | {
        check.rule_code for check in raster_run.checks.items
    }
    migration_codes, legacy_codes, pattern = _migration_rule_codes()
    assert emitted <= set(RULE_CODES)
    assert set(RULE_CODES) <= migration_codes
    assert migration_codes - set(RULE_CODES) == legacy_codes
    assert all(re.fullmatch(pattern, code) for code in RULE_CODES)
    assert emitted


def test_environment_guard_for_registration():
    from app.modules.ingestion.pipeline import synthetic_environment_guard

    get_settings.cache_clear()
    assert get_settings().environment == "ci"
    synthetic_environment_guard()  # ci is allowed
