// SPDX-License-Identifier: BSD-3-Clause
// The archive inputs are untouched. Only diagnostic callers link --wrap.
#define _GNU_SOURCE
#include <inttypes.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <webp/encode.h>
#include <webp/sharpyuv/sharpyuv.h>
#include <webp/sharpyuv/sharpyuv_csp.h>
#include "src/dsp/cpu.h"

#define OK(x) do { if (!(x)) { fprintf(stderr, "failed at %d\n", __LINE__); exit(2); } } while (0)

static uint64_t now(void) {
  struct timespec t;
  OK(clock_gettime(CLOCK_MONOTONIC_RAW, &t) == 0);
  return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static long peak(void) {
  FILE* f = fopen("/proc/self/status", "r");
  OK(f);
  char line[256];
  long kib = 0;
  while (fgets(line, sizeof(line), f)) {
    if (sscanf(line, "VmHWM: %ld", &kib) == 1) break;
  }
  OK(!fclose(f) && kib > 0);
  return kib;
}

// Compare every return to exactly the first reference, outside the timers.
static void compare(const void* buf, size_t n, const char* path, int create) {
  FILE* f = fopen(path, create ? "wbx" : "rb");
  OK(f);
  if (create) {
    OK(fwrite(buf, 1, n, f) == n);
  } else {
    unsigned char block[65536];
    for (size_t i = 0; i < n;) {
      size_t len = n - i < sizeof(block) ? n - i : sizeof(block);
      OK(fread(block, 1, len, f) == len);
      OK(!memcmp(block, (const uint8_t*)buf + i, len));
      i += len;
    }
    OK(fgetc(f) == EOF && !ferror(f));
  }
  OK(!fclose(f));
}

static int active, calls;
static uint64_t part;
#ifdef ATTRIBUTION
#define PARAMS const void* r, const void* g, const void* b, int step, int stride, \
  int depth, void* y, int ys, void* u, int us, void* v, int vs, int bits, int w, \
  int h, const SharpYuvConversionMatrix* m
extern int __real_SharpYuvConvert(PARAMS);
int __wrap_SharpYuvConvert(PARAMS) {
  OK(active && step == 4 && stride == 4*w && depth == 8 && bits == 8);
  OK(m && !memcmp(m, SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp), sizeof(*m)));
  uint64_t start = now();
  int res = __real_SharpYuvConvert(r,g,b,step,stride,depth,y,ys,u,us,v,vs,bits,w,h,m);
  part += now() - start;
  OK(res == 1);
  ++calls;
  return res;
}
#endif
#ifdef ALLOCATION
static size_t sizes[4096];
static void record(size_t n) {
  if (active) {
    OK(calls < 4096);
    sizes[calls++] = n;
    part += n;
  }
}
extern void* __real_malloc(size_t);
extern void* __real_calloc(size_t, size_t);
extern void* __real_realloc(void*, size_t);
extern int __real_posix_memalign(void**, size_t, size_t);
extern void* __real_aligned_alloc(size_t, size_t);
void* __wrap_malloc(size_t n) { record(n); return __real_malloc(n); }
void* __wrap_calloc(size_t n, size_t m) { record(n*m); return __real_calloc(n, m); }
void* __wrap_realloc(void* x, size_t n) { record(n); return __real_realloc(x,n); }
void* __wrap_aligned_alloc(size_t a, size_t n) { record(n); return __real_aligned_alloc(a,n); }
int __wrap_posix_memalign(void** x, size_t a, size_t n) {
  record(n);
  return __real_posix_memalign(x,a,n);
}
#endif

#ifndef ENCODE
extern void SharpYuvInit(VP8CPUInfo);
static int native(CPUFeature f) {
#ifdef __aarch64__
  return f == kNEON;
#else
  return f == kSSE2 || (f == kAVX2 && __builtin_cpu_supports("avx2"));
#endif
}
#endif

