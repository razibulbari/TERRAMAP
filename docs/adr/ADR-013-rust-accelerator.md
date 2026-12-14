# ADR-013 — Rust accelerator for raster window statistics

- **Status:** Accepted (Mission 012) — experimental, opt-in
- **Date:** 2026-12-13
- **Amends:** ADR-012 (raster pixel access)
- **Evidence:** `docs/quality/mission-012-bench.json`,
  `docs/quality/mission-012-gdal.json`, `docs/quality/mission-012-report.md`,
  `docs/rust-engine.md`

## Context

Mission 011 computes window statistics in NumPy. NumPy widens every input to
float64 first, so a 4-million-pixel float32 window costs a 32 MB temporary and
98 MB of traced allocation. A compiled kernel could avoid that copy and run
faster. Mission 012 asked whether Rust earns a place, and under what conditions.

The alternatives were considered before choosing PyO3 and maturin:

| Option | Verdict |
|---|---|
| PyO3 plus maturin | chosen: mature bindings, `py.detach` releases the GIL safely, wheels are reproducible from `Cargo.lock` |
| cffi plus a C shared library | needs a hand-written C ABI and a build step per platform; no buffer-protocol integration |
| Cython | still Python-version-specific builds, and the numeric loop would still be C with Python object overhead at the boundary |
| Numba | a new runtime dependency, a JIT warm-up, and no wheel to audit |
| Keep NumPy only | the measured copy costs 98 MB but time is 1.3–1.6× slower, not a blocker |

## Decision

**Ship the Rust module as an optional accelerator. NumPy stays the default and
the reference.**

1. The default backend is `numpy`. `TERRAMAP_RASTER_STATISTICS_BACKEND=rust` turns
   the accelerator on for a deployment.
2. There is no silent fallback. A missing or broken extension raises
   `RASTER_ACCELERATOR_UNAVAILABLE` with build instructions, and the application
   does not pretend the Rust path ran.
3. The kernel is bounded: band statistics, multi-band statistics and range-mask
   counting. It does not decode TIFF, transform coordinates, touch the
   filesystem, or allocate a copy of the input.
4. A change of default requires a further ADR with evidence from a representative
   workload. The evidence below does not support one yet.

## Evidence

Measured on Windows 11, Python 3.14.5, NumPy 2.5.5, rustc 1.100.1, PyO3 0.29.3,
numpy 0.29.0, maturin 1.16.0, release build, median of 7 calls after one warm-up:

| Metric | NumPy | Rust | Ratio |
|---|---|---|---|
| Statistics, 256 elements | 0.014 ms | 0.014 ms | 1.0× |
| Statistics, 4 096 elements | 0.029 ms | 0.045 ms | 0.63× (Rust slower) |
| Statistics, 65 536 elements | 0.47–1.15 ms | 0.55–0.58 ms | 0.8–2.1× |
| Statistics, 1 048 576 elements | 15.9–18.2 ms | 11.0–11.1 ms | 1.4–1.7× |
| Statistics, 4 194 304 elements | 60.9–68.7 ms | 42.2–44.3 ms | 1.3–1.6× |
| Mask over 1 048 576 elements | 22.6 ms | 15.2 ms | 1.49× |
| Strided float32 view, 524 288 values | 9.90 ms | 6.31 ms | 1.57× |
| Memory, 4 194 304 float64 | 98 304 KiB traced | 1 KiB traced | no copy |
| Numerical agreement | — | — | max relative difference 2.0 × 10⁻¹⁶ |
| Cold import | — | 3.0 ms | — |
| Extension file | — | 2.1 MB | — |
| Wheel | — | 740 KB | — |

The extension is 2.1 MB and the wheel 740 KB. A Rust toolchain (rustc 1.100,
cargo) is required to build it; it is not needed to install the wheel.

## Why not the default

The end-to-end gain on one window is small, because decoding dominates:

| File | Decode | NumPy stats | Rust stats | Window |
|---|---|---|---|---|
| LZW, tiled 256 | 0.86 ms | 0.90 ms | 0.55 ms | 256 × 256 |
| LZW, tiled 256 | 0.86 ms | 0.07 ms | 0.15 ms | 128 × 128 |
| LZW, 512 × 384 | 3.85 ms | 2.9 ms | — | whole file |

A single 256 × 256 window of an LZW raster takes 0.86 ms to decode and 0.9 ms to
summarise. Rust saves about 0.3 ms there, which is not worth a toolchain for
every deployment. The gain matters when statistics repeat over many windows, over
several bands, or over large windows where the float64 copy dominates.

The GDAL reference shows the same picture. For a 512 × 512 COG, GDAL computes
statistics in 1.17 ms, our decoder plus NumPy statistics take 4.17 ms, and GDAL
read plus NumPy takes 3.21 ms. The gap is decode speed, not the statistics
kernel, and Rust does not address it.

## When to enable it

- A pipeline that summarises many large windows, or many bands, in one process.
- A deployment where the 32 MB temporary per float32 window is a real memory
  pressure.
- Not for the API request path today: no route serves raster statistics yet.

## Consequences

- The build gains a second toolchain. The wheel is reproducible from
  `Cargo.lock`, and `target/` must never be committed.
- Two numerical implementations of one operation must stay in agreement. The
  parity test covers eight data types, nodata, NaN, infinity, empty windows,
  strided input, concurrency and the mask, with an explicit tolerance; it runs
  only when the extension is present.
- The mask semantics were corrected in both paths during this mission: the
  complement of a range no longer selects nodata, which it used to do. A
  regression test pins it.
- If Mission 013 needs this on the request path, the decision must be revisited
  with a real workload, not with a microbenchmark.
