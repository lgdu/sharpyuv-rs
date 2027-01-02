// SPDX-License-Identifier: BSD-3-Clause
// Read only the archived bytes on stdin. No image generator, codec or SDK.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static uint64_t step(uint64_t h, unsigned v) {
  return (h ^ v) * UINT64_C(0x100000001b3);
}

int main(int argc, char** argv) {
  if (argc != 4) return 2;
  int w = atoi(argv[1]), h = atoi(argv[2]), n = atoi(argv[3]);
  if (w < 0 || w > 8000 || h < 0 || h > 8000 || n < 1 || n > 2) return 2;
  const uint64_t seed = UINT64_C(0xcbf29ce484222325);
  uint64_t rgb = seed, argb = seed, padded = seed, rgba = seed;
  if (!w) {
    int b;
    while ((b = getchar()) != EOF) {
      if (n == 2) {
        int hi = getchar();
        if (hi == EOF) return 3;
        b += 256 * hi;
      }
      rgb = step(rgb, b);
    }
    printf("%016" PRIx64 "\n", rgb);
  } else {
    for (int y = 0; y < h; ++y) {
      for (int x = 0; x < w; ++x) {
        uint8_t v[6];
        if (fread(v, n, 3, stdin) != 3) return 3;
        for (int c = 0; c < 3*n; ++c) {
          unsigned b = v[(2 - c/n)*n + c%n];
          rgb = step(rgb, v[c]);
          rgba = step(rgba, v[c]);
          argb = step(argb, b);
          padded = step(padded, b);
        }
        for (int i = 0; i < n; ++i) {
          argb = step(argb, 255);
          padded = step(padded, 255);
          rgba = step(rgba, 255);
        }
      }
      for (int i = 0; i < 23*n; ++i) padded = step(padded, 0xa5);
    }
    if (getchar() != EOF) return 3;
    printf("%016" PRIx64 " %016" PRIx64 " %016" PRIx64 " %016" PRIx64 "\n",
           rgb, argb, padded, rgba);
  }
  return ferror(stdin) ? 3 : 0;
}
