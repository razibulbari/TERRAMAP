# TERRAMAP — Rust spatial processing engine

Mission 012. This document describes the optional Rust accelerator: what it
computes, how to build it, how it is tested, and when it is used. The NumPy
implementation in `app/modules/ingestion/raster_ops.py` remains the reference.

Decision: `docs/adr/ADR-013-rust-accelerator.md`. Evidence:
`docs/quality/mission-012-bench.json`, `docs/quality/mission-012-gdal.json`,
`docs/quality/mission-012-report.md`.

## 1. Scope

| In scope | Out of scope |
|---|---|
| Band statistics over a decoded window | TIFF decoding, compression codecs |
| Multi-band statistics in one pass | CRS identification or transformation |
| Range-mask counting and statistics | File, network or database access |
| Numeric arrays through the buffer protocol | Rendering, tiling, publishing |

The module is an in-process extension built with PyO3 and packaged with maturin.
It is not a service, and it has no state.

## 2. Layout

```
backend/rust/terramap-spatial/
├── Cargo.toml          pyo3 0.29, numpy 0.29, cdylib
├── Cargo.lock          committed: reproducible dependency resolution
├── pyproject.toml       maturin build backend, module name terramap_spatial
└── src/lib.rs          kernels and Python bindings, with unit tests
```

Python side: `backend/app/modules/ingestion/accelerator.py`.

## 3. Python interface

| Function | Input | Output | Notes |
|---|---|---|---|
| `terramap_spatial.version()` | — | `str` | crate version |
| `band_statistics_u8/u16/u32/i8/i16/i32/f32/f64` | 1-D C-contiguous array | `Stats` | one function per supported type |
| `band_statistics` | 1-D float64 array | `Stats` | the float64 name without a suffix |
| `bands_statistics_f64` | 2-D float64 array and a band count | `list[Stats]` | one pass over all bands |
| `mask_statistics_f64` | array, minimum, maximum, outside, nodata | `MaskResult` | range with optional complement |
| `gil_release_threshold()` | — | `int` | element count above which the GIL is released |

`Stats` fields: `total`, `valid`, `minimum`, `maximum`, `mean`, `sum`,
`sum_of_squares`, `stddev`. `MaskResult` fields: `selected`, `excluded`,
`statistics`.

The application-facing layer is `accelerator.py`:

```python
from app.modules.ingestion import accelerator
accelerator.status()                    # availability, version, reason, path
accelerator.rust_band_statistics(values, nodata=0.0)
accelerator.rust_block_statistics(block)
accelerator.rust_mask_statistics(values, rule, nodata=None)
```

Selection is explicit. `raster_ops.band_statistics(..., backend="rust")` chooses
the accelerator for one call. The setting
`TERRAMAP_RASTER_STATISTICS_BACKEND=rust` chooses it for the deployment. The
default is `numpy`, and a request for `rust` that cannot be served raises
`RASTER_ACCELERATOR_UNAVAILABLE`; there is no silent fallback.

## 4. Operation matrix

| Data type | Statistics | Multi-band | Mask |
|---|---|---|---|
| uint8, uint16, uint32 | yes | via per-band calls | yes, after an explicit float64 conversion |
| int8, int16, int32 | yes | via per-band calls | yes, as above |
| float32, float64 | yes | yes, float64 only in one pass | yes |
| float16, bool, complex, datetime | refused: `RASTER_STATISTICS_DTYPE_UNSUPPORTED` | refused | refused |
| C-contiguous array | yes, no copy | yes | yes |
| Strided or reversed array | accepted by the Python layer, which makes one explicit contiguous copy | same | same |
| Not writeable | yes, the buffer is only read | yes | yes |
| Empty buffer | `total = 0`, all other fields `None` | same | same |
| All-NoData window | `valid = 0`, all other fields `None` | same | `selected = 0` |
| NaN sample | never counted as valid | same | same |
| Infinity | counted, and reported as `inf` | same | same |

NoData is matched by value after widening to float64, which is exactly what the
NumPy reference does, so a nodata marker that a float64 cannot represent exactly
behaves the same in both paths. A nodata marker of `nan` is matched with `isnan`.

The mask complement never selects NoData or NaN. This was corrected in both paths
during Mission 012 and is pinned by a regression test.

## 5. Numerical contract

- Every sum is computed in f64 with Neumaier compensation, and falls back to plain
  addition when an operand is infinite, so `inf` is reported as `inf` rather than
  as `nan`.
- The standard deviation is the population value (divisor N), from a second pass
  over the valid values. A large offset, such as a projected coordinate near
  5 million, therefore keeps its spread.
- Measured agreement with NumPy: maximum relative difference 2.0 × 10⁻¹⁶ for mean
  and standard deviation over the benchmark sizes. The tests use a relative
  tolerance of 1e-9, which leaves room for a different summation order.
