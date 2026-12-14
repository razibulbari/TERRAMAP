"""Ingestion pipeline (Mission 009).

Discovery, acquisition, immutable bronze storage, integrity, spatial
validation, normalisation and registration. Synthetic fixtures only.

The names are loaded on first use. A tool that only needs one module, such as
the pixel comparison script that runs beside GDAL, must not import the database,
the settings and the whole pipeline for it.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AssetSpec": ("app.modules.ingestion.registration", "AssetSpec"),
    "Check": ("app.modules.ingestion.checks", "Check"),
    "CheckList": ("app.modules.ingestion.checks", "CheckList"),
    "IngestionRun": ("app.modules.ingestion.pipeline", "IngestionRun"),
    "RegistrationPlan": ("app.modules.ingestion.registration", "RegistrationPlan"),
    "RegistrationResult": ("app.modules.ingestion.registration", "RegistrationResult"),
    "SourceDescriptor": ("app.modules.ingestion.pipeline", "SourceDescriptor"),
    "StageResult": ("app.modules.ingestion.pipeline", "StageResult"),
    "plan_registration": ("app.modules.ingestion.registration", "plan_registration"),
    "register": ("app.modules.ingestion.registration", "register"),
    "run_ingestion": ("app.modules.ingestion.pipeline", "run_ingestion"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
