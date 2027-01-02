// SPDX-License-Identifier: BSD-3-Clause
// Linux direct C smoke test and independent observation calibrator.
// Usage: client MODE input-4x2.rgba output.yuv (caller records on stdout).
#define _GNU_SOURCE
#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "sharpyuv/sharpyuv.h"
#include "sharpyuv/sharpyuv_csp.h"
#include "src/dsp/cpu.h"

// Same extra declaration as libwebp's picture_csp_enc.c.
extern void SharpYuvInit(VP8CPUInfo);
_Static_assert(sizeof(int) == 4 && sizeof(long) == 8 && sizeof(void*) == 8 &&
               sizeof(VP8CPUInfo) == 8 && sizeof(CPUFeature) == 4 &&
               kSSE2 == 0 && kAVX2 == 5 && kNEON == 6, "libwebp v1.6.0 CPU ABI");
_Static_assert(sizeof(SharpYuvMatrixType) == 4 && kSharpYuvMatrixWebp == 0 &&
               kSharpYuvMatrixRec601Limited == 1 && sizeof(SharpYuvRange) == 4 &&
               kSharpYuvRangeFull == 0 && kSharpYuvRangeLimited == 1 &&
               sizeof(SharpYuvTransferFunctionType) == 4 &&
               kSharpYuvTransferFunctionSrgb == 13 &&
               kSharpYuvTransferFunctionLog100 == 9, "SharpYUV enums");
_Static_assert(sizeof(SharpYuvColorSpace) == 16 && _Alignof(SharpYuvColorSpace) == 4 &&
               offsetof(SharpYuvColorSpace, kr) == 0 && offsetof(SharpYuvColorSpace, kb) == 4 &&
               offsetof(SharpYuvColorSpace, bit_depth) == 8 &&
               offsetof(SharpYuvColorSpace, range) == 12, "SharpYUV color space ABI");
_Static_assert(sizeof(SharpYuvConversionMatrix) == 48 &&
               _Alignof(SharpYuvConversionMatrix) == 4 &&
               offsetof(SharpYuvConversionMatrix, rgb_to_y) == 0 &&
               offsetof(SharpYuvConversionMatrix, rgb_to_u) == 16 &&
               offsetof(SharpYuvConversionMatrix, rgb_to_v) == 32, "SharpYUV matrix ABI");
_Static_assert(sizeof(SharpYuvOptions) == 16 && _Alignof(SharpYuvOptions) == 8 &&
               offsetof(SharpYuvOptions, yuv_matrix) == 0 &&
               offsetof(SharpYuvOptions, transfer_type) == 8, "SharpYUV options ABI");

static void check(int ok, const char* what) {
  if (!ok) {
    fprintf(stderr, "client: %s\n", what);
    exit(EXIT_FAILURE);
  }
}

static int query(const char* policy, CPUFeature feature, int result) {
  printf("{\"query\":\"%s\",\"feature\":%d,\"result\":%d,\"tid\":%d}\n",
         policy, feature, result, gettid());
  return result;
}

static int native(CPUFeature feature) {
#if defined(__aarch64__)
  return query("native", feature, feature == kNEON);
#else
  return query("native", feature, feature == kSSE2 ||
               (feature == kAVX2 && __builtin_cpu_supports("avx2")));
#endif
}

#if defined(__aarch64__)
static int neon(CPUFeature feature) {
  return query("neon", feature, feature == kNEON);
}
#else
static int sse2(CPUFeature feature) {
  return query("sse2", feature, feature == kSSE2);
}
#endif

static int wide(CPUFeature feature) {
  return query("wide", feature, 0);
}

// Same generator and sample order as tests/conversion.rs. Keep all three
// output planes for comparison, not just the discriminating luma sample.
enum { W = 129, H = 81, CW = 65, CH = 41, MAX_BYTES = 2 * (W*H + 2*CW*CH) };
static uint16_t saturated[3*W*H];
static uint8_t rgba[32], padded[35*3];
static SharpYuvConversionMatrix custom;

