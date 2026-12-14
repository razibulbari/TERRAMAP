"""Build the Mission 016 synthetic demonstration (Aster Vale, extended).

Mission 016 adds three larger tiled layers to the same demonstration dataset:
20 000 survey points, 120 complex terrain polygons and 40 long river reaches.
They are staged, validated, adopted and published by the same code as Mission
015; only the fixtures and the layer tile mode differ.

Usage:
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission016_demo --reset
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
    parser = argparse.ArgumentParser(description="Build the extended synthetic GIS demonstration")
    parser.add_argument("--reset", action="store_true", help="accepted; the build always resets")
    parser.add_argument(
        "--report",
        default=str(QUALITY / "mission-016-demo.json"),
        help="where to write the machine-readable summary",
    )
    parser.add_argument(
        "--fixtures",
        default=str(QUALITY / "mission-016-fixtures.json"),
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
