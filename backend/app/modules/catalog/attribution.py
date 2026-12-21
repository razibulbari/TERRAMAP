"""Structured source attribution generated from catalogue metadata.

Attribution is derived from the publisher, licence, version source URL and
recorded provenance. It is never hardcoded per screen: API responses, map
layers, downloads and map exports all call this builder. A missing field stays
null; the builder never invents a source, date or licence.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.modules.catalog.models import Dataset, DatasetVersion
from app.modules.reference.models import License, Publisher


def _date_text(value: Any) -> str | None:
    if isinstance(value, (date, datetime)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()[:10]
    return None


def _synthetic(code: str | None) -> bool:
    return bool(code and code.upper().startswith("SYNTH"))


def _required_text(
    *,
    code: str | None,
    name: str | None,
    licence_url: str | None,
    publisher: str | None,
    title: str,
    source_url: str | None,
    synthetic: bool,
) -> str:
    if synthetic:
        return (
            f"SYNTHETIC DATA — {title}. This is test geometry, not real-world "
            f"geography. Licence: {name or code or 'synthetic'}."
        )
    normalised = (code or "").upper()
    if "ODBL" in normalised or "OPENSTREETMAP" in (name or "").upper():
        text = "© OpenStreetMap contributors"
        if licence_url:
            text += f" — {licence_url}"
        return text
    parts: list[str] = []
    if publisher:
        parts.append(f"© {publisher}")
    elif title:
        parts.append(title)
    if name or code:
        licence_text = f"{name} ({code})" if name and code else (name or code)
        if licence_url:
            licence_text += f" — {licence_url}"
        parts.append(f"Licence: {licence_text}")
    if source_url:
        parts.append(f"Source: {source_url}")
    return "; ".join(parts)


def build_attribution(
    session: Session,
    dataset: Dataset,
    version: DatasetVersion | None = None,
) -> dict[str, Any]:
    """Return structured attribution for one dataset version."""
    licence = session.get(License, dataset.license_id) if dataset.license_id else None
    publisher = session.get(Publisher, dataset.publisher_id) if dataset.publisher_id else None
    summary = dict(version.quality_summary or {}) if version and version.quality_summary else {}
    saved = summary.get("attribution") if isinstance(summary.get("attribution"), dict) else {}
    lineage = summary.get("source_lineage") if isinstance(summary.get("source_lineage"), dict) else {}

    code = licence.code if licence else None
    name = licence.name if licence else None
    licence_url = licence.url if licence else None
    synthetic = _synthetic(code)
    source_url = (
        (version.source_url if version else None)
        or lineage.get("source_url")
        or saved.get("source_url")
    )
    snapshot_date = (
        _date_text(lineage.get("acquisition_timestamp"))
        or _date_text(summary.get("acquisition_timestamp"))
        or _date_text(version.acquired_at if version else None)
        or _date_text(version.observation_start if version else None)
        or saved.get("snapshot_date")
    )
    publisher_name = (
        (publisher.name if publisher else None)
        or saved.get("publisher")
        or None
    )
    source_title = saved.get("source_title") or dataset.title
    required = saved.get("required_text") or _required_text(
        code=code,
        name=name,
        licence_url=licence_url,
        publisher=publisher_name,
        title=dataset.title,
        source_url=source_url,
        synthetic=synthetic,
    )
    modification_notice = saved.get("modification_notice") or (
        "Served by TERRAMAP. Source bytes are preserved unchanged; any CRS "
        "normalisation or geometry repair is recorded in version provenance."
    )
    sources: list[dict[str, Any]] = [
        {
            "source_title": source_title,
            "publisher": publisher_name,
            "licence_code": code,
            "licence_name": name,
            "licence_url": licence_url,
            "source_url": source_url,
            "snapshot_date": snapshot_date,
            "required_text": required,
            "modification_notice": modification_notice,
        }
    ]
    extra = saved.get("sources") or summary.get("source_attributions")
    if isinstance(extra, list):
        for item in extra:
            if isinstance(item, dict):
                sources.append(dict(item))
    return {
        "required": bool((licence.attribution_required if licence else False) or not synthetic),
        "text": required,
        "source_title": source_title,
        "publisher": publisher_name,
        "licence_code": code,
        "licence_name": name,
        "licence_url": licence_url,
        "source_url": source_url,
        "snapshot_date": snapshot_date,
        "modification_notice": modification_notice,
        "share_alike": bool(licence.share_alike if licence else False),
        "synthetic": synthetic,
        "sources": sources,
    }


def attribution_text(attribution: dict[str, Any]) -> str:
    """Compact single-line form for map controls and HTTP headers."""
    parts: list[str] = []
    text = attribution.get("text")
    if text:
        parts.append(str(text))
    source_url = attribution.get("source_url")
    if source_url and str(source_url) not in " ".join(parts):
        parts.append(f"Source: {source_url}")
    return " | ".join(parts)
