// SPDX-License-Identifier: BSD-3-Clause
// Derived from sharpyuv_csp.c, copyright 2022 Google Inc. See NOTICE.

use crate::Error;

/// Nominal code range for an output matrix.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Range {
    Full,
    Limited,
}

/// Three rows of signed Q16 coefficients in Y, U, V order.
/// Each row holds the R, G, B multipliers and an offset.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(transparent)]
pub struct Matrix(pub [[i32; 4]; 3]);

impl Matrix {
    /// WebP's 8-bit limited range coefficients differ slightly from BT.601.
    pub const WEBP: Self = Self([
        [16839, 33059, 6420, 16 << 16],
        [-9719, -19081, 28800, 128 << 16],
        [28800, -24116, -4684, 128 << 16],
    ]);
    /// 8-bit BT.601, studio swing.
    pub const BT601_LIMITED: Self = Self([
        [16829, 33039, 6416, 16 << 16],
        [-9714, -19071, 28784, 128 << 16],
        [28784, -24103, -4681, 128 << 16],
    ]);
    /// 8-bit BT.601, full swing.
    pub const BT601_FULL: Self = Self([
        [19595, 38470, 7471, 0],
        [-11058, -21710, 32768, 128 << 16],
        [32768, -27439, -5329, 128 << 16],
    ]);
    /// 8-bit BT.709, studio swing.
    pub const BT709_LIMITED: Self = Self([
        [11966, 40254, 4064, 16 << 16],
        [-6596, -22189, 28784, 128 << 16],
        [28784, -26145, -2639, 128 << 16],
    ]);
    /// 8-bit BT.709, full swing.
    pub const BT709_FULL: Self = Self([
        [13933, 46871, 4732, 0],
        [-7509, -25259, 32768, 128 << 16],
        [32768, -29763, -3005, 128 << 16],
    ]);

    /// Compute a matrix for the *output* depth. For BT.2020 use
    /// `kr = 0.2627`, `kb = 0.0593`. All depths use the same Q16 scale.
    pub fn from_kr_kb(kr: f32, kb: f32, depth: u8, range: Range) -> Result<Self, Error> {
        if !matches!(depth, 8 | 10 | 12) {
            return Err(Error::Depth);
        }
        if !(kr >= 0.0 && kb >= 0.0 && kr + kb < 1.0) {
            return Err(Error::Matrix);
        }
        let kg = 1. - kr - kb;
        let quantize = |v: f32| (v * 65536.0 + 0.5).floor() as i32;
        let unit = (1u32 << (depth - 8)) as f32;
        let max = ((1u32 << depth) - 1) as f32;
        let (y, uv, offset) = match range {
            Range::Full => (1., 1., 0.),
            Range::Limited => (219. * unit / max, 224. * unit / max, 16. * unit),
        };
        let u = (0.5 / (1. - kb)) * uv;
        let v = (0.5 / (1. - kr)) * uv;
        Ok(Self([
            [kr * y, kg * y, kb * y, offset].map(quantize),
            [-kr * u, -kg * u, (1. - kb) * u, 128. * unit].map(quantize),
            [(1. - kr) * v, -kg * v, -kb * v, 128. * unit].map(quantize),
        ]))
    }
    pub(crate) fn scaled(self, input: u8, output: u8) -> Result<Scaled, Error> {
        let mut rows = self.0;
        let shift = if input == 16 { 14 } else { 18 };
        for row in &mut rows {
            if input != output {
                for c in &mut row[..3] {
                    // Add half *before* signed division, including negative U/V coefficients.
                    let scaled =
                        (*c as i64 * ((1 << output) - 1) + (1 << (input - 1))) / ((1 << input) - 1);
                    *c = i32::try_from(scaled).map_err(|_| Error::Matrix)?;
                }
            }
            let bias = if input == 16 {
                i64::from(row[3] >> 2)
            } else {
                i64::from(row[3]) * 4
            };
            row[3] = i32::try_from(bias + (1 << (shift - 1))).map_err(|_| Error::Matrix)?;
        }
        Ok(Scaled {
            rows,
            shift,
            max: (1 << output) - 1,
        })
    }
}

pub(crate) struct Scaled {
    pub rows: [[i32; 4]; 3],
    pub shift: u8,
    pub max: i32,
}

impl Scaled {
    #[inline]
    pub fn luma_gain(&self) -> i32 {
        let [r, g, b, _] = self.rows[0];
        r.wrapping_add(g).wrapping_add(b)
    }

    #[inline]
    pub fn project(&self, channel: usize, rgb: [i32; 3]) -> i32 {
        let [r, g, b, bias] = self.rows[channel];
        r.wrapping_mul(rgb[0])
            .wrapping_add(g.wrapping_mul(rgb[1]))
            .wrapping_add(b.wrapping_mul(rgb[2]))
            .wrapping_add(bias)
    }
    #[inline]
    pub fn clip(&self, value: i32) -> u16 {
        (value >> self.shift).clamp(0, self.max) as u16
    }
}
