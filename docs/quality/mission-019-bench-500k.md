# Mission 018 correctness-regression performance baseline

Generated: 2026-12-15T18:30:37Z

Synthetic deterministic data only. No real dataset, licence or measurement is involved.

- PostgreSQL: PostgreSQL 16.4 (Debian 16.4-1.pgdg110+2) on x86_64-pc-linux-gnu, compiled by gcc (Debian 10.2.1-6) 10.2.1 20210110, 64-bit
- PostGIS: POSTGIS="3.4.3 e365945" [EXTENSION] PGSQL="160" GEOS="3.9.0-CAPI-1.16.2" PROJ="7.2.1 NETWORK_ENABLED=OFF URL_ENDPOINT=ht
- Python: 3.14.5 / CPUs: 8

## Vector profiles

| Profile | Features | Stage ms | BBox p95 | Attr p95 | Join p95 | Tile p95 | Area ms | Distance ms | Count ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| points/500000 | 500000 | 242294.59 | 101.34 | 55.19 | 81.5 | 1033.98 | 775.31 | 1794.55 | 300.01 |

## Raster window statistics

- window_64x64: median 0.26 ms, p95 22.51 ms, valid pixels 4095, ceiling ok: True
- window_128x128: median 0.28 ms, p95 0.34 ms, valid pixels 16383, ceiling ok: True
- window_256x256: median 0.59 ms, p95 1.12 ms, valid pixels 65535, ceiling ok: True

## Mission 016 reference on the same machine

- points-simple/500000: `{"staging_ms": 280713.93, "bbox_p95_ms": 7.74, "attribute_p95_ms": 733.5, "join_p95_ms": 482.45, "tile_p95_ms": 213.58}`

## Ceiling checks and limits

- Failures: 0
- Geometry-writing `buffer_geodesic` is measured only at 1 000 and 10 000 points and
  is skipped above that size; Mission 016 remains the full vector benchmark.
- Latency is wall-clock on one machine; it is a regression signal, not a service-level guarantee.
- Only integer-point synthetic data and one synthetic raster fixture are measured.

