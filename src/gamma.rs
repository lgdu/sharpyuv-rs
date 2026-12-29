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

/// Cache only used combinations. The forward table doubles as the domain
/// bound for the inverse table because all luminance weights are positive.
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
        let (f, g) = srgb_curves();
        linear.extend((0..=max).map(|v| interp(&f, v, bits - 10, 0)));
        let end = linear[max] as usize;
        gamma
            .try_reserve_exact(end + 1)
            .map_err(|_| Error::Allocation)?;
        gamma.extend((0..=end).map(|v| interp(&g, v, 7, 16 - bits) as u16));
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

fn srgb_curves() -> ([i32; 1025], [i32; 513]) {
    const A: f64 = 0.09929682680944;
    const LIMIT: f64 = 0.018053968510807;
    const EXP: f64 = 1. / 0.45;
    let forward = std::array::from_fn(|i| {
        let x = i as f64 / 1024.;
        let v = if x <= 4.5 * LIMIT {
            x / 4.5
        } else {
            ((1. / (1. + A)) * (x + A)).powf(EXP)
        };
        (v * 65536. + 0.5) as i32
    });
    let inverse = std::array::from_fn(|i| {
        let x = i as f64 / 512.;
        let v = if x <= LIMIT {
            x * 4.5
        } else {
            (1. + A) * x.powf(1. / EXP) - A
        };
        (v * 65536. + 0.5) as i32
    });
    (forward, inverse)
}

fn interp(table: &[i32], sample: usize, bits: u8, drop: u8) -> i32 {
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
