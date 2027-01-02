// SPDX-License-Identifier: BSD-3-Clause
//! Optional SharpYUV 0.4.2 C interface. No native dependency.
//! Raw pointers and byte strides are confined to this adapter.
#![allow(non_snake_case)]
#![deny(unsafe_op_in_unsafe_fn)]

mod cpu;
#[cfg(test)]
mod tests;

use sharpyuv::{Matrix, Options, Range, Rgb, Sample, Transfer, Yuv420, convert};
use std::ffi::{c_int, c_void};
use std::{ptr, slice};

const VERSION: c_int = 0x0004_0002;
static PRESETS: [Matrix; 5] = [
    Matrix::WEBP,
    Matrix::BT601_LIMITED,
    Matrix::BT601_FULL,
    Matrix::BT709_LIMITED,
    Matrix::BT709_FULL,
];

#[repr(C)]
pub struct SharpYuvColorSpace {
    kr: f32,
    kb: f32,
    depth: c_int,
    range: c_int,
}

#[repr(C)]
pub struct SharpYuvOptions {
    matrix: *const Matrix,
    transfer: c_int,
}

#[unsafe(no_mangle)]
pub extern "C" fn SharpYuvGetVersion() -> c_int {
    VERSION
}

#[unsafe(no_mangle)]
pub extern "C" fn SharpYuvGetConversionMatrix(kind: c_int) -> *const Matrix {
    PRESETS
        .get(kind as usize)
        .map_or(ptr::null(), ptr::from_ref)
}

/// # Safety
/// Non-null pointers must address a readable color space and writable matrix.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn SharpYuvComputeConversionMatrix(
    space: *const SharpYuvColorSpace,
    out: *mut Matrix,
) {
    if space.is_null() || out.is_null() {
        return;
    }
    // SAFETY: caller supplies valid, aligned objects.
    let s = unsafe { &*space };
    let Ok(bits) = u8::try_from(s.depth) else {
        return;
    };
    let range = if s.range == 1 {
        Range::Limited
    } else {
        Range::Full
    };
    if let Ok(m) = Matrix::from_kr_kb(s.kr, s.kb, bits, range) {
        // SAFETY: non-null output is writable by contract.
        unsafe {
            out.write(m);
        }
    }
}

/// # Safety
/// A non-null options pointer must address writable space. The matrix must
/// outlive every subsequent use of those options.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn SharpYuvOptionsInitInternal(
    matrix: *const Matrix,
    options: *mut SharpYuvOptions,
    version: c_int,
) -> c_int {
    if matrix.is_null() || options.is_null() || version >> 16 != VERSION >> 16 {
        return 0;
    }
    // SAFETY: options is writable by contract, with no prior contents required.
    unsafe {
        options.write(SharpYuvOptions {
            matrix,
            transfer: Transfer::Srgb as i32,
        })
    };
    1
}

struct Request {
    rgb: [*const c_void; 3],
    step: isize,
    stride: isize,
    input: u8,
    planes: [*mut c_void; 3],
    pitch: [isize; 3],
    output: u8,
    width: usize,
    height: usize,
    opts: Options,
}

fn buffer<T: Sample>(n: usize) -> Option<Vec<T>> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).ok()?;
    v.resize(n, T::from_code(0));
    Some(v)
}

fn valid_span(width: usize, height: usize, step: isize, stride: isize, unit: usize) -> bool {
    let Some(row) = (width - 1)
        .checked_mul(step.unsigned_abs())
        .and_then(|v| v.checked_add(unit))
    else {
        return false;
    };
    let Some(bytes) = (height - 1)
        .checked_mul(stride.unsigned_abs())
        .and_then(|v| v.checked_add(row))
    else {
        return false;
    };
    bytes <= isize::MAX as usize && (height == 1 || stride.unsigned_abs() >= row)
}

