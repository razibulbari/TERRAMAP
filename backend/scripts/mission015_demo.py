"""Build the synthetic Aster Vale demonstration through the real vector engine.

This script writes the fixtures, registers them as immutable assets, stages them
in PostGIS, validates them, runs vector jobs, adopts the products into one draft
version, validates and publishes the version, and creates the map layers.

It is local-only. It never deletes data outside the `syn-03-aster-vale` dataset
and the `syn-aster-*` layers.

Usage:
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission015_demo --reset
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.db.session import get_session_factory  # noqa: E402
from app.modules.vector.demo import seed_demo, write_fixtures  # noqa: E402
from app.seed import seed  # noqa: E402

QUALITY = BACKEND.parent / "docs" / "quality"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the synthetic GIS demonstration")
    parser.add_argument(
        "--report",
        default=str(QUALITY / "mission-015-demo.json"),
        help="where to write the machine-readable summary",
    )
    parser.add_argument(
        "--fixtures",
        default=str(QUALITY / "mission-015-fixtures.json"),
        help="where to write the fixture manifest",
    )
    args = parser.parse_args()

    manifest = write_fixtures()
    Path(args.fixtures).parent.mkdir(parents=True, exist_ok=True)
    Path(args.fixtures).write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    session = get_session_factory()()
    try:
        seed(session)
        session.commit()
        summary = seed_demo(session)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "fixtures"}, indent=2))
    print(f"report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