- Counts, minimum and maximum are exact.
- Integer samples are widened to f64 before use. The only integer arithmetic is
  counting, which cannot overflow on any buffer that can exist.

## 6. Memory and GIL

- The kernel borrows the caller's buffer. It never writes to it, and it never
  allocates a copy of the input. A non-contiguous array is refused by the kernel;
  the Python layer decides whether to copy and does so once.
- Above 65 536 elements the GIL is released with `py.detach`, so other Python
  threads can run during the computation. Below that the hand-off costs more than
  the work.
- There is no `unsafe` block in this crate. The borrow is a Rust slice, checked by
  the compiler, and the lifetime ends when the call returns.
- Concurrency is covered by a test that runs the kernel from four threads and
  compares every result with the single-threaded result.

## 7. Build from a clean checkout

Requirements:

- Python 3.12 or newer (this build: 3.14.5).
- A Rust toolchain. On Windows the `stable-x86_64-pc-windows-gnu` toolchain with
  the MSYS2 UCRT64 gcc on `PATH` was used: rustc 1.100.1, cargo 1.100.1.
- `maturin` 1.14 or newer in the application virtual environment.

```bash
# once per machine
curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
export PATH="$HOME/.cargo/bin:$PATH"

cd backend
.venv/Scripts/python -m pip install "maturin>=1.14,<2"

# build and install into the active virtual environment
cd rust/terramap-spatial
../../../.venv/Scripts/python -m maturin develop --release

# build a wheel for distribution
../../../.venv/Scripts/python -m maturin build --release --out ../../dist
```

The wheel is platform and Python specific (`cp314-cp314-win_amd64` here), because
the crate does not use the stable ABI. That is deliberate: the numpy crate ties
the build to the NumPy ABI anyway, and one wheel per deployment target is simpler
to verify than a stable-ABI wheel that must also match the NumPy runtime.

`Cargo.lock` is committed, so a rebuild resolves the same crate versions. The
`target/` directory and any `.pyd`, `.so` or wheel are ignored by git: no compiled
binary is committed.

### Linux

The same commands work with `stable-x86_64-unknown-linux-gnu` and a normal C
toolchain. `maturin build --release` then produces a
`manylinux`-compatible wheel if it is built on an old-enough glibc, as usual for
binary wheels. No source change is needed; the crate uses no platform-specific
API.

## 8. Tests

```bash
# Rust kernels, no Python involved
cd backend/rust/terramap-spatial && cargo test --release

# Python parity and error behaviour; skips when the extension is not built
cd backend && .venv/Scripts/python -m pytest -q tests/unit/test_rust_engine.py
```

The extension being absent is not a failure: `test_rust_engine.py` skips, and the
rest of the suite is unaffected, because the default backend is NumPy.

## 9. Packaging and CI

- `requirements.txt` does not mention the extension. It is optional, and a
  deployment that wants it installs the wheel from its own artifact store.
- A CI job that builds it would run, in order: install Rust, `maturin build
  --release`, `cargo test --release`, `pip install` the wheel, `pytest -q`.
  The job is not required for the rest of the suite, and this mission did not add
  one; `.github/` was not changed.
- Upgrade behaviour: the wheel is replaced, not patched. The version follows
  `Cargo.toml` and is reported by `accelerator.status()`.

## 10. Performance summary

Median of 7 calls, one process, one machine, release build. Full numbers in
`docs/quality/mission-012-bench.json`.

| Case | NumPy | Rust |
|---|---|---|
| 256 elements | 0.014 ms | 0.014 ms |
| 4 096 elements | 0.029 ms | 0.045 ms (slower) |
| 1 048 576 elements | 15.9–18.2 ms | 11.0–11.1 ms (1.4–1.7×) |
| 4 194 304 elements | 60.9–68.7 ms | 42.2–44.3 ms (1.3–1.6×) |
| Mask, 1 048 576 elements | 22.6 ms | 15.2 ms (1.5×) |
| Memory, 4 194 304 float64 | 98 304 KiB traced | 1 KiB traced |
| Cold import | — | 3.0 ms |
| Extension / wheel | — | 2.1 MB / 740 KB |

## 11. Limitations

1. The accelerator is not on any HTTP route, because no route serves raster
   statistics yet.
2. Multi-band in one pass is float64 only. Other types use one call per band,
   which is still allocation-free per band but pays the call overhead per band.
3. `float16` is not supported; NumPy supports it, so the reference remains the
   fallback for that type.
4. A strided array costs one explicit copy in the Python layer. The kernel refuses
   it rather than copying silently, but the copy still happens when the caller
   asks for it.
5. The wheel is Python-version specific, so a deployment needs one wheel per
   Python version it runs.
6. Only one machine and one compiler were measured. The ratios are stable across
   sizes but they are not a claim about another CPU.
7. No CI job builds or runs the extension. That is the next step if the module is
   ever turned on by default.
8. The module is experimental by decision, not by accident: see ADR-013 for the
   evidence and for what would change the decision.
