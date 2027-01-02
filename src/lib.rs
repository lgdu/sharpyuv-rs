// SPDX-License-Identifier: BSD-3-Clause
//! SharpYUV conversion from RGB to planar YUV 4:2:0.
//!
//! The converter models bilinear chroma upsampling. It accepts RGB, BGR,
//! RGBA or separate planes through the same borrowed input. All strides
//! and steps count **samples**, including for `u16`.
//!
//! ```
//! use sharpyuv::{convert, Options, Rgb, Yuv420};
//! let pixels = [255u8, 0, 0,  0, 255, 0,  0, 0, 255];
//! let mut y = [0u8; 3];
//! let (mut u, mut v) = ([0u8; 2], [0u8; 2]);
//! let stats = convert(Rgb::packed(&pixels, 3, 1, 8)?,
//!     Yuv420::planar(&mut y, &mut u, &mut v, 3, 8), Options::default())?;
//! assert!((2..=4).contains(&stats.iterations));
//! # Ok::<(), sharpyuv::Error>(())
//! ```
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
mod avx2_detect;
mod engine;
mod gamma;
mod kernels;
mod matrix;
#[doc(hidden)]
pub use engine::convert_rgb8_rows;
pub use gamma::Transfer;
pub use matrix::{Matrix, Range};

/// The converter validates sizes and sample precision before writing any output.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Error {
    Dimensions,
    Depth,
    Layout,
    SampleRange,
    Matrix,
    UnsupportedBackend,
    Allocation,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::Dimensions => "image dimensions are zero or too large",
            Self::Depth => "invalid depth or storage type",
            Self::Layout => "a plane, stride or pixel step is too small",
            Self::SampleRange => "input exceeds declared bit depth",
            Self::Matrix => "invalid matrix coefficients",
            Self::UnsupportedBackend => "requested SIMD backend is not available",
            Self::Allocation => "cannot allocate conversion scratch space",
        })
    }
}
impl std::error::Error for Error {}

mod sealed {
    pub trait Sealed {}
    impl Sealed for u8 {}
    impl Sealed for u16 {}
}
/// Sample storage is `u8` at 8 bits and native-endian `u16` otherwise.
pub trait Sample: sealed::Sealed + Copy + Into<u16> {
    #[doc(hidden)]
    fn from_code(v: u16) -> Self;
}
impl Sample for u8 {
    fn from_code(v: u16) -> Self {
        v as u8
    }
}
impl Sample for u16 {
    fn from_code(v: u16) -> Self {
        v
    }
}

/// Source views start at the first red, green and blue samples, respectively.
/// For BGR or alpha-interleaved data, use different offsets into one buffer.
/// The last visible pixel does not need to be followed by padding.
#[derive(Clone, Copy, Debug)]
pub struct Rgb<'a, T> {
    pub channels: [&'a [T]; 3],
    pub width: usize,
    pub height: usize,
    pub depth: u8,
    pub step: usize,
    pub stride: usize,
}

impl<'a, T> Rgb<'a, T> {
    /// Tightly packed RGB, with no alpha or row padding.
    pub fn packed(data: &'a [T], width: usize, height: usize, depth: u8) -> Result<Self, Error> {
        let stride = width.checked_mul(3).ok_or(Error::Dimensions)?;
        let rgb = Self {
            channels: [
                data,
                data.get(1..).ok_or(Error::Layout)?,
                data.get(2..).ok_or(Error::Layout)?,
            ],
            width,
            height,
            depth,
            step: 3,
            stride,
        };
        rgb.check_layout()?;
        Ok(rgb)
    }
    /// Tightly packed single-component planes.
    pub fn planar(
        r: &'a [T],
        g: &'a [T],
        b: &'a [T],
        width: usize,
        height: usize,
        depth: u8,
    ) -> Self {
        Self {
            channels: [r, g, b],
            width,
            height,
            depth,
            step: 1,
            stride: width,
        }
    }

    // A strided view may stop just after its own final component.
    // Test both channel offsets and the complete length before treating
    // the first slice as a single packed RGB row. Layout is checked first.
    #[inline]
    fn packed_row(&self, offset: usize) -> Option<&'a [T]> {
        let [r, g, b] = self.channels;
        if self.step != 3
            || r.as_ptr().wrapping_add(1) != g.as_ptr()
            || r.as_ptr().wrapping_add(2) != b.as_ptr()
        {
            return None;
        }
        r[offset..].get(..3 * self.width)
    }

    fn check_layout(&self) -> Result<(), Error> {
        let (w, h) = (self.width, self.height);
        check_dimensions(w, h)?;
        let len = (w - 1)
            .checked_mul(self.step)
            .and_then(|x| x.checked_add(1))
            .ok_or(Error::Layout)?;
        if self.step == 0
            || !fits(
                self.channels.iter().map(|c| c.len()).min().unwrap(),
                self.stride,
                len,
                h,
            )
        {
            return Err(Error::Layout);
        }
        Ok(())
    }
}
fn check_dimensions(w: usize, h: usize) -> Result<(), Error> {
    if w == 0
        || h == 0
        || w >= i32::MAX as usize
        || h >= i32::MAX as usize
        || w.checked_mul(16).is_none()
    {
        return Err(Error::Dimensions);
    }
    Ok(())
}

fn fits(available: usize, stride: usize, width: usize, height: usize) -> bool {
    stride >= width && available >= width && (height - 1) <= (available - width) / stride
}

