// SPDX-License-Identifier: BSD-3-Clause
// Test-only probe. Observe the function pointers selected by the linked C
// library, then count actual calls via forwarding wrappers in a second run.
#include "sharpyuv/sharpyuv.h"
#include "sharpyuv/sharpyuv_csp.h"
#include "sharpyuv/sharpyuv_dsp.h"
#include <assert.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>

enum { W = 1920, H = 1080 };
static uint8_t rgb[W * H * 3], y[W * H], u[W * H / 4], v[W * H / 4];
static __typeof__(SharpYuvUpdateY) update_y;
static __typeof__(SharpYuvUpdateRGB) update_rgb;
static __typeof__(SharpYuvFilterRow) filter;
static int counters[3];

static uint64_t call_y(const uint16_t *a, const uint16_t *b, uint16_t *c,
                       int n, int depth) {
  ++counters[0];
  return update_y(a, b, c, n, depth);
}

static void call_rgb(const int16_t *a, const int16_t *b, int16_t *c, int n) {
  ++counters[1];
  update_rgb(a, b, c, n);
}

static void call_filter(const int16_t *a, const int16_t *b, int n,
                        const uint16_t *c, uint16_t *d, int depth) {
  ++counters[2];
  filter(a, b, n, c, d, depth);
}

static void convert(void) {
  const SharpYuvConversionMatrix *m =
      SharpYuvGetConversionMatrix(kSharpYuvMatrixRec709Limited);
  SharpYuvOptions o;
  assert(SharpYuvOptionsInit(m, &o));
  int ok = SharpYuvConvertWithOptions(rgb, rgb + 1, rgb + 2, 3, 3 * W, 8, y, W,
                                      u, W / 2, v, W / 2, 8, W, H, &o);
  assert(ok);
}

int main(void) {
  for (int i = 0; i < W * H * 3; ++i) rgb[i] = (uint8_t)(i * 31 + i / 7);
  convert();
  update_y = SharpYuvUpdateY;
  update_rgb = SharpYuvUpdateRGB;
  filter = SharpYuvFilterRow;
  SharpYuvUpdateY = call_y;
  SharpYuvUpdateRGB = call_rgb;
  SharpYuvFilterRow = call_filter;
  convert();
  assert(counters[0] && counters[1] && counters[2]);
  printf("%" PRIxPTR " %d\n%" PRIxPTR " %d\n%" PRIxPTR " %d\n",
         (uintptr_t)update_y, counters[0], (uintptr_t)update_rgb, counters[1],
         (uintptr_t)filter, counters[2]);
  return 0;
}
