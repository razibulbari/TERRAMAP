"""Render docs/quality/mission-019-source-inventory.md from the source manifest."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "docs" / "quality" / "mission-019-sources.json"
QUALIFICATION = ROOT / "docs" / "quality" / "mission-019-qualification.json"
OUT = ROOT / "docs" / "quality" / "mission-019-source-inventory.md"

THEME_TITLES = {
    "administrative": "Administrative geography",
    "terrain": "Terrain and elevation",
    "hydrology": "Hydrology and water",
    "land cover": "Land cover",
    "satellite imagery": "Satellite and temporal observations",
    "population": "Population and census geography",
}


def cell(value: object) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
    return text.strip() or "not stated"


def main() -> int:
    payload = json.loads(SOURCES.read_text(encoding="utf-8"))
    qualification = json.loads(QUALIFICATION.read_text(encoding="utf-8"))
    records = payload["sources"]
    by_id = {item["source_id"]: item for item in records}
    status_by_id = {
        item["source_id"]: item["effective_status"]
        for item in qualification["assessments"]
    }

    lines: list[str] = [
        "# Mission 019 — Bangladesh geographic source inventory",
        "",
        "- **Mission:** 019",
        "- **Access date:** 2026-12-15",
        "- **Scope:** public metadata and provider documentation only. **No file was downloaded or ingested.**",
        "- **Machine-readable manifest:** `docs/quality/mission-019-sources.json`",
        "- **Gate evaluation:** `docs/quality/mission-019-qualification.json`",
        "",
        "## How to read this inventory",
        "",
        "Each row records what the provider or its documentation states. A provider",
        "declaration is not an independent file check. The `Actual CRS evidence` column",
        "is `not verified` unless a file was inspected; no file was inspected in Mission",
        "019. `Status` is the qualification status after the gate rules in",
        "`docs/quality/mission-019-qualification-matrix.md`. Every source has all five",
        "approved permissions set to false.",
        "",
        "Evidence levels: **Direct** = read from the provider's own page, API or document;",
        "**Reported** = quoted by a secondary source or not re-read; **Unverified** = not",
        "stated by the provider and not checked against a file.",
        "",
        "## Summary",
        "",
        f"- Sources recorded: **{len(records)}**",
        f"- Effective status counts: `{qualification['status_counts']}`",
        f"- Allowed to ingest: **{qualification['any_allowed_to_ingest']}**",
        f"- Allowed to publish: **{qualification['any_allowed_to_publish']}**",
        f"- Allowed to redistribute: **{qualification['any_allowed_to_redistribute']}**",
        "- No real dataset passed the technical and licensing gates. No approval was recorded.",
        "",
    ]

    themes = list(THEME_TITLES)
    for theme in themes:
        rows = [item for item in records if item["theme"] == theme]
        if not rows:
            continue
        lines.extend([f"## {THEME_TITLES[theme]}", ""])
        lines.append(
            "| Source ID | Provider | Dataset name (version) | Theme | Geographic coverage | Spatial resolution | Temporal coverage | Format | Declared CRS | Actual CRS evidence | Licence | Attribution | Redistribution | Download conditions | Source lineage | Status | Evidence (accessed 2026-12-15) | Outstanding questions |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for source in rows:
            temporal = source["temporal"]
            temporal_text = (
                f"observation/boundary: {temporal.get('observation_or_boundary', '')}; "
                f"release: {temporal.get('publication_or_release', '')}; "
                f"version: {temporal.get('version_date', '')}; "
                f"processing: {temporal.get('processing_date', '')}"
            )
            licence = source["licence"]
            licence_text = (
                f"{licence.get('name', '')} ({licence.get('url', '')}); "
                f"terms: {licence.get('terms_evidence', '')}"
            )
            actual = source["technical"]["actual_crs"]
            actual_text = f"{actual.get('status', 'not_verified')}: {actual.get('evidence', '')}"
            evidence = "<br>".join(
                f"[{item['url']}]({item['url']}) ({item['level']}, {item['accessed']})"
                for item in source["metadata_evidence"]
            )
            outstanding = "; ".join(source.get("outstanding_questions", [])) or "none recorded"
            lines.append(
                "| "
                + " | ".join(
                    cell(value)
                    for value in (
                        source["source_id"],
                        source["provider"],
                        f"{source['dataset_name']} ({source['version']})",
                        source["theme"],
                        source["coverage"],
                        source["spatial_resolution"],
                        temporal_text,
                        source["format"],
                        source["declared_crs"],
                        actual_text,
                        licence_text,
                        licence.get("attribution", ""),
                        licence.get("redistribution_terms", ""),
                        source["download_conditions"],
                        source["source_lineage"],
                        status_by_id.get(source["source_id"], source["status"]),
                        evidence,
                        outstanding,
                    )
                )
                + " |"
            )
        lines.append("")

    lines.extend(
        [
            "## What was not done",
            "",
            "- No provider file was downloaded, opened, checksummed or ingested.",
            "- No Khulna feature row, geometry or P-code was checked against a file.",
            "- No positional accuracy was measured against an independent reference.",
            "- No institutional permission request or correspondence was started.",
            "- No licence was approved in the catalogue or curation workflow.",
            "",
            "## Evidence limits",
            "",
            "- Provider metadata can be incomplete or stale. The inventory records the",
            "  provider statement and the access date; it does not treat the statement as",
            "  proof of the file content.",
            "- Some provider pages publish counts without a feature list. National counts",
            "  are not evidence that Khulna District is present with a valid geometry.",
            "- Terms summaries are evidence notes, not legal advice or legal conclusions.",
            "- The full evidence URLs and per-source fields are in",
            "  `docs/quality/mission-019-sources.json`.",
            "",
        ]
    )
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(records)} sources)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
