# Mission 012 quality report — Rust spatial engine

**Date:** 2026-12-13
**Decision:** the Rust accelerator is implemented, verified and **kept opt-in**.
NumPy stays the default. ADR-013 records why.

## 1. What was delivered

| Deliverable | Where |
|---|---|
| Rust processing module | `backend/rust/terramap-spatial/src/lib.rs` |
| PyO3 bindings | same file |
| Python integration | `backend/app/modules/ingestion/accelerator.py`, dispatch in `raster_ops.py` |
| Rust unit tests | 11, inside the crate |
| Python tests | `backend/tests/unit/test_rust_engine.py`, 40 tests |
| Baseline and comparative benchmarks | `backend/scripts/mission012_bench.py`, `docs/quality/mission-012-bench.json` |
| GDAL reference comparison | `backend/scripts/mission012_gdal.py`, `docs/quality/mission-012-gdal.json` |
| Dependency and packaging assessment | ADR-013, `docs/rust-engine.md` §7 and §9 |
| Build instructions | `docs/rust-engine.md` §7 |
| Operation matrix | `docs/rust-engine.md` §4 |
| ADR | `docs/adr/ADR-013-rust-accelerator.md` |
| Register | `docs/verification-tasks.md` section K |

## 2. Baseline first

The Mission 011 path was profiled before any Rust was written, so the slow part
was not assumed:

| Part | Cost (one 256 × 256 window, LZW tiled file) |
|---|---|
| Decode, one 256-pixel tile | 0.86 ms |
| NumPy statistics on the decoded block | 0.90 ms |
| Mask over 1 048 576 elements | 22.6 ms |
| float64 conversion inside the NumPy path, 4 194 304 float32 samples | 98 304 KiB traced |

The statistics path was slow for a specific, fixable reason: every input is
widened to float64 before the reduction, which allocates a full copy. That is what
the Rust kernel removes. The decoder was not slow for a Python reason: it is
already NumPy plus small Python loops, and GDAL is 10–90× faster at decoding, not
because of Python.

## 3. Numerical verification

- Eight data types compared with the NumPy reference on random data: counts,
  minimum and maximum exact; mean, deviation, sum and sum of squares within 1e-9
  relative.
- Measured worst case over the benchmark sizes: **2.0 × 10⁻¹⁶ relative**, i.e.
  floating-point noise.
- NoData, NaN, infinity, all-NoData windows, empty buffers, uint32 maxima,
  negative int16, strided and reversed views, concurrent calls, repeated calls.
- The caller's buffer is compared before and after a call and is unchanged.
- Unsupported types (`complex128`, `bool`) raise
  `RASTER_STATISTICS_DTYPE_UNSUPPORTED`; they are never converted silently.

## 4. Performance, including the bad cases

| Case | NumPy | Rust | Result |
|---|---|---|---|
| 256 elements | 0.014 ms | 0.014 ms | equal |
| 4 096 elements | 0.029 ms | 0.045 ms | **Rust 1.6× slower** |
| 65 536 elements | 0.47–1.15 ms | 0.55–0.58 ms | mixed, 0.8–2.1× |
| 1 048 576 elements | 15.9–18.2 ms | 11.0–11.1 ms | Rust 1.4–1.7× faster |
| 4 194 304 elements | 60.9–68.7 ms | 42.2–44.3 ms | Rust 1.3–1.6× faster |
| Mask, 1 048 576 elements | 22.6 ms | 15.2 ms | Rust 1.5× faster |
| Strided view, 524 288 values | 9.90 ms | 6.31 ms | Rust 1.6× faster, after one explicit copy |
| Working set, large call | 0 KiB delta | 0 KiB delta | both reuse the input buffer |
| Traced allocation, 4 M float64 | 98 304 KiB | 1 KiB | the copy is gone |

The small cases are slower, and they are reported as such. The cross-over is
around 65 536 elements.

Against GDAL, on a 512 × 512 uint16 COG: GDAL statistics 1.17 ms, GDAL read plus
NumPy statistics 3.21 ms, our decode plus NumPy statistics 4.17 ms. Our decode is
slower than GDAL's, and that gap is larger than anything the statistics kernel
gains. Rust is the wrong tool for that gap; a codec library is the right one.

## 5. Incidents found during the mission

1. **Mask complement selected NoData.** The NumPy reference counted NoData pixels
   in `selected` when `outside=True`, while its statistics excluded them. The Rust
   implementation disagreed, which exposed the bug. Both paths now exclude NoData
   from the complement, and a regression test pins it. This is a behaviour change
   in the reference, recorded here rather than hidden.
2. **Infinity became NaN.** Neumaier compensation turns `inf - inf` into NaN, so a
   window containing infinity reported a NaN mean. The accumulator now falls back
   to plain addition for non-finite values, and a test covers it.
3. **GDAL statistics were cached.** The first GDAL measurement returned 0.003 ms
   because GDAL keeps statistics per dataset handle and writes a sidecar file.
   Every measurement now opens a fresh handle with `GDAL_PAM_ENABLED=NO`, and the
   sidecar files were deleted. The first attempt was discarded, not reported.

## 6. Footprint and packaging

| Item | Value |
|---|---|
| rustc / cargo | 1.100.1 / 1.100.1, `stable-x86_64-pc-windows-gnu` |
| PyO3 / numpy crate / ndarray | 0.29.3 / 0.29.0 / 0.17.2 |
| maturin | 1.16.0 |
| Crate dependencies | 24 crates, all pinned in `Cargo.lock` |
| Extension file | 2 142 186 bytes |
| Wheel | 740 257 bytes (`cp314-cp314-win_amd64`) |
| Cold import | 3.0 ms |
| Build time, clean | about 30 s on this machine |
| Repository additions | source, manifests, `Cargo.lock`; no binaries |

## 7. Tests

| Suite | Result |
|---|---|
| `cargo test --release` | 11 passed |
| `pytest tests/unit` | 229 passed, 11 skipped (OGC sample absent) |
| Mission 011 raster tests | unchanged and passing |
| `test_rust_engine.py` without the extension | skips, suite still passes |

The integration suite could not be run: no PostgreSQL instance was available in
this session, and Docker is not installed. No database code was changed by this
mission.

## 8. Decision

Rust is **not** a production dependency by default. It is correct, it removes a
98 MB temporary, and it is 1.3–1.7× faster exactly where the NumPy path is
wasteful — but a typical single window spends its time in the decoder, not in the
statistics kernel, and the toolchain cost applies to every build environment.
ADR-013 names what would change this: a pipeline that summarises many large
windows or bands, or a route that needs it.

## 9. Open items

1. No CI job builds or tests the extension.
2. No HTTP route exposes window statistics, so the accelerator has no request-path
   user yet.
3. One-pass multi-band is float64 only.
4. `float16` stays on the reference path.
5. The decode gap against GDAL is unchanged and is the next performance question,
   not a Rust question.
