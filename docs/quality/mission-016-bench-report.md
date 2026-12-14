# Mission 016 vector benchmark

Generated: 2026-12-14T05:05:23Z

Synthetic deterministic data only. No real dataset, licence or measurement is involved.

## Environment

- Platform: Windows-11-10.0.26300-SP0
- Python: 3.14.5
- CPUs: 8
- PostgreSQL: PostgreSQL 16.10, compiled by Visual C++ build 1944, 64-bit
- PostGIS: POSTGIS="3.7.0 3.7.0" [EXTENSION] PGSQL="160" GEOS="3.15.1-CAPI-1.21.2" PROJ="9.
- Settings: {"effective_cache_size": "524288", "maintenance_work_mem": "65536", "max_parallel_workers_per_gather": "2", "random_page_cost": "4", "shared_buffers": "16384", "work_mem": "4096"}

## Method

Synthetic deterministic features near 20 E 60 N. Latency is median and p95 of repeated executions; `first_ms` is the first execution after ANALYZE and represents a statement-cold run, not an operating-system cache reset. No real dataset, licence or measurement is involved.

## Results

| Profile | Features | Stage ms | Validate ms | BBox p95 ms | Attribute p95 ms | Page p95 ms | Intersects join p95 ms | Candidates | Nearest p95 ms | Tile p95 ms | Tile features | Tile bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| points-simple/1000 | 1000 | 672.52 | 14.85 | 2.6 | 3.96 | 17.5 | 29.4 | 1000 | 30.5 | 4.64 | 1000 | 46492 |
| points-simple/10000 | 10000 | 5034.19 | 76.71 | 2.68 | 29.82 | 22.09 | 85.95 | 10050 | 32.7 | 74.0 | 9800 | 450280 |
| points-simple/100000 | 100000 | 48894.02 | 309.69 | 5.9 | 172.03 | 80.75 | 153.73 | 64381 | 92.29 | 154.85 | 20000 | 936074 |
| points-simple/200000 | 200000 | 108371.81 | 667.78 | 7.97 | 332.26 | 119.32 | 304.86 | 91304 | 130.98 | 194.65 | 20000 | 936127 |
| points-simple/500000 | 500000 | 280713.93 | 1712.28 | 7.74 | 733.5 | 167.42 | 482.45 | 144228 | 168.3 | 213.58 | 20000 | 936048 |
| points-dense/1000 | 1000 | 837.73 | 11.74 | 3.22 | 4.13 | 2.68 | 268.96 | 1000 | 263.36 | 9.68 | 1000 | 76438 |
| points-dense/10000 | 10000 | 6340.35 | 216.85 | 4.44 | 331.84 | 240.64 | 351.34 | 10050 | 267.05 | 89.55 | 9800 | 758237 |
| points-dense/100000 | 100000 | 63838.78 | 514.36 | 6.81 | 429.98 | 274.63 | 449.44 | 64381 | 386.84 | 326.03 | 20000 | 1567785 |
| polygons-simple/1000 | 1000 | 940.76 | 16.39 | 4.4 | 11.14 | 3.4 | 326.39 | 1161 |  | 14.84 | 315 | 17652 |
| polygons-complex/1000 | 1000 | 1415.97 | 17.4 | 4.24 | 8.5 | 2.39 | 319.82 | 1072 |  | 60.74 | 315 | 47866 |
| lines/1000 | 1000 | 1543.37 | 14.63 | 1.94 | 10.4 | 3.96 | 369.84 | 60 |  | 1.71 | 14 | 1420 |
| polygons-simple/10000 | 10000 | 6236.35 | 286.07 | 4.57 | 388.19 | 285.66 | 386.94 | 1892 |  | 20.0 | 462 | 25870 |
| polygons-complex/10000 | 10000 | 12368.59 | 348.6 | 6.99 | 340.3 | 287.69 | 381.08 | 1730 |  | 107.19 | 471 | 71299 |
| lines/10000 | 10000 | 10394.92 | 286.97 | 7.95 | 326.5 | 306.46 | 392.82 | 60 |  | 1.45 | 14 | 1423 |

## Query plans

| Profile | BBox nodes | BBox index | BBox seq scans | Join nodes | Join index | Join shared hit / read blocks |
| --- | --- | --- | ---: | --- | --- | --- |
| points-simple/1000 | Bitmap Heap Scan, Bitmap Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 3302 / 0 |
| points-simple/10000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 5204 / 0 |
| points-simple/100000 | Bitmap Heap Scan, Bitmap Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 19660 / 0 |
| points-simple/200000 | Bitmap Heap Scan, Bitmap Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 44045 / 0 |
| points-simple/500000 | Bitmap Heap Scan, Bitmap Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 81322 / 0 |
| points-dense/1000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 81882 / 0 |
| points-dense/10000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 87402 / 0 |
| points-dense/100000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 121399 / 0 |
| polygons-simple/1000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 122596 / 0 |
| polygons-complex/1000 | Bitmap Heap Scan, BitmapAnd, Bitmap Index Scan, Bitmap Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 123490 / 0 |
| lines/1000 | Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 123583 / 0 |
| polygons-simple/10000 | Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 124809 / 0 |
| polygons-complex/10000 | Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 126083 / 0 |
| lines/10000 | Index Scan | ix_vector_source_feature_geom | 0 | Aggregate, Nested Loop, Index Scan, Index Scan | ix_vector_source_feature_geom, ix_vector_source_feature_source | 126143 / 0 |

## Ceiling checks

Every profile is compared with the configured absolute ceilings. A result above a
ceiling is listed here and in the JSON `failures` array; it is not hidden.

- Failures: 0

## Limits of this measurement

- Latency is wall-clock on one machine. It is comparable between runs with the same
  data and configuration; it is not a portable service-level guarantee.
- `first_ms` is a statement-cold run after ANALYZE. The operating-system page cache
  was not reset, so a truly cold read is not measured.
- A join that exceeds the query timeout is recorded as an error for that profile,
  with the limit named in the error code.

