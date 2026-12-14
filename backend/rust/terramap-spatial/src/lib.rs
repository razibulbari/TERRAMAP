//! Bounded numerical kernels for TERRAMAP raster windows.
//!
//! Scope: statistics over one or more bands of an already-decoded window, and
//! range-mask counting. The module does not decode TIFF, does not transform
//! coordinates and never touches the filesystem or the network.
//!
//! Every kernel reads the input once and writes only its own result. The caller
//! owns the buffer; this module borrows it and never writes to it. A
//! non-contiguous array is refused rather than copied, so the caller always knows
//! when a copy happens.
//!
//! Arithmetic is done in f64, which is what the Python reference does, and
//! integer samples are widened before use. Sums use Neumaier compensation. The
//! standard deviation is the population value (divisor N), computed in a second
//! pass over the valid values so that large offsets, such as projected
//! coordinates, do not lose their spread.

use numpy::PyReadonlyArrayDyn;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyModule;

/// A numeric raster sample that can be summarised without losing its meaning.
pub trait Sample: Copy {
    fn to_f64(self) -> f64;
    fn is_nan(self) -> bool;
}

macro_rules! integer_sample {
    ($type:ty) => {
        impl Sample for $type {
            #[inline]
            fn to_f64(self) -> f64 {
                self as f64
            }
            #[inline]
            fn is_nan(self) -> bool {
                false
            }
        }
    };
}

integer_sample!(u8);
integer_sample!(u16);
integer_sample!(u32);
integer_sample!(i8);
integer_sample!(i16);
integer_sample!(i32);

impl Sample for f32 {
    #[inline]
    fn to_f64(self) -> f64 {
        self as f64
    }
    #[inline]
    fn is_nan(self) -> bool {
        f32::is_nan(self)
    }
}

impl Sample for f64 {
    #[inline]
    fn to_f64(self) -> f64 {
        self
    }
    #[inline]
    fn is_nan(self) -> bool {
        f64::is_nan(self)
    }
}

/// Compensated summation (Neumaier). It removes the drift a naive accumulator
/// shows on a million large values, at one addition of overhead.
#[derive(Clone, Copy)]
struct Sum {
    total: f64,
    compensation: f64,
}

impl Sum {
    fn new() -> Self {
        Sum {
            total: 0.0,
            compensation: 0.0,
        }
    }

    fn add(&mut self, value: f64) {
        let updated = self.total + value;
        // Compensation needs finite operands: inf - inf is NaN, and a NaN mean
        // would be a wrong answer rather than "the data has no finite mean".
        if !value.is_finite() || !updated.is_finite() {
            self.total = updated;
            self.compensation = 0.0;
            return;
        }
        if self.total.abs() >= value.abs() {
            self.compensation += (self.total - updated) + value;
        } else {
            self.compensation += (value - updated) + self.total;
        }
        self.total = updated;
    }

    fn value(&self) -> f64 {
        self.total + self.compensation
    }
}

/// One band of a window.
#[pyclass(frozen, from_py_object, module = "terramap_spatial")]
#[derive(Clone, Debug, PartialEq)]
pub struct Stats {
    #[pyo3(get)]
    total: u64,
    #[pyo3(get)]
    valid: u64,
    #[pyo3(get)]
    minimum: Option<f64>,
    #[pyo3(get)]
    maximum: Option<f64>,
    #[pyo3(get)]
    mean: Option<f64>,
    #[pyo3(get)]
    sum: Option<f64>,
    /// Sum of the squared sample values, the same field the NumPy reference
    /// reports.
    #[pyo3(get)]
    sum_of_squares: Option<f64>,
    #[pyo3(get)]
    stddev: Option<f64>,
}

impl Stats {
    fn empty(total: usize) -> Self {
        Stats {
            total: total as u64,
            valid: 0,
            minimum: None,
            maximum: None,
            mean: None,
            sum: None,
            sum_of_squares: None,
            stddev: None,
        }
    }