// SAFETY: execute has validated every byte span for an 8-to-8 request
// with step 4. The caller guarantees disjoint outputs and readable RGB.
unsafe fn argb8(q: &Request) -> Option<()> {
    let channels = q.rgb.map(|p| p.cast::<u8>());
    let pixel = |x: usize, y: usize| {
        let offset = y as isize * q.stride + x as isize * 4;
        // SAFETY: x and y are visible coordinates in the original image,
        // including on prediction and replay. No slice spans skipped bytes.
        channels.map(|p| unsafe { p.offset(offset).read() })
    };
    let (w, cw) = (q.width, q.width.div_ceil(2));
    sharpyuv::convert_rgb8_rows(
        q.width,
        q.height,
        pixel,
        |band, write| {
            let row = |k: usize, index: usize, len: usize| {
                // SAFETY: valid_span bounds the signed offset. Only visible
                // output bytes are initialized and borrowed. These four parts
                // are disjoint and their borrows expire before the next band.
                unsafe {
                    let p = q.planes[k].cast::<u8>().offset(index as isize * q.pitch[k]);
                    p.write_bytes(0, len);
                    slice::from_raw_parts_mut(p, len)
                }
            };
            let y = 2 * band;
            let top = row(0, y, w);
            let bottom = if y + 1 < q.height {
                row(0, y + 1, w)
            } else {
                &mut []
            };
            write([top, bottom, row(1, band, cw), row(2, band, cw)]);
        },
        q.opts,
    )
    .ok()?;
    Some(())
}

// SAFETY: the public entry point requires initialized, readable samples
// and non-overlapping writable destination planes for each addressed row.
unsafe fn execute<I: Sample, O: Sample>(q: &Request) -> Option<()> {
    let (w, h) = (q.width, q.height);
    let (cw, ch) = (w.div_ceil(2), h.div_ceil(2));
    let (si, so) = (size_of::<I>(), size_of::<O>());
    let widths = [w, cw, cw];
    let heights = [h, ch, ch];
    if q.step == 0
        || q.step % si as isize != 0
        || q.stride % si as isize != 0
        || !valid_span(w, h, q.step, q.stride, si)
        || (0..3).any(|k| {
            q.pitch[k] % so as isize != 0
                || !valid_span(widths[k], heights[k], so as isize, q.pitch[k], so)
        })
    {
        return None;
    }
    let n = w.checked_mul(h)?;
    let cn = cw.checked_mul(ch)?;
    if q.step == 4 && q.input == 8 && q.output == 8 {
        // SAFETY: byte spans checked above, storage guaranteed by caller.
        return unsafe { argb8(q) };
    }
    let step = q.step / si as isize;
    let stride = q.stride / si as isize;
    let offsets = q.rgb.map(|p| p.addr());
    let packed = step == 3
        && stride == 3 * w as isize
        && (offsets[0].abs_diff(offsets[1]) == si
            && offsets[1].abs_diff(offsets[2]) == si
            && offsets[0].abs_diff(offsets[2]) == 2 * si);
    let planar = step == 1 && stride == w as isize;
    let mut owned;
    let src = if (packed || planar) && q.rgb.iter().all(|p| p.cast::<I>().is_aligned()) {
        let len = (n - 1).checked_mul(step as usize)?.checked_add(1)?;
        // SAFETY: the declared packed or planar buffer has no gaps. A
        // component slice ends at its own final sample, even for BGR.
        let channels = q
            .rgb
            .map(|p| unsafe { slice::from_raw_parts(p.cast::<I>(), len) });
        Rgb {
            channels,
            width: w,
            height: h,
            step: step as usize,
            stride: stride as usize,
            depth: q.input,
        }
    } else {
        // In padded, bottom-up or interleaved-alpha images the skipped
        // bytes may be uninitialized. Copy only the three visible channels.
        owned = buffer::<I>(n.checked_mul(3)?)?;
        for (k, channel) in q.rgb.iter().enumerate() {
            for y in 0..h {
                for x in 0..w {
                    let offset = y as isize * stride + x as isize * step;
                    // SAFETY: valid_span bounded the signed offset and the
                    // caller guarantees this sample, including negative steps.
                    owned[k * n + y * w + x] =
                        unsafe { channel.cast::<I>().offset(offset).read_unaligned() };
                }
            }
        }
        Rgb::planar(
            &owned[..n],
            &owned[n..2 * n],
            &owned[2 * n..],
            w,
            h,
            q.input,
        )
    };
    let lens = [n, cn, cn];
    if (0..3)
        .all(|k| q.pitch[k] == (widths[k] * so) as isize && q.planes[k].cast::<O>().is_aligned())
    {
        let [y, u, v] = std::array::from_fn(|k| {
            let ptr = q.planes[k].cast::<O>();
            // SAFETY: disjoint output planes are tightly packed and large
            // enough. Initialize before materializing a mutable Rust slice.
            unsafe {
                ptr.write_bytes(0, lens[k]);
                slice::from_raw_parts_mut(ptr, lens[k])
            }
        });
        convert(src, Yuv420::planar(y, u, v, w, q.output), q.opts).ok()?;
    } else {
        let mut out = buffer::<O>(n.checked_add(cn.checked_mul(2)?)?)?;
        let (y, uv) = out.split_at_mut(n);
        let (u, v) = uv.split_at_mut(cn);
        convert(src, Yuv420::planar(y, u, v, w, q.output), q.opts).ok()?;
        for (k, plane) in [y, u, v].into_iter().enumerate() {
            for (row, samples) in plane.chunks_exact(widths[k]).enumerate() {
                // SAFETY: copy only initialized samples, using byte pointers
                // for unaligned output and leaving all padding untouched.
                unsafe {
                    let dst = q.planes[k].cast::<u8>().offset(row as isize * q.pitch[k]);
                    ptr::copy_nonoverlapping(samples.as_ptr().cast::<u8>(), dst, widths[k] * so);
                }
            }
        }
    }
    Some(())
}

