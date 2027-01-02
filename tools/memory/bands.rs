// SPDX-License-Identifier: BSD-3-Clause
// Diagnostic only. Emit the complete visible planes at every sweep boundary.
use sharpyuv::{Options, convert_rgb8_rows};
use std::io::{Read, Write, stdin, stdout};

fn main() {
    let [w, h, pad]: [usize; 3] = std::env::args()
        .skip(1)
        .map(|s| s.parse().unwrap())
        .collect::<Vec<_>>()
        .try_into()
        .unwrap();
    let stride = w * 4 + pad;
    let mut src = Vec::new();
    stdin().read_to_end(&mut src).unwrap();
    assert_eq!(src.len(), h * stride);
    let cw = w.div_ceil(2);
    let ch = h.div_ceil(2);
    let mut yuv = vec![0u8; w * h + 2 * cw * ch];
    let mut bands = 0;
    let mut out = stdout().lock();
    let stats = convert_rgb8_rows(
        w,
        h,
        |x, y| {
            assert!(x < w && y < h);
            let at = y * stride + 4 * x;
            src[at..at + 3].try_into().unwrap()
        },
        |row, project| {
            assert_eq!(row, bands % ch);
            let (y, uv) = yuv.split_at_mut(w * h);
            let (u, v) = uv.split_at_mut(cw * ch);
            let (top, rest) = y[2 * w * row..].split_at_mut(w);
            let len = rest.len().min(w);
            let start = row * cw;
            project([
                top,
                &mut rest[..len],
                &mut u[start..start + cw],
                &mut v[start..start + cw],
            ]);
            bands += 1;
            if row + 1 == ch {
                out.write_all(&yuv).unwrap();
                // Poison the entire buffer so a missing final row cannot be
                // hidden by a result left over from the previous sweep.
                yuv.fill(0xda);
            }
        },
        Options::default(),
    )
    .unwrap();
    assert_eq!(bands, ch * usize::from(stats.passes));
    eprintln!(
        "{:?} {} {} {}",
        stats.backend, stats.iterations, stats.passes, bands
    );
}
