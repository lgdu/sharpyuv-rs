// SPDX-License-Identifier: BSD-3-Clause
// Fresh process per request. Preserve and check output row padding.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <webp/sharpyuv/sharpyuv.h>
#include <webp/sharpyuv/sharpyuv_csp.h>
#include "src/dsp/cpu.h"
extern void SharpYuvInit(VP8CPUInfo);
static int native(CPUFeature f) {
#ifdef __aarch64__
  return f == kNEON;
#else
  return f == kSSE2 || (f == kAVX2 && __builtin_cpu_supports("avx2"));
#endif
}
static void check(int ok) {
  if (!ok) exit(1);
}
int main(int argc, char** argv) {
  check(argc == 7);
  const char* mode = argv[2];
  const int w = atoi(argv[3]), h = atoi(argv[4]);
  check(w > 0 && h > 0 && w <= 16383 && h <= 16383);
  const int opt = !strcmp(argv[1], "options");
  check(opt || !strcmp(argv[1], "convert"));
  const int deep = !strncmp(mode, "log", 3);
  const int wide = !strcmp(mode,"wide") || !strcmp(mode,"logwide");
  const int bgra = !strcmp(mode, "bgra");
  const int d = deep ? 12 : 8, step = deep ? 6 : 4;
  const int cw = (w+1)/2, ch = (h+1)/2;
  const int bytes = deep ? 2 : 1;
  const int ys = w*bytes+8, us = cw*bytes+8, size = ys*h+2*us*ch;
  uint8_t* raw = malloc(w*h*step);
  FILE* file = fopen(argv[5], "rb");
  check(file && raw && fread(raw, step, w*h, file) == (size_t)(w*h)
        && fgetc(file) == EOF && !ferror(file) && !fclose(file));
  if (bgra) for (int i=0; i<w*h*step; i+=4) {
    uint8_t t = raw[i]; raw[i] = raw[i+2]; raw[i+2] = t;
  }
  const uint8_t *r = raw + (bgra ? 2 : 0), *g = raw+bytes, *b = raw+(bgra ? 0 : 2*bytes);
  uint8_t* y = malloc(size);
  check(y != NULL);
  uint8_t *u = y+ys*h, *v = u+us*ch;
  memset(y, 0xa5, size);
  SharpYuvInit(wide ? NULL : native);
  SharpYuvConversionMatrix custom;
  const SharpYuvConversionMatrix* m;
  if (deep) {
    const SharpYuvColorSpace space = {0.299f, 0.114f, 12, kSharpYuvRangeFull};
    SharpYuvComputeConversionMatrix(&space, &custom);
    m = &custom;
  } else {
    m = SharpYuvGetConversionMatrix(!strcmp(mode, "bt601") ? kSharpYuvMatrixRec601Limited :
                                   !strcmp(mode, "bt709") ? kSharpYuvMatrixRec709Limited : kSharpYuvMatrixWebp);
  }
  SharpYuvOptions opts;
  check(m && SharpYuvOptionsInit(m, &opts));
  if (deep) opts.transfer_type = kSharpYuvTransferFunctionLog100;
  printf("{\"entry\":\"%s\",\"src\":%" PRIuPTR ",\"y\":%" PRIuPTR ",\"u\":%" PRIuPTR
         ",\"v\":%" PRIuPTR ",\"step\":%d,\"stride\":%d,\"depth\":%d,\"transfer\":%d,",
         argv[1], (uintptr_t)raw, (uintptr_t)y, (uintptr_t)u, (uintptr_t)v, step, step*w, d, opts.transfer_type);
#define ARGS r,g,b,step,w*step,d,y,ys,u,us,v,us,d,w,h
  const int ok = opt ? SharpYuvConvertWithOptions(ARGS,&opts) : SharpYuvConvert(ARGS,m);
  check(ok == 1);
  for (int i=0; i<h; ++i) for (int j=0; j<8; ++j) check(y[(i+1)*ys-8+j] == 0xa5);
  for (int i=0; i<ch; ++i) for (int j=0; j<8; ++j)
    check(u[(i+1)*us-8+j] == 0xa5 && v[(i+1)*us-8+j] == 0xa5);
  file = fopen(argv[6], "wbx");
  check(file && fwrite(y, 1, size, file) == (size_t)size && !fclose(file));
  printf("\"result\":%d,\"bytes\":%d}\n",ok,size);
  free(raw);
  free(y);
  return fflush(stdout) != 0 || ferror(stdout);
}
