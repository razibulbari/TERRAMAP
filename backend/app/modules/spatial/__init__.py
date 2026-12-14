"""Spatial validation against PostGIS."""

from app.modules.spatial.service import (
    GeometryFacts,
    RepairResult,
    capabilities,
    geometry_summary,
    insert_features,
    inspect_geometry,
    repair_geometry,
    spatial_index_present,
    srid_registered,
    table_bbox,
)

__all__ = [
    "GeometryFacts",
    "RepairResult",
    "capabilities",
    "geometry_summary",
    "insert_features",
    "inspect_geometry",
    "repair_geometry",
    "spatial_index_present",
    "srid_registered",
    "table_bbox",
]
