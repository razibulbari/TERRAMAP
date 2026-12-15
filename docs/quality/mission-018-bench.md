# Mission 018 correctness-regression performance baseline

Generated: 2026-12-15T09:41:02Z

Synthetic deterministic data only. No real dataset, licence or measurement is involved.

- PostgreSQL: PostgreSQL 16.4 (Debian 16.4-1.pgdg110+2) on x86_64-pc-linux-gnu, compiled by gcc (Debian 10.2.1-6) 10.2.1 20210110, 64-bit
- PostGIS: POSTGIS="3.4.3 e365945" [EXTENSION] PGSQL="160" GEOS="3.9.0-CAPI-1.16.2" PROJ="7.2.1 NETWORK_ENABLED=OFF URL_ENDPOINT=ht
- Python: 3.14.5 / CPUs: 8

## Vector profiles

| Profile | Features | Stage ms | BBox p95 | Attr p95 | Join p95 | Tile p95 | Area ms | Distance ms | Count ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| points/1000 | 1000 | 492.07 | 3.89 | 5.2 | 10.73 | 8.92 | 167.09 | 158.68 | 141.87 |
| points/10000 | 10000 | 4108.06 | 4.94 | 9.07 | 25.99 | 65.25 | 283.78 | 283.49 | 150.16 |
| points/100000 | 100000 | 47205.77 | 17.01 | 25.18 | 68.14 | 368.86 | 491.91 | 683.52 | 191.94 |
| points/200000 | 200000 | 93186.72 | 47.14 | 60.88 | 105.2 | 355.91 | 500.27 | 966.48 | 199.92 |

## Raster window statistics

- window_64x64: median 0.2 ms, p95 2.37 ms, valid pixels 4095, ceiling ok: True
- window_128x128: median 0.25 ms, p95 0.36 ms, valid pixels 16383, ceiling ok: True
- window_256x256: median 0.5 ms, p95 0.78 ms, valid pixels 65535, ceiling ok: True

## Mission 016 reference on the same machine

- points-simple/1000: `{"staging_ms": 672.52, "bbox_p95_ms": 2.6, "attribute_p95_ms": 3.96, "join_p95_ms": 29.4, "tile_p95_ms": 4.64}`
- points-simple/10000: `{"staging_ms": 5034.19, "bbox_p95_ms": 2.68, "attribute_p95_ms": 29.82, "join_p95_ms": 85.95, "tile_p95_ms": 74.0}`
- points-simple/100000: `{"staging_ms": 48894.02, "bbox_p95_ms": 5.9, "attribute_p95_ms": 172.03, "join_p95_ms": 153.73, "tile_p95_ms": 154.85}`
- points-simple/200000: `{"staging_ms": 108371.81, "bbox_p95_ms": 7.97, "attribute_p95_ms": 332.26, "join_p95_ms": 304.86, "tile_p95_ms": 194.65}`

## Ceiling checks and limits

- Failures: 0
- Geometry-writing `buffer_geodesic` is measured only at 1 000 and 10 000 points and
  is skipped above that size; Mission 016 remains the full vector benchmark.
- Latency is wall-clock on one machine; it is a regression signal, not a service-level guarantee.
- Only integer-point synthetic data and one synthetic raster fixture are measured.

