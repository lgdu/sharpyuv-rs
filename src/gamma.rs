// SPDX-License-Identifier: BSD-3-Clause
// Transfer definitions derived from sharpyuv_gamma.c, copyright 2022 Google Inc.
use crate::Error;
use std::sync::OnceLock;

/// Transfer characteristics with H.273 numeric identifiers.
/// As in SharpYUV, sRGB uses the original integer interpolation tables.
#[derive(Debug, Copy, Clone, PartialEq, Eq, Default)]
#[repr(u8)]
pub enum Transfer {
    Bt709 = 1,
    Bt470M = 4,
    Bt470Bg = 5,
    Bt601 = 6,
    Smpte240 = 7,
    Linear = 8,
    Log100 = 9,
    Log100Sqrt10 = 10,
    Iec61966 = 11,
    Bt1361 = 12,
    #[default]
    Srgb = 13,
    Bt2020_10 = 14,
    Bt2020_12 = 15,
    Pq = 16,
    Smpte428 = 17,
    Hlg = 18,
}

impl Transfer {
    /// All transfer characteristics accepted by SharpYUV 0.4.2.
    pub const ALL: [Self; 16] = [
        Self::Bt709,
        Self::Bt470M,
        Self::Bt470Bg,
        Self::Bt601,
        Self::Smpte240,
        Self::Linear,
        Self::Log100,
        Self::Log100Sqrt10,
        Self::Iec61966,
        Self::Bt1361,
        Self::Srgb,
        Self::Bt2020_10,
        Self::Bt2020_12,
        Self::Pq,
        Self::Smpte428,
        Self::Hlg,
    ];
}

/// The usual linear-light domain fits in a u16. Linear and SMPTE 428
/// instead use their own, respectively smaller and larger, domains.
pub(crate) const LEVELS: usize = 1 << 16;

/// Cache only used combinations. All luminance weights are positive, so
/// the maximum forward entry bounds the reachable inverse domain.
pub(crate) struct Tables {
    pub linear: Vec<i32>,
    pub gamma: Vec<u16>,
}
static CACHE: [[OnceLock<Tables>; 3]; 19] = [const { [const { OnceLock::new() }; 3] }; 19];

pub(crate) fn tables(t: Transfer, bits: u8) -> Result<&'static Tables, Error> {
    let curve = match t {
        Transfer::Bt601
        | Transfer::Bt2020_10
        | Transfer::Bt2020_12
        | Transfer::Iec61966
        | Transfer::Bt1361 => Transfer::Bt709,
        _ => t,
    };
    let cell = &CACHE[curve as usize][((bits - 10) / 2) as usize];
    if let Some(value) = cell.get() {
        return Ok(value);
    }
    let mut linear = Vec::new();
    let mut gamma = Vec::new();
    let max = (1usize << bits) - 1;
    linear
        .try_reserve_exact(max + 1)
        .map_err(|_| Error::Allocation)?;
    if curve == Transfer::Srgb {
        linear.extend((0..=max).map(|v| srgb_linear(v, bits)));
        // Complete the last interval too. The engine can now index by a
        // full u16, and the hot loop needs no variable-length bounds test.
        gamma
            .try_reserve_exact(LEVELS)
            .map_err(|_| Error::Allocation)?;
        gamma.resize(LEVELS, 0);
        fill_srgb(bits, &mut gamma);
    } else if curve == Transfer::Linear {
        linear.extend(0..=max as i32);
        gamma
            .try_reserve_exact(max + 1)
            .map_err(|_| Error::Allocation)?;
        gamma.extend(0..=max as u16);
    } else {
        linear.extend((0..=max).map(|v| round(decode(curve, v as f32 / max as f32) * 65535.)));
        let end = (*linear.iter().max().unwrap()) as usize;
        gamma
            .try_reserve_exact(end + 1)
            .map_err(|_| Error::Allocation)?;
        gamma
            .extend((0..=end).map(|v| round(encode(curve, v as f32 / 65535.) * max as f32) as u16));
    }
    // On a first-call race either identical set of immutable tables suffices.
    Ok(cell.get_or_init(|| Tables { linear, gamma }))
}

