// SPDX-License-Identifier: BSD-3-Clause
//! Diagnostic only. Match WebPPictureImportRGBA's little-endian BGRA storage.
use sharpyuv::{convert, Options, Rgb, Yuv420};
use std::fs;
fn main() {
    let mut found = [false; 4];
    for n in 1..=50000u32 {
        let (w,h) = (5+(n*17%45) as usize, 5+(n*13%37) as usize);
        let mut seed = n;
        let mut pixels = Vec::new();
        for y in 0..h {
            for _ in 0..w {
                for _ in 0..3 {
                    seed ^= seed << 13;
                    seed ^= seed >> 17;
                    seed ^= seed << 5;
                    pixels.push(match n%4 {
                        0 => seed as u8,
                        1 => (seed & 1) as u8 * 255,
                        2 if y < h/2 => 127,
                        2 => (seed & 1) as u8 * 255,
                        _ => (seed % 5) as u8 * 63,
                    });
                }
                pixels.push(255);
            }
        }
        let mut argb = pixels.clone();
        for p in argb.chunks_exact_mut(4) { p.swap(0,2); }
        let src = Rgb {channels:[&argb[2..],&argb[1..],&argb], width:w, height:h, depth:8,
                       step:4, stride:w*4};
        let mut y = vec![0u8;w*h];
        let mut u = vec![0u8;w*h];
        let mut v = vec![0u8;w*h];
        let mut run = || convert(src,Yuv420::planar(&mut y,&mut u,&mut v,w,8),Options::default()).unwrap();
        let stats = run();
        let k = stats.passes as usize;
        if !found[k] {
            assert_eq!(stats,run());
            found[k] = true;
            fs::write(format!("scan{k}.rgba"), pixels).unwrap();
            println!("scan{k},{},{:?},Native,{n},{w},{h},{},BGRA,4,8,8,WebP,sRGB,{},{}",
                     std::env::consts::ARCH,stats.backend,n%4,stats.iterations,k);
            if found[1..].iter().all(|&f| f) { return; }
        }
    }
    panic!("uncovered passes {:?}",found);
}