static void prepare(const char* path) {
  FILE* in = fopen(path, "rb");
  check(in && fread(rgba, 1, sizeof(rgba), in) == sizeof(rgba) &&
        fgetc(in) == EOF && !ferror(in), "expected exactly 4x2 RGBA8");
  check(fclose(in) == 0, "input close");
  for (size_t i = 0; i < sizeof(padded); ++i) padded[i] = (uint8_t)(i*71 + 11);
  uint32_t seed = 2733594321u;
  for (int i = 0; i < 3*W*H; ++i) {
    seed ^= seed << 13;
    seed ^= seed >> 17;
    seed ^= seed << 5;
    saturated[i] = (seed & 1) ? 0 : 4095;
  }
  const SharpYuvColorSpace space = {0.299f, 0.114f, 12, kSharpYuvRangeFull};
  SharpYuvComputeConversionMatrix(&space, &custom);
}

enum Image { SMALL, PADDED, SATURATED };
typedef struct {
  int id, options, invalid;
  enum Image image;
  SharpYuvMatrixType preset;
} Request;

typedef struct {
  uint16_t storage[MAX_BYTES / 2];
  size_t bytes;
} Output;

static void run(Request req, Output* out) {
  const int big = req.image == SATURATED, pad = req.image == PADDED;
  const int w = big ? W : pad ? 7 : 4, h = big ? H : pad ? 3 : 2;
  const int step = big ? 6 : 4, stride = big ? 6*W : pad ? -35 : 16;
  const int depth = big ? 12 : 8, input = req.invalid ? 9 : depth;
  const int ys = big ? 2*W : pad ? -11 : 4;
  const int us = big ? 2*CW : pad ? -5 : 2;
  const int vs = big ? 2*CW : pad ? -9 : 2;
  const int ch = (h + 1) / 2;
  const uint8_t* r = big ? (const uint8_t*)saturated : pad ? padded + 70 : rgba;
  const uint8_t* g = r + (big ? 2 : 1);
  const uint8_t* b = g + (big ? 2 : 1);
  uint8_t* data = (uint8_t*)out->storage;
  out->bytes = abs(ys)*h + (abs(us) + abs(vs))*ch;
  memset(data, 0xa5, out->bytes);
  uint8_t* y = data + (pad ? abs(ys)*(h-1) : 0);
  uint8_t* u = data + abs(ys)*h + (pad ? abs(us)*(ch-1) : 0);
  uint8_t* v = data + abs(ys)*h + abs(us)*ch + (pad ? abs(vs)*(ch-1) : 0);

  const SharpYuvConversionMatrix* m =
      big ? &custom : SharpYuvGetConversionMatrix(req.preset);
  SharpYuvOptions opts;
  check(m && SharpYuvOptionsInit(m, &opts) && opts.yuv_matrix == m &&
        opts.transfer_type == kSharpYuvTransferFunctionSrgb, "options init");
  if (big) opts.transfer_type = kSharpYuvTransferFunctionLog100;
  const uintptr_t last = req.options ? (uintptr_t)&opts : (uintptr_t)m;
  const int* a = m->rgb_to_y;
  const int* d = m->rgb_to_u;
  const int* e = m->rgb_to_v;
  // Single stdio operation so two threads cannot interleave a JSON record.
  printf("{\"id\":%d,\"tid\":%d,\"fn\":\"SharpYuvConvert%s\","
         "\"args\":[%" PRIuPTR ",%" PRIuPTR ",%" PRIuPTR ",%d,%d,%d,"
         "%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d,%d,%d,%d,%" PRIuPTR "],"
         "\"matrix_ptr\":%" PRIuPTR ",\"transfer\":%d,"
         "\"matrix\":[%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d]}\n",
         req.id, gettid(), req.options ? "WithOptions" : "",
         (uintptr_t)r, (uintptr_t)g, (uintptr_t)b, step, stride, input,
         (uintptr_t)y, ys, (uintptr_t)u, us, (uintptr_t)v, vs, depth, w, h, last,
         (uintptr_t)m, opts.transfer_type, a[0], a[1], a[2], a[3],
         d[0], d[1], d[2], d[3], e[0], e[1], e[2], e[3]);
#define ARGS r, g, b, step, stride, input, y, ys, u, us, v, vs, depth, w, h
  const int result = req.options ? SharpYuvConvertWithOptions(ARGS, &opts)
                                 : SharpYuvConvert(ARGS, m);
#undef ARGS
  printf("{\"id\":%d,\"tid\":%d,\"result\":%d,\"bytes\":%zu}\n",
         req.id, gettid(), result, out->bytes);
  check(result == !req.invalid, "unexpected conversion status");
}