pub(crate) fn fill_srgb(bits: u8, gamma: &mut [u16]) {
    debug_assert_eq!(gamma.len(), LEVELS);
    let drop = 16 - bits;
    for (row, pair) in gamma.chunks_exact_mut(128).zip(SRGB_INVERSE.windows(2)) {
        // Upstream truncates each knot BEFORE interpolating.
        let a = pair[0] >> drop;
        let slope = (pair[1] >> drop) - a;
        for (i, value) in row.iter_mut().enumerate() {
            *value = (a + ((slope * i as i32 + 64) >> 7)) as u16;
        }
    }
}

include!("knots.rs");

// The 10- and 12-bit domains are exact subsets of the 14-bit domain.
// Scaling the knot fraction and the rounding bias by the same power of
// two preserves every interpolation result. One 32 KiB table serves all
// three precisions without any per-image initialization.
// The final guard word lets an AVX2 gather read a pair of u16s at
// index 16383. Only the low word of the pair is ever selected.
pub(crate) static FORWARD: [u16; 16385] = {
    let mut forward = [0; 16385];
    let mut code = 0;
    while code < 16384 {
        let i = code >> 4;
        let a = SRGB_FORWARD[i];
        let slope = SRGB_FORWARD[i + 1] - a;
        forward[code] = (a + ((slope * (code as i32 & 15) + 8) >> 4)) as u16;
        code += 1;
    }
    forward
};

#[inline(always)]
pub(crate) const fn srgb_linear(code: usize, bits: u8) -> i32 {
    debug_assert!(code < 1 << bits);
    FORWARD[(code << (14 - bits)) & 16383] as i32
}

// Two signed 16-bit factors for the upstream Q7 interpolation. The
// slope and the odd intercept both fit even at 14-bit working precision.
// Truncate the two knots before differencing, as required by SharpYUV.
const fn segments(bits: u8) -> [i32; 512] {
    let mut table = [0; 512];
    let mut i = 0;
    while i < table.len() {
        let a = SRGB_INVERSE[i] >> (16 - bits);
        let b = SRGB_INVERSE[i + 1] >> (16 - bits);
        assert!(b >= a && b - a <= i16::MAX as i32 && 2 * a < i16::MAX as i32);
        table[i] = ((2 * a + 1) << 16) | (b - a);
        i += 1;
    }
    table
}

pub(crate) static SEGMENTS: [[i32; 512]; 3] = [segments(10), segments(12), segments(14)];

// Sixteen consecutive codes fit in one word. Within a 128-code sRGB
// segment the ten-bit slope is at most 9. Every aligned group of 16
// starts with a numerator divisible by 16, so its initial remainder is
// at most 112. The last remainder before shifting is at most 112+15*9,
// less than 256. The sixteen outputs therefore have the form A, ..., A,
// A+1, ..., A+1. If k of them are A+1, the sum is 16*A+k. Adding the
// in-group position to the sum, then shifting by four, recovers the
// exact code. Subtract the group origin in advance to reduce hot work.
pub(crate) static INVERSE10: [u16; LEVELS / 16] = {
    let mut result = [0; LEVELS / 16];
    let mut i = 0;
    while i < result.len() {
        let segment = SEGMENTS[0][i / 8];
        let slope = segment & 65535;
        let first = (segment >> 16) * 64 + (i % 8 * 16) as i32 * slope;
        assert!(slope <= 9);
        let mut sum = 0;
        let mut pos = 0;
        while pos < 16 {
            sum += (first + pos * slope) >> 7;
            pos += 1;
        }
        result[i] = (sum as u16).wrapping_sub((i * 16) as u16);
        i += 1;
    }
    result
};

#[inline(always)]
pub(crate) fn srgb_gamma10(code: u16) -> u16 {
    INVERSE10[usize::from(code >> 4)].wrapping_add(code) >> 4
}

#[inline(always)]
pub(crate) fn srgb_gamma(code: u16, bits: u8) -> u16 {
    let segment = SEGMENTS[((bits - 10) / 2) as usize][usize::from(code >> 7)];
    let base = (segment >> 16) * 64;
    let slope = segment & 65535;
    ((base + slope * i32::from(code & 127)) >> 7) as u16
}

