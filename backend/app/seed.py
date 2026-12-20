"""Reference seed data.

Rules:
- Idempotent: running twice changes nothing.
- No geometry. No dataset files. No ADM-01 content. No invented P-codes.
- Licence permissions are seeded as explicit denials, so the register shows
  the five actions and the default stays "denied".
- Dataset records use metadata verified in Mission 001. Versions are draft,
  so they are invisible to every caller until a curator publishes them.

Run: python -m app.seed
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConfigurationError
from app.db.session import get_session_factory
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Dataset, DatasetVersion
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import (
    Crs,
    License,
    LicensePermission,
    Publisher,
    Setting,
)
from app.modules.regions.models import Region
from app.modules.temporal import models as _temporal_models  # noqa: F401 - mapper registry

PERMISSION_ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)

CRS_ROWS = (
    (4326, "EPSG", "WGS 84", True, "lon,lat", "degree"),
    (32645, "EPSG", "WGS 84 / UTM zone 45N", False, "easting,northing", "metre"),
    (32646, "EPSG", "WGS 84 / UTM zone 46N", False, "easting,northing", "metre"),
    (3857, "EPSG", "WGS 84 / Pseudo-Mercator", False, "easting,northing", "metre"),
)

LICENSES = (
    ("CC-BY-3.0-IGO", "Creative Commons Attribution 3.0 IGO", "https://creativecommons.org/licenses/by/3.0/igo/"),
    ("CC-BY-4.0", "Creative Commons Attribution 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    ("ODbL-1.0", "Open Database License 1.0", "https://opendatacommons.org/licenses/odbl/1-0/"),
    ("PUBLIC-DOMAIN", "Public domain", None),
    ("CC-BY-NC-SA-4.0", "CC BY-NC-SA 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
    ("HWSD-UNRESOLVED", "HWSD licence unresolved (3.0 vs 4.0)", None),
    ("REQUEST-ONLY", "Available on institutional request", None),
    ("VIEW-ONLY", "View-only portal access", None),
    ("ALL-RIGHTS-RESERVED", "All rights reserved", None),
)

PUBLISHERS = (
    ("OCHA / HDX", "OCHA", "https://data.humdata.org/"),
    ("European Space Agency", "ESA", "https://www.esa.int/"),
    ("UNOSAT", "UNOSAT", "https://unosat.org/"),
    ("WorldPop, University of Southampton", "WorldPop", "https://www.worldpop.org/"),
)

# Names only. No P-codes, no geometry: Mission 001 did not verify either.
UPAZILAS = (
    "Batiaghata",
    "Dacope",
    "Dighalia",
    "Dumuria",
    "Koyra",
    "Paikgachha",
    "Phultala",
    "Rupsa",
    "Terokhada",
)
CITY_THANAS = ("Daulatpur", "Khalishpur", "Khan Jahan Ali", "Khulna Sadar", "Sonadanga")

DATASETS = (
    {
        "slug": "adm-01-cod-ab-bgd",
        "title": "Common Operational Dataset administrative boundaries, Bangladesh",
        "domain": "admin",
        "publisher": "OCHA / HDX",
        "license": "CC-BY-3.0-IGO",
        "legacy_code": "ADM-01",
        "description": (
            "BBS-sourced administrative boundaries published by OCHA on HDX. "
            "Quarantined: the CRS was not verified and the HDX record carries an isopen=false flag."
        ),
        "version": {
            "label": "v03",
            "access_route": "open",
            "crs_srid": None,
            "observation_start": date(2010, 1, 1),
            "observation_precision": "year",
            "publication_date": date(2025, 6, 1),
            "publication_precision": "day",
            "resolution_text": "Vector; scale not stated by the publisher",
        },
    },
    {
        "slug": "env-02-esa-worldcover",
        "title": "ESA WorldCover 10 m land cover",
        "domain": "environmental",
        "publisher": "European Space Agency",
        "license": "CC-BY-4.0",
        "legacy_code": "ENV-02",
        "description": (
            "Global 10 m land cover, 11 classes. The product validation report gives "
            "a global overall accuracy of 76.7% ± 0.5; no Khulna-local accuracy exists. "
            "Catalogue record only: no data asset is registered and the licence is not approved."
        ),
        "version": {
            "label": "2021-v200",
            "access_route": "open",
            "crs_srid": 4326,
            "observation_start": date(2021, 1, 1),
            "observation_end": date(2021, 12, 31),
            "observation_precision": "year",
            "publication_date": date(2022, 10, 28),
            "publication_precision": "day",
            "source_url": "https://esa-worldcover.org/en/data-access",
            "quality_summary": {
                "product_accuracy_reported_overall": "76.7% ± 0.5",
                "product_accuracy_scope": "global product validation report, not local Khulna accuracy",
                "note": "Catalogue metadata only; no 2021 v200 asset is registered.",
            },
            "resolution_text": "10 m",
            "native_resolution_m": 10,
        },
    },
    {
        "slug": "hyd-06-unosat-khulna-water-extent",
        "title": "UNOSAT water extent, Khulna and Satkhira districts, 1 June 2024",
        "domain": "hydrology",
        "publisher": "UNOSAT",
        "license": "ALL-RIGHTS-RESERVED",
        "legacy_code": "HYD-06",
        "description": "Satellite-detected water extent for a single event. Not a time series.",
        "version": {
            "label": "2024-06-01",
            "access_route": "open",
            "crs_srid": None,
            "observation_start": date(2024, 6, 1),
            "observation_precision": "day",
            "publication_date": date(2024, 6, 1),
            "publication_precision": "day",
            "resolution_text": "Vector extent derived from TanDEM-X",
        },
    },
    {
        "slug": "hum-03-worldpop-r2025a",
        "title": "WorldPop gridded population, Bangladesh, R2025A",
        "domain": "human",
        "publisher": "WorldPop, University of Southampton",
        "license": "CC-BY-4.0",
        "legacy_code": "HUM-03",
        "description": "Modelled 100 m population. Not a census count.",
        "version": {
            "label": "R2025A",
            "access_route": "open",
            "crs_srid": 4326,
            "observation_start": None,
            "observation_precision": "unknown",
            "publication_date": None,
            "publication_precision": "unknown",
            "resolution_text": "100 m",
            "native_resolution_m": 100,
        },
    },
)

# --------------------------------------------------------------------------
# Synthetic development fixture (Mission 006, option B)
#
# This record exists to exercise the curation and publication pipeline. It is
# labelled SYNTHETIC everywhere it appears, it carries no geometry and it has
# its own licence code, so no real licence restriction is weakened. It is
# created only when TERRAMAP_ENVIRONMENT=local.
# --------------------------------------------------------------------------

FIXTURE_LICENCE_CODE = "SYNTH-DEV-FIXTURE-1.0"
FIXTURE_LICENCE_NAME = "TERRAMAP synthetic development fixture licence (not a real licence)"
FIXTURE_PUBLISHER = "TERRAMAP development fixture"
FIXTURE_SLUG = "syn-01-dev-fixture"
FIXTURE_LAYER_SLUG = "syn-demo-grid"
FIXTURE_MAP_SLUG = "syn-02-map-fixture"

SETTINGS = (
    ("vector_feature_threshold", {"value": 200000}),
    ("cache_max_bytes", {"value": 21474836480}),
    ("cache_max_age_days", {"value": 30}),
    ("api_feature_page_cap", {"value": 5000}),
)


def _slug(name: str) -> str:
    return name.lower().replace(" ", "_")


def seed(session: Session) -> dict[str, int]:
    counts = {"crs": 0, "license": 0, "publisher": 0, "region": 0, "dataset": 0,
              "dataset_version": 0, "settings": 0}

    for srid, authority, name, geographic, axis, unit in CRS_ROWS:
        if session.get(Crs, srid) is None:
            session.add(
                Crs(
                    srid=srid,
                    authority=authority,
                    name=name,
                    is_geographic=geographic,
                    axis_order=axis,
                    unit=unit,
                )
            )
            counts["crs"] += 1

    for code, name, url in LICENSES:
        if session.scalars(select(License).where(License.code == code)).first() is None:
            licenses = License(code=code, name=name, url=url, review_status="unreviewed")
            session.add(licenses)
            session.flush()
            for action in PERMISSION_ACTIONS:
                session.add(
                    LicensePermission(
                        license_id=licenses.id,
                        action=action,
                        allowed=False,
                        condition_text="licence not reviewed",
                    )
                )
            counts["license"] += 1

    for name, acronym, url in PUBLISHERS:
        if session.scalars(select(Publisher).where(Publisher.name == name)).first() is None:
            session.add(Publisher(name=name, acronym=acronym, url=url))
            counts["publisher"] += 1
    session.flush()

    def ensure_region(name: str, level: str, parent: Region | None, srid: int | None) -> Region:
        existing = session.scalars(
            select(Region).where(Region.name == name, Region.level == level)
        ).first()
        if existing is not None:
            return existing
        path = f"{parent.path}.{_slug(name)}" if parent and parent.path else _slug(name)
        region = Region(
            name=name,
            level=level,
            parent_id=parent.id if parent else None,
            analysis_srid=srid,
            path=path,
            boundary_status="none",
            is_current=True,
        )
        session.add(region)
        session.flush()
        counts["region"] += 1
        return region

    country = ensure_region("Bangladesh", "country", None, None)
    division = ensure_region("Khulna Division", "division", country, None)
    district = ensure_region("Khulna District", "district", division, 32645)
    for name in UPAZILAS:
        ensure_region(name, "upazila", district, 32645)
    for name in CITY_THANAS:
        ensure_region(name, "city_thana", district, 32645)

    for item in DATASETS:
        if session.scalars(select(Dataset).where(Dataset.slug == item["slug"])).first() is not None:
            continue
        publisher = session.scalars(
            select(Publisher).where(Publisher.name == item["publisher"])
        ).one()
        license_row = session.scalars(
            select(License).where(License.code == item["license"])
        ).one()
        dataset = Dataset(
            slug=item["slug"],
            title=item["title"],
            domain=item["domain"],
            publisher_id=publisher.id,
            license_id=license_row.id,
            legacy_code=item["legacy_code"],
            description=item["description"],
            status="active",
        )
        session.add(dataset)
        session.flush()
        counts["dataset"] += 1

        spec = item["version"]
        session.add(
            DatasetVersion(
                dataset_id=dataset.id,
                version_label=spec["label"],
                status="draft",
                observation_start=spec["observation_start"],
                observation_end=spec.get("observation_end"),
                observation_precision=spec["observation_precision"],
                publication_date=spec["publication_date"],
                publication_precision=spec["publication_precision"],
                source_url=spec.get("source_url"),
                quality_summary=spec.get("quality_summary"),
                access_route=spec["access_route"],
                crs_srid=spec["crs_srid"],
                vertical_datum="UNKNOWN",
                resolution_text=spec["resolution_text"],
                native_resolution_m=spec.get("native_resolution_m"),
            )
        )
        counts["dataset_version"] += 1

    _reconcile_worldcover_metadata(session)

    for key, value in SETTINGS:
        if session.get(Setting, key) is None:
            session.add(Setting(key=key, value=value, scope="system"))
            counts["settings"] += 1

    session.flush()
    return counts


def _reconcile_worldcover_metadata(session: Session) -> None:
    """Repair the old WorldCover seed facts without silently overwriting edits.

    Runs on every `seed()` call. It changes only the legacy placeholder values
    (the 75% description, missing publication date/observation end/source URL)
    and writes one audit event with before/after. A row a curator already edited
    to other values is left alone.
    """
    dataset = session.scalars(
        select(Dataset).where(Dataset.slug == "env-02-esa-worldcover")
    ).first()
    if dataset is None:
        return
    item = next(
        entry for entry in DATASETS if entry["slug"] == "env-02-esa-worldcover"
    )
    spec = item["version"]
    version = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_label == spec["label"],
        )
    ).first()
    if version is None:
        return
    before: dict[str, object] = {}
    after: dict[str, object] = {}
    legacy_description = "Global 10 m land cover, 11 classes, published overall accuracy 75%."
    if dataset.description == legacy_description:
        before["description"] = dataset.description
        dataset.description = item["description"]
        after["description"] = dataset.description
    if version.observation_end is None:
        before["observation_end"] = None
        version.observation_end = spec["observation_end"]
        after["observation_end"] = version.observation_end.isoformat()
    if version.publication_date is None:
        before["publication_date"] = None
        version.publication_date = spec["publication_date"]
        version.publication_precision = spec["publication_precision"]
        after["publication_date"] = version.publication_date.isoformat()
        after["publication_precision"] = version.publication_precision
    if version.source_url is None:
        before["source_url"] = None
        version.source_url = spec["source_url"]
        after["source_url"] = version.source_url
    if version.quality_summary is None:
        before["quality_summary"] = None
        version.quality_summary = spec["quality_summary"]
        after["quality_summary"] = version.quality_summary
    if not after:
        return
    session.flush()
    record_audit(
        session,
        action="seed.worldcover_metadata_reconciled",
        entity_type="dataset_version",
        entity_id=str(version.id),
        actor_id=None,
        before=before,
        after={
            "dataset": dataset.slug,
            "version": version.version_label,
            "status": version.status,
            "facts": after,
            "note": (
                "Reconciled seed metadata only. No asset, permission or publication "
                "state was changed; licence remains unapproved and default deny."
            ),
        },
    )


def seed_dev_fixture(session: Session) -> dict[str, int]:
    """Create the labelled synthetic development fixture. Local environment only."""
    if get_settings().environment != "local":
        raise ConfigurationError(
            "the synthetic fixture is restricted to TERRAMAP_ENVIRONMENT=local"
        )

    counts = {"license": 0, "publisher": 0, "dataset": 0, "dataset_version": 0,
              "style": 0, "layer": 0}

    licence = session.scalars(
        select(License).where(License.code == FIXTURE_LICENCE_CODE)
    ).first()
    if licence is None:
        licence = License(
            code=FIXTURE_LICENCE_CODE,
            name=FIXTURE_LICENCE_NAME,
            url=None,
            attribution_required=False,
            review_status="unreviewed",
            notes=(
                "Synthetic fixture for pipeline verification. Grants nothing until a "
                "curator approves this record. Not a real licence."
            ),
        )
        session.add(licence)
        session.flush()
        for action in PERMISSION_ACTIONS:
            session.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=False,
                    condition_text="synthetic fixture; not reviewed",
                )
            )
        counts["license"] += 1

    publisher = session.scalars(
        select(Publisher).where(Publisher.name == FIXTURE_PUBLISHER)
    ).first()
    if publisher is None:
        publisher = Publisher(name=FIXTURE_PUBLISHER, acronym="SYNTH", url=None)
        session.add(publisher)
        session.flush()
        counts["publisher"] += 1

    map_dataset = _seed_map_fixture_dataset(session, licence, publisher, counts)

    dataset = session.scalars(select(Dataset).where(Dataset.slug == FIXTURE_SLUG)).first()
    if dataset is None:
        dataset = Dataset(
            slug=FIXTURE_SLUG,
            title="SYNTHETIC FIXTURE - curation pipeline test record (no geographic data)",
            domain="physical",
            publisher_id=publisher.id,
            license_id=licence.id,
            legacy_code="SYN-01",
            description=(
                "SYNTHETIC. This record exists only to test the curation, validation "
                "and publication pipeline in a development environment. It contains no "
                "geographic data, no geometry, no assets and no measurements. It must "
                "never be presented as a real dataset or as Khulna District geography."
            ),
            status="active",
        )
        session.add(dataset)
        session.flush()
        counts["dataset"] += 1

        session.add(
            DatasetVersion(
                dataset_id=dataset.id,
                version_label="dev-0001",
                status="draft",
                observation_start=date(2026, 12, 1),
                observation_end=date(2026, 12, 1),
                observation_precision="day",
                publication_date=date(2026, 12, 1),
                publication_precision="day",
                access_route="view_only",
                crs_srid=32645,
                vertical_datum="UNKNOWN",
                resolution_text="Synthetic 1 m grid description; no raster exists",
                native_resolution_m=None,
                is_derived=False,
            )
        )
        counts["dataset_version"] += 1

    session.flush()
    _seed_fixture_layer(session, map_dataset, counts)
    session.flush()
    return counts


def _seed_map_fixture_dataset(
    session: Session, licence: License, publisher: Publisher, counts: dict[str, int]
) -> Dataset:
    """A second synthetic record: a grid the browser can draw.

    The geometry is generated by the API in WGS 84 longitudes and latitudes, so
    the version declares EPSG:4326. The version starts as draft, so a curator
    must still validate and publish it before a map layer appears.
    """
    dataset = session.scalars(
        select(Dataset).where(Dataset.slug == FIXTURE_MAP_SLUG)
    ).first()
    if dataset is None:
        dataset = Dataset(
            slug=FIXTURE_MAP_SLUG,
            title="SYNTHETIC map fixture - demo grid (no real geography)",
            domain="physical",
            publisher_id=publisher.id,
            license_id=licence.id,
            legacy_code="SYN-02",
            description=(
                "SYNTHETIC. A generated 5 x 5 grid between 0 and 1 degrees, used only "
                "to test map layer controls in the local environment. It is open ocean "
                "coordinates on purpose, so it cannot be mistaken for Khulna District "
                "geography. It is not a measurement and not a dataset."
            ),
            status="active",
        )
        session.add(dataset)
        session.flush()
        counts["dataset"] += 1
        session.add(
            DatasetVersion(
                dataset_id=dataset.id,
                version_label="map-0001",
                status="draft",
                observation_start=date(2026, 12, 1),
                observation_end=date(2026, 12, 1),
                observation_precision="day",
                publication_date=None,
                publication_precision="unknown",
                access_route="view_only",
                crs_srid=4326,
                vertical_datum="UNKNOWN",
                resolution_text="Synthetic 0.2 degree grid; no survey",
                native_resolution_m=None,
                is_derived=False,
            )
        )
        counts["dataset_version"] += 1
    return dataset


def _seed_fixture_layer(session: Session, dataset: Dataset, counts: dict[str, int]) -> None:
    """A synthetic map layer, local only, so the layer controls can be tested.

    It is published as a layer but its dataset version stays draft, so the
    discovery endpoint hides it until a curator publishes the version. An
    existing row is repaired in place, because this fixture is local only.
    """
    existing = session.scalars(
        select(Layer).where(Layer.slug == FIXTURE_LAYER_SLUG)
    ).first()
    if existing is not None:
        existing.dataset_id = dataset.id
        existing.status = "published"
        existing.tile_mode = "dynamic"
        return

    style = Style(
        name="Synthetic demo grid",
        maplibre_style={"version": 8, "sources": {}, "layers": []},
        legend={
            "kind": "categories",
            "entries": [
                {"label": "Synthetic cell", "color": "#4fb3a0"},
                {"label": "Not Khulna geography", "color": "#6aa8d8"},
            ],
        },
    )
    session.add(style)
    session.flush()
    counts["style"] += 1

    session.add(
        Layer(
            slug=FIXTURE_LAYER_SLUG,
            title="SYNTHETIC demo grid (not Khulna geography)",
            dataset_id=dataset.id,
            kind="vector",
            geometry_type="Polygon",
            default_style_id=style.id,
            tile_mode="dynamic",
            tile_format="mvt",
            cache_policy="private_no_store",
            min_zoom=0,
            max_zoom=8,
            is_public=False,
            display_order=10,
            status="published",
        )
    )
    counts["layer"] += 1


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Load reference seed data")
    parser.add_argument(
        "--dev-fixture",
        action="store_true",
        help="also create the labelled synthetic fixture (local environment only)",
    )
    args = parser.parse_args()

    session = get_session_factory()()
    try:
        counts = seed(session)
        if args.dev_fixture:
            counts.update(seed_dev_fixture(session))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    print("seed complete:", ", ".join(f"{key}={value}" for key, value in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