static void save(FILE* file, const Output* out) {
  check(fwrite(out->storage, 1, out->bytes, file) == out->bytes, "write planes");
}

static void series(FILE* file, int cold) {
  // Both deny-all and NULL follow enabled steps. On default AArch64
  // builds the upstream DSP omits C kernels, even with a NULL callback.
  static const struct { const char* name; VP8CPUInfo fn; } steps[] = {
      {"native", native}, {"native", native},
#if defined(__aarch64__)
      {"neon", neon},
#else
      {"sse2", sse2},
#endif
      {"wide", wide},
      {"native", native}, {"disabled", NULL}, {"native", native}};
  Output out;
  const int count = cold ? 1 : (int)(sizeof(steps) / sizeof(steps[0]));
  for (int i = 0; i < count; ++i) {
    if (!cold) {
      printf("{\"init\":\"%s\",\"pointer\":%" PRIuPTR ",\"tid\":%d}\n",
             steps[i].name, (uintptr_t)steps[i].fn, gettid());
      SharpYuvInit(steps[i].fn);
    }
    for (int j = 0; j < 3; ++j) {
      run((Request){3*i+j, j != 0, 0, j == 2 ? SATURATED : SMALL,
                    kSharpYuvMatrixWebp}, &out);
      save(file, &out);
    }
  }
}

static pthread_barrier_t start;
static Output results[4];
static void* worker(void* param) {
  const int lane = *(int*)param;
  Output out;
  for (int i = 0; i < 2; ++i) {
    const int status = pthread_barrier_wait(&start);
    check(status == 0 || status == PTHREAD_BARRIER_SERIAL_THREAD, "barrier");
    // Reuse the buffer for the next request. Alternate long and short work.
    const int big = lane == i, id = 2*i + lane;
    run((Request){id, big, 0, big ? SATURATED : PADDED, kSharpYuvMatrixWebp}, &out);
    results[id].bytes = out.bytes;
    memcpy(results[id].storage, out.storage, out.bytes);
  }
  return NULL;
}

static void concurrent(FILE* file) {
  pthread_t threads[2];
  int lane[] = {0, 1};
  check(!pthread_barrier_init(&start, NULL, 2), "barrier init");
  for (int i = 0; i < 2; ++i)
    check(!pthread_create(&threads[i], NULL, worker, lane+i), "pthread_create");
  for (int i = 0; i < 2; ++i)
    check(!pthread_join(threads[i], NULL), "pthread_join");
  check(!pthread_barrier_destroy(&start), "barrier destroy");
  for (int i = 0; i < 4; ++i) save(file, &results[i]);
}

int main(int argc, char** argv) {
  check(argc == 4, "expected MODE file.rgba file.yuv");
  const char* mode = argv[1];
  prepare(argv[2]);
  FILE* out = fopen(argv[3], "wbx");
  check(out != NULL, "expected a fresh output path");
  const int version = SharpYuvGetVersion();
  check(version == SHARPYUV_VERSION, "wrong SharpYUV version");
  printf("{\"mode\":\"%s\",\"version\":%d,\"tid\":%d}\n", mode, version, gettid());
  if (!strcmp(mode, "policy") || !strcmp(mode, "cold")) {
    series(out, !strcmp(mode, "cold"));
  } else if (!strcmp(mode, "concurrent")) {
    concurrent(out);
  } else {
    const int options = !strcmp(mode, "options");
    const int small = !strcmp(mode, "direct") || options;
    const int error = !strcmp(mode, "error");
    const int count = small || !strcmp(mode, "one") ? 1 :
                      !strcmp(mode, "zero") ? 0 :
                      !strcmp(mode, "hundred") ? 100 : error ? 3 : -1;
    check(count >= 0, "unknown mode");
    Output result;
    for (int i = 0; i < count; ++i) {
      run((Request){i, options || (i & 1), error && i == 1, small ? SMALL : PADDED,
                    (i & 2) ? kSharpYuvMatrixRec601Limited : kSharpYuvMatrixWebp},
          &result);
      save(out, &result);
    }
  }
  check(fclose(out) == 0 && fflush(stdout) == 0 && !ferror(stdout), "flush");
  return 0;
}