/// # Safety
/// Input rows must contain readable RGB samples for the supplied dimensions
/// and byte strides. A packed RGB/BGR triple must belong to one allocation.
/// Output rows must be writable, disjoint, and must not alias the inputs.
/// Non-null options and matrix pointers must be aligned and readable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn SharpYuvConvertWithOptions(
    r: *const c_void,
    g: *const c_void,
    b: *const c_void,
    step: c_int,
    stride: c_int,
    rgb_bits: c_int,
    y: *mut c_void,
    ys: c_int,
    u: *mut c_void,
    us: c_int,
    v: *mut c_void,
    vs: c_int,
    yuv_bits: c_int,
    width: c_int,
    height: c_int,
    options: *const SharpYuvOptions,
) -> c_int {
    if [r, g, b].iter().any(|p| p.is_null())
        || [y, u, v].iter().any(|p| p.is_null())
        || !matches!(rgb_bits, 8 | 10 | 12 | 16)
        || !matches!(yuv_bits, 8 | 10 | 12)
        || !(1..i32::MAX).contains(&width)
        || !(1..i32::MAX).contains(&height)
        || options.is_null()
    {
        return 0;
    }
    // SAFETY: caller guarantees a valid options record if not null.
    let o = unsafe { &*options };
    if o.matrix.is_null() {
        return 0;
    }
    let Some(transfer) = Transfer::ALL
        .into_iter()
        .find(|&t| t as c_int == o.transfer)
    else {
        return 0;
    };
    // SAFETY: caller provides a valid matrix through options.
    let matrix = unsafe { *o.matrix };
    let req = Request {
        rgb: [r, g, b],
        step: step as isize,
        stride: stride as isize,
        input: rgb_bits as u8,
        planes: [y, u, v],
        pitch: [ys as isize, us as isize, vs as isize],
        output: yuv_bits as u8,
        width: width as usize,
        height: height as usize,
        opts: Options {
            matrix,
            transfer,
            ..cpu::options()
        },
    };
    std::panic::catch_unwind(|| {
        // SAFETY: the storage type follows the validated bit depths and
        // execute checks address arithmetic before forming views.
        unsafe {
            match (rgb_bits == 8, yuv_bits == 8) {
                (true, true) => execute::<u8, u8>(&req),
                (true, false) => execute::<u8, u16>(&req),
                (false, true) => execute::<u16, u8>(&req),
                (false, false) => execute::<u16, u16>(&req),
            }
        }
    })
    .ok()
    .flatten()
    .is_some() as c_int
}

/// # Safety
/// The same buffer requirements as [SharpYuvConvertWithOptions] apply.
/// A non-null matrix pointer must be aligned and readable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn SharpYuvConvert(
    r: *const c_void,
    g: *const c_void,
    b: *const c_void,
    step: c_int,
    stride: c_int,
    rgb_bits: c_int,
    y: *mut c_void,
    ys: c_int,
    u: *mut c_void,
    us: c_int,
    v: *mut c_void,
    vs: c_int,
    yuv_bits: c_int,
    width: c_int,
    height: c_int,
    matrix: *const Matrix,
) -> c_int {
    let options = SharpYuvOptions {
        matrix,
        transfer: Transfer::Srgb as i32,
    };
    // SAFETY: caller promises the same buffer and matrix contract.
    unsafe {
        SharpYuvConvertWithOptions(
            r, g, b, step, stride, rgb_bits, y, ys, u, us, v, vs, yuv_bits, width, height, &options,
        )
    }
}