// The C implementation narrows each intermediate power from double to
// float, then adds half in float before taking the floor.
fn pow(x: f32, p: f32) -> f32 {
    (x as f64).powf(p as f64) as f32
}
fn round(x: f32) -> i32 {
    (x + 0.5).floor() as i32
}
const A: f32 = 0.099_296_82;
const LIMIT: f32 = 0.018_053_97;
const SMPTE_A: f32 = 0.111_572_2;
const SMPTE_LIMIT: f32 = 0.022_821_585;
const SCALE_428: f32 = 0.916_555_3;

// GCC contracts these expressions in its baseline AArch64 build, while
// generic x86-64 uses two roundings. Keep that choice independent of AVX2.
fn madd(a: f32, b: f32, c: f32) -> f32 {
    if cfg!(target_arch = "aarch64") {
        a.mul_add(b, c)
    } else {
        a * b + c
    }
}

fn decode(t: Transfer, x: f32) -> f32 {
    use Transfer::*;
    match t {
        Bt709 => {
            if x < 4.5 * LIMIT {
                x / 4.5
            } else if x < 1. {
                pow((x + A) / 1.099_296_8, 1. / 0.45)
            } else {
                1.
            }
        }
        Bt470M => pow(x, 2.2),
        Bt470Bg => pow(x, 2.8),
        Smpte240 => {
            if x < 4. * SMPTE_LIMIT {
                x / 4.
            } else if x < 1. {
                pow((x + SMPTE_A) / 1.111_572_1, 1. / 0.45)
            } else {
                1.
            }
        }
        Log100 => {
            if x == 0. {
                0.005
            } else {
                pow(10., 2. * (x - 1.))
            }
        }
        Log100Sqrt10 => {
            if x == 0. {
                0.003_162_277_6 / 2.
            } else {
                pow(10., 2.5 * (x - 1.))
            }
        }
        Pq => {
            let v = pow(x, 32. / 2523.);
            let den = madd(-2392. / 128., v, 2413. / 128.).max(f32::MIN_POSITIVE);
            pow((v - 107. / 128.).max(0.) / den, 4096. / 653.)
        }
        Smpte428 => pow(x, 2.6) / SCALE_428,
        Hlg => {
            let e = if x <= 0.5 {
                x * x * (1. / 3.)
            } else {
                (((x - 0.559_910_7) / 0.178_832_77).exp() + 0.284_668_92) / 12.
            };
            pow(e, 1.2)
        }
        _ => unreachable!(),
    }
}
fn encode(t: Transfer, x: f32) -> f32 {
    use Transfer::*;
    match t {
        Bt709 => {
            if x < LIMIT {
                4.5 * x
            } else if x < 1. {
                madd(1.099_296_8, pow(x, 0.45), -A)
            } else {
                1.
            }
        }
        Bt470M => pow(x, 1. / 2.2),
        Bt470Bg => pow(x, 1. / 2.8),
        Smpte240 => {
            if x < SMPTE_LIMIT {
                4. * x
            } else if x < 1. {
                madd(1.111_572_1, pow(x, 0.45), -SMPTE_A)
            } else {
                1.
            }
        }
        Log100 => {
            if x < 0.01 {
                0.
            } else {
                1. + (x as f64).log10() as f32 / 2.
            }
        }
        Log100Sqrt10 => {
            if x < 0.003_162_277_6 {
                0.
            } else {
                1. + (x as f64).log10() as f32 / 2.5
            }
        }
        Pq => {
            if x == 0. {
                0.
            } else {
                let v = pow(x, 653. / 4096.);
                pow(
                    madd(2413. / 128., v, 107. / 128.) / madd(2392. / 128., v, 1.),
                    2523. / 32.,
                )
            }
        }
        Smpte428 => pow(SCALE_428 * x, 1. / 2.6),
        Hlg => {
            let v = pow(x, 1. / 1.2);
            if v <= 1. / 12. {
                (3. * v).sqrt()
            } else {
                madd(0.178_832_77, madd(12., v, -0.284_668_92).ln(), 0.559_910_7)
            }
        }
        _ => unreachable!(),
    }
}