    /// One pass over the kept values, then a second pass for the spread.
    fn from_values(total: usize, kept: &[f64]) -> Self {
        if kept.is_empty() {
            return Stats::empty(total);
        }
        let mut sum = Sum::new();
        let mut squares = Sum::new();
        let mut minimum = f64::INFINITY;
        let mut maximum = f64::NEG_INFINITY;
        for value in kept {
            sum.add(*value);
            squares.add(*value * *value);
            if *value < minimum {
                minimum = *value;
            }
            if *value > maximum {
                maximum = *value;
            }
        }
        let mean = sum.value() / kept.len() as f64;
        let mut centred = Sum::new();
        for value in kept {
            let delta = value - mean;
            centred.add(delta * delta);
        }
        let centred = centred.value();
        Stats {
            total: total as u64,
            valid: kept.len() as u64,
            minimum: Some(minimum),
            maximum: Some(maximum),
            mean: Some(mean),
            sum: Some(sum.value()),
            sum_of_squares: Some(squares.value()),
            stddev: Some((centred / kept.len() as f64).sqrt()),
        }
    }
}

/// Collect the valid values of a band, in order.
fn filter<T: Sample>(values: &[T], nodata: Option<f64>) -> Vec<f64> {
    fn invalid(value: f64, nodata: Option<f64>) -> bool {
        if value.is_nan() {
            return true;
        }
        match nodata {
            Some(marker) if marker.is_nan() => false,
            Some(marker) => value == marker,
            None => false,
        }
    }
    let mut kept = Vec::with_capacity(values.len());
    for value in values {
        let widened = value.to_f64();
        if !invalid(widened, nodata) {
            kept.push(widened);
        }
    }
    kept
}

fn statistics_slice<T: Sample>(values: &[T], nodata: Option<f64>) -> Stats {
    let kept = filter(values, nodata);
    Stats::from_values(values.len(), &kept)
}

/// Statistics for every band of an interleaved (pixels, bands) window.
fn statistics_planes<T: Sample>(
    values: &[T],
    pixels: usize,
    bands: usize,
    nodata: Option<f64>,
) -> Vec<Stats> {
    let mut results = Vec::with_capacity(bands);
    let mut kept: Vec<f64> = Vec::with_capacity(pixels);
    for band in 0..bands {
        kept.clear();
        for pixel in 0..pixels {
            let widened = values[pixel * bands + band].to_f64();
            let invalid = widened.is_nan()
                || match nodata {
                    Some(marker) if marker.is_nan() => false,
                    Some(marker) => widened == marker,
                    None => false,
                };
            if !invalid {
                kept.push(widened);
            }
        }
        results.push(Stats::from_values(pixels, &kept));
    }
    results
}

/// One range mask over one band.
#[pyclass(frozen, from_py_object, module = "terramap_spatial")]
#[derive(Clone, Debug, PartialEq)]
pub struct MaskResult {
    #[pyo3(get)]
    selected: u64,
    #[pyo3(get)]
    excluded: u64,
    #[pyo3(get)]
    statistics: Stats,
}

fn mask_slice<T: Sample>(
    values: &[T],
    minimum: Option<f64>,
    maximum: Option<f64>,
    outside: bool,
    nodata: Option<f64>,
) -> MaskResult {
    let mut selected: Vec<f64> = Vec::new();
    let mut excluded = 0u64;
    for value in values {
        let widened = value.to_f64();
        let invalid = widened.is_nan()
            || match nodata {
                Some(marker) if marker.is_nan() => false,
                Some(marker) => widened == marker,
                None => false,
            };
        let mut inside = !invalid;
        if let Some(low) = minimum {
            inside = inside && widened >= low;
        }
        if let Some(high) = maximum {
            inside = inside && widened <= high;
        }
        if outside {
            inside = !inside && !invalid;
        }
        if inside {
            selected.push(widened);
        } else {
            excluded += 1;
        }
    }
    MaskResult {
        selected: selected.len() as u64,
        excluded,
        statistics: Stats::from_values(values.len(), &selected),
    }
}

/// Borrow a C-contiguous slice and run the kernel on it without holding the GIL.
///
/// The borrow lives for the length of the call only. Nothing is copied: a
/// non-contiguous array is refused, and the Python layer decides whether to make
/// a contiguous copy and says so.
fn run<T, R>(
    py: Python<'_>,
    array: PyReadonlyArrayDyn<'_, T>,
    name: &str,
    work: impl FnOnce(&[T]) -> R + Send,
) -> PyResult<R>
where
    T: Sample + numpy::Element + Sync,
    R: Send,
{
    let slice = match array.as_slice() {
        Ok(slice) => slice,
        Err(_) => {
            return Err(PyValueError::new_err(format!(
                "{name} must be C-contiguous; pass np.ascontiguousarray(array) or a contiguous slice"
            )))
        }
    };
    Ok(py.detach(move || work(slice)))
}