// Input on disk is packed little-endian RGB. Expand one row at a time so
// input preparation doesn't inflate RSS by another full frame.
int main(int argc, char** argv) {
  OK(argc == 24);
  int w = atoi(argv[1]), h = atoi(argv[2]), in = atoi(argv[3]), out = atoi(argv[4]);
  int layout = atoi(argv[5]), repeats = atoi(argv[6]), create = atoi(argv[7]);
  int size = in == 8 ? 1 : 2, step = (layout ? 4 : 3)*size;
  int stride = step*w + (layout == 2 ? 23*size : 0);
  OK(w > 0 && h > 0 && w <= 8000 && h <= 8000 && layout >= 0 && layout <= 3);
  FILE* f = fopen(argv[8], "rb");
  OK(f);
  uint8_t* src = malloc((size_t)stride*h);
  size_t row = w*3*size;
  uint8_t* tmp = malloc(row);
  OK(src && tmp);
  memset(src, 0xa5, (size_t)stride*h);
  for (int j = 0; j < h; ++j) {
    OK(fread(tmp, 1, row, f) == row);
    uint8_t* line = src + stride*j;
    if (!layout) {
      memcpy(line, tmp, row);
    } else {
      for (int x = 0; x < w; ++x) {
        for (int k = 0; k < 3; ++k)
          memcpy(line+x*step+(layout == 3 ? k : 2-k)*size, tmp+(3*x+k)*size, size);
        memset(line+x*step+3*size, 255, size);
      }
    }
  }
  OK(fgetc(f) == EOF && !ferror(f) && !fclose(f));
  free(tmp);
  uint64_t fingerprint = 0xcbf29ce484222325ULL;
  for (size_t i = 0; i < (size_t)stride*h; ++i)
    fingerprint = (fingerprint ^ src[i])*0x100000001b3ULL;
  printf("%d,%d,%016" PRIx64 "\n", step, stride, fingerprint);
#ifdef ENCODE
  OK(in == 8 && out == 8 && layout == 3);
#else
  OK(layout < 3);
  SharpYuvInit(native);
  int coeffs[12];
  for (int i = 0; i < 12; ++i) coeffs[i] = atoi(argv[12+i]);
  SharpYuvConversionMatrix matrix;
  _Static_assert(sizeof(matrix) == sizeof(coeffs), "matrix ABI");
  memcpy(&matrix, coeffs, sizeof(coeffs));
  SharpYuvOptions options;
  OK(SharpYuvOptionsInit(&matrix, &options));
  options.transfer_type = (SharpYuvTransferFunctionType)atoi(argv[10]);
  int ys = w*(out == 8 ? 1 : 2), cs = ((w+1)/2)*(out == 8 ? 1 : 2);
  size_t yn = (size_t)ys*h, cn = (size_t)cs*((h+1)/2), length = yn+2*cn;
  uint8_t* dst = malloc(length);
  OK(dst);
  const uint8_t *r = src + (layout ? 2*size : 0), *g = src + size,
                *b = src + (layout ? 0 : 2*size);
#endif
  for (int i = 0; i < repeats; ++i) {
    calls = 0;
    part = 0;
    int cpu = sched_getcpu();
    OK(cpu == atoi(argv[11]));
#ifdef ENCODE
    WebPConfig cfg;
    WebPPicture pic;
    WebPMemoryWriter mem;
    OK(WebPConfigInit(&cfg) && WebPPictureInit(&pic));
    cfg.method = 4;
    cfg.quality = 75;
    cfg.use_sharp_yuv = 1;
    OK(WebPValidateConfig(&cfg) && !cfg.thread_level && !cfg.lossless &&
       !cfg.exact && !cfg.preprocessing);
    pic.width = w;
    pic.height = h;
    pic.use_argb = 1;
    OK(WebPPictureImportRGBA(&pic, src, stride));
    WebPMemoryWriterInit(&mem);
    pic.writer = WebPMemoryWrite;
    pic.custom_ptr = &mem;
    OK(pic.use_argb && pic.argb && pic.argb_stride == w && !pic.y && !pic.u &&
       !pic.v && !mem.mem && !mem.size);
    active = 1;
    uint64_t start = now();
    int ret = WebPEncode(&cfg, &pic);
    uint64_t end = now();
    active = 0;
    OK(ret == 1 && !pic.error_code && !pic.use_argb && mem.mem && mem.size);
    uint8_t* dst = mem.mem;
    size_t length = mem.size;
#ifdef ATTRIBUTION
    OK(calls == 1 && part > 0 && part < end-start);
#endif
#else
    memset(dst, i % 2 ? 0xad : 0x52, length);
    active = 1;
    uint64_t start = now();
    int ret = SharpYuvConvertWithOptions(r,g,b,step,stride,in,dst,ys,dst+yn,cs,
                                         dst+yn+cn,cs,out,w,h,&options);
    uint64_t end = now();
    active = 0;
    OK(ret == 1);
#endif
    OK(sched_getcpu() == cpu && end > start);
    long rss = peak();
    compare(dst, length, argv[9], create && i == 0);
    printf("%d,%d,%d,%" PRIu64 ",%" PRIu64 ",%zu,%ld,%d,%" PRIu64,
           i,cpu,ret,start,end,length,rss,calls,part);
#ifdef ALLOCATION
    for (int j = 0; j < calls; ++j) printf(",%zu",sizes[j]);
#endif
    puts("");
#ifdef ENCODE
    WebPPictureFree(&pic);
    WebPMemoryWriterClear(&mem);
#endif
  }
#ifndef ENCODE
  free(dst);
#endif
  free(src);
  return 0;
}
