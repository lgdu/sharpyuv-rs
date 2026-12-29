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
        let drop = 16 - bits;
        for (row, pair) in gamma.chunks_exact_mut(128).zip(SRGB_INVERSE.windows(2)) {
            // Upstream truncates each knot BEFORE interpolating.
            let a = pair[0] >> drop;
            let slope = (pair[1] >> drop) - a;
            for (i, value) in row.iter_mut().enumerate() {
                *value = (a + ((slope * i as i32 + 64) >> 7)) as u16;
            }
        }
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

include!("knots.rs");

// For thumbnails the original two small sets of knots are cheaper than
// materializing a dense inverse table on the first conversion.
#[inline(always)]
pub(crate) const fn srgb_linear(code: usize, bits: u8) -> i32 {
    interp(&SRGB_FORWARD, code, bits - 10, 0)
}

#[inline(always)]
pub(crate) fn srgb_gamma(code: usize, bits: u8) -> u16 {
    interp(&SRGB_INVERSE, code, 7, 16 - bits) as u16
}

#[inline(always)]
const fn interp(table: &[i32], sample: usize, bits: u8, drop: u8) -> i32 {
    let i = sample >> bits;
    let a = table[i] >> drop;
    if bits == 0 {
        return a;
    }
    let b = table[i + 1] >> drop;
    let frac = (sample - (i << bits)) as i32;
    a + (((b - a) * frac + (1 << (bits - 1))) >> bits)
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