/// A macro keeps one implementation per sample type, so an unsupported dtype
/// is rejected by the dispatcher rather than converted somewhere.
macro_rules! typed_statistics {
    ($name:ident, $type:ty) => {
        #[pyfunction]
        #[pyo3(signature = (values, nodata=None, ignore_nodata=true))]
        fn $name(
            py: Python<'_>,
            values: PyReadonlyArrayDyn<'_, $type>,
            nodata: Option<f64>,
            ignore_nodata: bool,
        ) -> PyResult<Stats> {
            let marker = if ignore_nodata { nodata } else { None };
            run(py, values, "values", move |slice| statistics_slice(slice, marker))
        }
    };
}

typed_statistics!(band_statistics_u8, u8);
typed_statistics!(band_statistics_u16, u16);
typed_statistics!(band_statistics_u32, u32);
typed_statistics!(band_statistics_i8, i8);
typed_statistics!(band_statistics_i16, i16);
typed_statistics!(band_statistics_i32, i32);
typed_statistics!(band_statistics_f32, f32);

/// Statistics for a float64 band. The name is the plain one because float64 is
/// the type the Python layer uses for masks and for the general case.
#[pyfunction]
#[pyo3(signature = (values, nodata=None, ignore_nodata=true))]
fn band_statistics(
    py: Python<'_>,
    values: PyReadonlyArrayDyn<'_, f64>,
    nodata: Option<f64>,
    ignore_nodata: bool,
) -> PyResult<Stats> {
    let marker = if ignore_nodata { nodata } else { None };
    run(py, values, "values", move |slice| statistics_slice(slice, marker))
}

/// Statistics for every band of an interleaved (pixels, bands) window.
#[pyfunction]
#[pyo3(signature = (values, band_count, nodata=None, ignore_nodata=true))]
fn bands_statistics_f64(
    py: Python<'_>,
    values: PyReadonlyArrayDyn<'_, f64>,
    band_count: usize,
    nodata: Option<f64>,
    ignore_nodata: bool,
) -> PyResult<Vec<Stats>> {
    if band_count == 0 {
        return Err(PyValueError::new_err("band_count must be at least 1"));
    }
    let length: usize = values.as_array().len();
    if length % band_count != 0 {
        return Err(PyValueError::new_err(format!(
            "a buffer of {length} values cannot hold {band_count} whole bands"
        )));
    }
    let pixels = length / band_count;
    let marker = if ignore_nodata { nodata } else { None };
    run(py, values, "values", move |slice| {
        statistics_planes(slice, pixels, band_count, marker)
    })
}

/// Range mask over one band. `outside` selects the complement, as MaskRule does.
#[pyfunction]
#[pyo3(signature = (values, minimum=None, maximum=None, outside=false, nodata=None))]
fn mask_statistics_f64(
    py: Python<'_>,
    values: PyReadonlyArrayDyn<'_, f64>,
    minimum: Option<f64>,
    maximum: Option<f64>,
    outside: bool,
    nodata: Option<f64>,
) -> PyResult<MaskResult> {
    if let (Some(low), Some(high)) = (minimum, maximum) {
        if low > high {
            return Err(PyValueError::new_err(format!(
                "minimum {low} is greater than maximum {high}"
            )));
        }
    }
    run(py, values, "values", move |slice| {
        mask_slice(slice, minimum, maximum, outside, nodata)
    })
}

#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

/// Minimum element count before the GIL is released. Below it the hand-off
/// costs more than the work, and the benchmark shows that.
const GIL_RELEASE_THRESHOLD: usize = 65_536;

#[pyfunction]
fn gil_release_threshold() -> usize {
    GIL_RELEASE_THRESHOLD
}

