"""Measure import cost and installed size of candidate dependencies.

Run it in each environment you want to compare, with a label:

    /tmp/rioenv/Scripts/python backend/scripts/mission010_dependencies.py \
        --label gdal-venv --out docs/quality/mission-010-dependencies.json rasterio pyarrow
    .venv/Scripts/python backend/scripts/mission010_dependencies.py \
        --label application --out ... shapely pyproj tifffile imagecodecs
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import platform
import subprocess
import sys
import time
from pathlib import Path


def installed_size_mib(name: str) -> float | None:
    try:
        distribution = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    total = 0
    for file in distribution.files or []:
        try:
            total += distribution.locate_file(file).stat().st_size
        except OSError:
            continue
    return round(total / (1024**2), 2)


def measure(name: str) -> dict:
    # A clean interpreter measures a cold import.
    code = (
        "import time, json, tracemalloc, importlib\n"
        f"tracemalloc.start()\n"
        f"start=time.perf_counter()\n"
        f"importlib.import_module({name!r})\n"
        f"elapsed=(time.perf_counter()-start)*1000\n"
        f"cur,peak=tracemalloc.get_traced_memory()\n"
        f"print(json.dumps({{'import_ms':elapsed,'peak_traced_kib':peak/1024}}))\n"
    )
    output = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    result = {"module": name, "imported": False}
    if output.returncode == 0:
        try:
            result.update(json.loads(output.stdout.strip().splitlines()[-1]))
            result["imported"] = True
        except (ValueError, IndexError):
            result["error"] = output.stderr[-400:]
    else:
        result["error"] = output.stderr[-400:]
    result["installed_size_mib"] = installed_size_mib(name.split(".")[0])
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("modules", nargs="+")
    args = parser.parse_args()

    target = Path(args.out)
    payload = {"runs": []}
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))

    payload["runs"].append(
        {
            "label": args.label,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "packages": [measure(name) for name in args.modules],
        }
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for package in payload["runs"][-1]["packages"]:
        print(package)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