/// A mutable plane with row stride measured in elements.
#[derive(Debug)]
pub struct PlaneMut<'a, T> {
    pub data: &'a mut [T],
    pub stride: usize,
}

/// Caller-provided planar destination. U and V use ceiling half-dimensions.
#[derive(Debug)]
pub struct Yuv420<'a, T> {
    pub y: PlaneMut<'a, T>,
    pub u: PlaneMut<'a, T>,
    pub v: PlaneMut<'a, T>,
    pub depth: u8,
}

impl<'a, T> Yuv420<'a, T> {
    /// Tightly packed Y, Cb and Cr planes.
    pub fn planar(y: &'a mut [T], u: &'a mut [T], v: &'a mut [T], width: usize, depth: u8) -> Self {
        let stride = width.div_ceil(2);
        Self {
            y: PlaneMut {
                data: y,
                stride: width,
            },
            u: PlaneMut { data: u, stride },
            v: PlaneMut { data: v, stride },
            depth,
        }
    }
}

/// Runtime selection. An explicitly requested unsupported backend returns an error.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Backend {
    #[default]
    Auto,
    Scalar,
    Avx2,
    Neon,
}
impl Backend {
    /// The backend selected by `Auto` on this CPU.
    pub fn detect() -> Self {
        #[cfg(any(target_arch = "x86_64", target_arch = "x86"))]
        if avx2_detect::available() {
            return Self::Avx2;
        }
        #[cfg(target_arch = "aarch64")]
        if std::arch::is_aarch64_feature_detected!("neon") {
            return Self::Neon;
        }
        Self::Scalar
    }
}

/// Interpolation arithmetic for highly saturated, high-depth RGB input.
/// Independent of CPU dispatch. Either choice can run with SIMD or scalar code.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Arithmetic {
    /// Match the host's usual libsharpyuv build. On SSE2 hosts its vector
    /// interior adds the interpolated color to Y as a signed 16-bit value.
    #[default]
    Native,
    /// Use the original scalar C arithmetic, with a wide addition before clipping.
    Wide,
}

/// Select the conversion matrix, transfer characteristic and CPU path.
/// The default is the 8-bit WebP matrix, sRGB and automatic dispatch.
/// Use [Matrix::from_kr_kb] for 10/12-bit output offsets.
#[derive(Debug, Clone, Copy)]
pub struct Options {
    pub matrix: Matrix,
    pub transfer: Transfer,
    pub backend: Backend,
    pub arithmetic: Arithmetic,
}
impl Options {
    fn resolve_backend(self) -> Result<Backend, Error> {
        match self.backend {
            Backend::Auto => Ok(Backend::detect()),
            b if b == Backend::Scalar || b == Backend::detect() => Ok(b),
            _ => Err(Error::UnsupportedBackend),
        }
    }
}

impl Default for Options {
    fn default() -> Self {
        Self {
            matrix: Matrix::WEBP,
            transfer: Transfer::Srgb,
            backend: Backend::Auto,
            arithmetic: Arithmetic::Native,
        }
    }
}

/// Decisions made during one complete image conversion.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Stats {
    pub backend: Backend,
    /// Globally selected number of refinement rounds, from two to four.
    pub iterations: u8,
    /// Number of complete image sweeps, including any replay for convergence.
    pub passes: u8,
}

/// Convert RGB into planar 4:2:0, leaving row padding untouched.
///
/// Returns an error for invalid dimensions, layouts, sample values, matrix or
/// an unsupported backend. Use the same output depth to construct the matrix.
pub fn convert<I: Sample, O: Sample>(
    src: Rgb<'_, I>,
    dst: Yuv420<'_, O>,
    opts: Options,
) -> Result<Stats, Error> {
    if !matches!(src.depth, 8 | 10 | 12 | 16)
        || !matches!(dst.depth, 8 | 10 | 12)
        || (src.depth == 8) != (size_of::<I>() == 1)
        || (dst.depth == 8) != (size_of::<O>() == 1)
    {
        return Err(Error::Depth);
    }
    src.check_layout()?;
    for (p, width, height) in [
        (&dst.y, src.width, src.height),
        (&dst.u, src.width.div_ceil(2), src.height.div_ceil(2)),
        (&dst.v, src.width.div_ceil(2), src.height.div_ceil(2)),
    ] {
        if !fits(p.data.len(), p.stride, width, height) {
            return Err(Error::Layout);
        }
    }
    let backend = opts.resolve_backend()?;
    let matrix = opts.matrix.scaled(src.depth, dst.depth)?;
    if matches!(src.depth, 10 | 12) {
        let limit = 1u16 << src.depth;
        // An OR reduction retains every out-of-range bit and vectorizes
        // for packed RGB and planar rows. Do this before any output write.
        let valid = |data: &[I]| data.iter().fold(0u16, |bits, &x| bits | x.into()) < limit;
        for row in 0..src.height {
            let start = row * src.stride;
            let ok = if let Some(rgb) = src.packed_row(start) {
                valid(rgb)
            } else {
                src.channels.iter().all(|plane| {
                    let p = &plane[start..];
                    if src.step == 1 {
                        valid(&p[..src.width])
                    } else {
                        (0..src.width).all(|x| p[x * src.step].into() < limit)
                    }
                })
            };
            if !ok {
                return Err(Error::SampleRange);
            }
        }
    }
    engine::run(src, dst, matrix, opts.transfer, backend, opts.arithmetic)
}