#[pymodule]
fn terramap_spatial(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_function(wrap_pyfunction!(gil_release_threshold, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_u8, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_u16, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_u32, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_i8, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_i16, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_i32, m)?)?;
    m.add_function(wrap_pyfunction!(band_statistics_f32, m)?)?;
    m.add_function(wrap_pyfunction!(bands_statistics_f64, m)?)?;
    m.add_function(wrap_pyfunction!(mask_statistics_f64, m)?)?;
    m.add_class::<Stats>()?;
    m.add_class::<MaskResult>()?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counts_and_range() {
        let values = [1u8, 2, 0, 4];
        let stats = statistics_slice(&values, Some(0.0));
        assert_eq!(stats.total, 4);
        assert_eq!(stats.valid, 3);
        assert_eq!(stats.minimum, Some(1.0));
        assert_eq!(stats.maximum, Some(4.0));
        assert!((stats.mean.unwrap() - 7.0 / 3.0).abs() < 1e-15);
        assert_eq!(stats.sum_of_squares, Some(21.0));
    }

    #[test]
    fn all_nodata_is_empty_not_zero() {
        let values = [0u16, 0, 0];
        let stats = statistics_slice(&values, Some(0.0));
        assert_eq!(stats.valid, 0);
        assert!(stats.mean.is_none());
        assert!(stats.minimum.is_none());
    }

    #[test]
    fn nan_is_never_a_measurement() {
        let values = [1.0f64, f64::NAN, 3.0];
        let stats = statistics_slice(&values, None);
        assert_eq!(stats.valid, 2);
        assert_eq!(stats.mean, Some(2.0));
    }

    #[test]
    fn nan_nodata_value_is_handled() {
        let values = [1.0f32, f32::NAN];
        let stats = statistics_slice(&values, Some(f64::NAN));
        assert_eq!(stats.valid, 1);
    }

    #[test]
    fn infinity_is_kept_and_reported() {
        let values = [1.0f64, f64::INFINITY];
        let stats = statistics_slice(&values, None);
        assert_eq!(stats.valid, 2);
        assert_eq!(stats.maximum, Some(f64::INFINITY));
    }

    #[test]
    fn large_values_keep_their_spread() {
        let base = 5_000_000.0;
        let values: Vec<f64> = (0..5).map(|index| base + index as f64).collect();
        let stats = statistics_slice(values.as_slice(), None);
        assert_eq!(stats.mean, Some(base + 2.0));
        assert!((stats.stddev.unwrap() - 2.0_f64.sqrt()).abs() < 1e-9);
    }

    #[test]
    fn integer_samples_widen_without_overflow() {
        let values = [u32::MAX, u32::MAX];
        let stats = statistics_slice(&values, None);
        assert_eq!(stats.sum, Some(2.0 * u32::MAX as f64));
        let negative = [-32768i16, 32767];
        let stats = statistics_slice(&negative, None);
        assert_eq!(stats.minimum, Some(-32768.0));
        assert_eq!(stats.maximum, Some(32767.0));
    }

    #[test]
    fn separate_bands_are_summarised_separately() {
        let values = [1u8, 10, 3, 30, 5, 50];
        let stats = statistics_planes(&values, 3, 2, None);
        assert_eq!(stats.len(), 2);
        assert_eq!(stats[0].mean, Some(3.0));
        assert_eq!(stats[1].mean, Some(30.0));
    }

    #[test]
    fn mask_counts_and_excludes_nodata() {
        let values = [0.0f64, 5.0, 7.0, 0.0];
        let result = mask_slice(&values, Some(0.0), Some(10.0), false, Some(0.0));
        assert_eq!(result.selected, 2);
        assert_eq!(result.excluded, 2);
        assert_eq!(result.statistics.mean, Some(6.0));
    }

    #[test]
    fn inverted_mask_selects_the_complement() {
        let values = [1.0f64, 5.0, 9.0];
        let result = mask_slice(&values, Some(4.0), Some(6.0), true, None);
        assert_eq!(result.selected, 2);
        assert_eq!(result.statistics.minimum, Some(1.0));
    }

    #[test]
    fn an_empty_buffer_has_no_statistics() {
        let empty: [u8; 0] = [];
        let stats = statistics_slice(&empty, None);
        assert_eq!(stats.total, 0);
        assert!(stats.mean.is_none());
    }
}
