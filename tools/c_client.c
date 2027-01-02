// SPDX-License-Identifier: BSD-3-Clause
// One object per assertion mode, reused across libraries. With no arguments
// stdout is the historical binary stream also used in the SDK smoke test.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sharpyuv/sharpyuv.h>
#include <sharpyuv/sharpyuv_csp.h>

enum { W=35, H=13, CW=(W+1)/2, CH=(H+1)/2 };
static FILE *events, *arguments, *inputs;
static int skip, reject;

static void check(int ok, const char* what) {
  if (!ok) {
    fprintf(stderr, "C client: %s\n", what);
    exit(EXIT_FAILURE);
  }
}

static size_t emit(const void* data, size_t size) {
  const size_t written = fwrite(data, 1, size, stdout);
  check(written == size, "short write");
  return written;
}

static void run(int id, int in, int out, int layout, int transfer) {
  const int s = in == 8 ? 1 : 2;
  const int o = out == 8 ? 1 : 2;
  const int planar = layout == 1;
  const int last = layout == 4 || layout == 5;
  const int step = (planar ? 1 : layout == 2 ? 4 : 3) * s;
  const int row = W*step + (layout >= 2 ? 6*s : 0);
  const int ys = o*(W + (layout >= 2 ? 4 : 0));
  const int us = o*(CW + (layout >= 2 ? 1 : 0));
  const int vs = o*(CW + (layout >= 2 ? 2 : 0));
  _Alignas(2) uint8_t rgb[2*H*(4*W+6)];
  _Alignas(2) uint8_t y[2*(W+4)*H],u[2*(CW+1)*CH],v[2*(CW+2)*CH];
  memset(rgb,0xcd,sizeof(rgb));
  memset(y,0xba,sizeof(y));
  memset(u,0xab,sizeof(u));
  memset(v,0xac,sizeof(v));
  uint8_t *input[3];
  for(int k=0;k<3;k++) {
    input[k]=rgb+(planar ? k*row*H : (layout==3 ? 2-k : k)*s);
    for(int j=0;j<H;j++) for(int i=0;i<W;i++){
      uint16_t code=(uint16_t)((i*987+j*1237+k*9041+i*j*793)&((1u<<in)-1));
      uint8_t *p=input[k]+i*step+j*row;
      if(s==1) *p=(uint8_t)code;
      else memcpy(p,&code,sizeof(code));
    }
    if(last) input[k]+=(H-1)*row;
    if(layout==5) input[k]+=(W-1)*step;
  }
  const SharpYuvColorSpace space={0.2627f,0.0593f,out,layout%2 ? kSharpYuvRangeFull:kSharpYuvRangeLimited};
  SharpYuvConversionMatrix matrix;
  SharpYuvComputeConversionMatrix(&space,&matrix);
  SharpYuvOptions opts;
  const int initialized = SharpYuvOptionsInit(&matrix,&opts);
  check(initialized == 1 && opts.yuv_matrix == &matrix &&
        opts.transfer_type == kSharpYuvTransferFunctionSrgb, "options init");
  opts.transfer_type=(SharpYuvTransferFunctionType) transfer;
  const int dir=last ? -1 : 1;
  const int direct = transfer == kSharpYuvTransferFunctionSrgb;
  const char* entry = direct ? "SharpYuvConvert" : "SharpYuvConvertWithOptions";
#define RECORD(event, value) do { \
  if (events) check(fprintf(events, "%d,%d,%d,%d,%d,%s,%s,%d\n", \
      id,in,out,layout,transfer,entry,event,(int)(value)) > 0, "event write"); \
} while (0)
#define ARGS input[0],input[1],input[2],(layout==5 ? -step:step),dir*row,in, \
    y+(last?(H-1)*ys:0),dir*ys,u+(last?(CH-1)*us:0),dir*us,v+(last?(CH-1)*vs:0),dir*vs, \
    (reject ? 9 : out),W,H
  if (arguments) {
    // Independent caller-side ABI data. Keep the historical output format.
    check(fwrite(rgb, 1, sizeof(rgb), inputs) == sizeof(rgb), "input log");
    check(fprintf(arguments, "%d,%" PRIuPTR ",%" PRIuPTR ",%" PRIuPTR
                  ",%d,%d,%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR
                  ",%d,%d,%d,%d,%" PRIuPTR ",%" PRIuPTR ",%d,%d,%" PRIuPTR "\n",
                  id, (uintptr_t)input[0], (uintptr_t)input[1], (uintptr_t)input[2],
                  layout == 5 ? -step : step, dir*row, in,
                  (uintptr_t)(y+(last?(H-1)*ys:0)), dir*ys,
                  (uintptr_t)(u+(last?(CH-1)*us:0)), dir*us,
                  (uintptr_t)(v+(last?(CH-1)*vs:0)), dir*vs,
                  reject ? 9 : out, W, H, direct ? (uintptr_t)&matrix : (uintptr_t)&opts,
                  (uintptr_t)&matrix, (int)opts.transfer_type, initialized,
                  (uintptr_t)rgb) > 0, "argument log");
  }
  if (!skip) {
    RECORD("call", 1);
    const int result = direct ? SharpYuvConvert(ARGS,&matrix)
                              : SharpYuvConvertWithOptions(ARGS,&opts);
    RECORD("return", result);
    check(result == 1, entry);
  }
#undef ARGS
  size_t written = emit(&matrix, sizeof(matrix));
  written += emit(y, sizeof(y));
  written += emit(u, sizeof(u));
  written += emit(v, sizeof(v));
  RECORD("output", written);
#undef RECORD
}
int main(int argc, char** argv) {
  const int audit = argc == 5 || argc == 6;
  const int known = argc == 6 && !strcmp(argv[5], "--known");
  if (argc > 1) {
    // The two fault modes are exclusively for testing the external counter.
    const int option = argc == 3 || argc == 6;
    skip = option && !strcmp(argv[argc-1], "--skip");
    reject = option && !strcmp(argv[argc-1], "--reject");
    check(argc == 2 || argc == 5 || skip || reject || known,
          "usage: client [events [arguments inputs ready] [--skip|--reject|--known]]");
    if (audit) {
      // The observer takes an external mapping snapshot before opening the start gate.
      FILE* ready = fopen(argv[4], "rb");
      check(ready && fgetc(ready) == 1 && fclose(ready) == 0, "start gate");
      arguments = fopen(argv[2], "wx");
      inputs = fopen(argv[3], "wbx");
      check(arguments && inputs, "fresh audit files");
    }
    events = fopen(argv[1], "wx");
    check(events != NULL, "new event file required");
#ifdef NDEBUG
    const int ndebug = 1;
#else
    const int ndebug = 0;
#endif
    check(fprintf(events, "ndebug,%d\n", ndebug) > 0, "event header");
  }
  const int bits[] = {8,10,12,16};
  check(SharpYuvGetVersion() == SHARPYUV_VERSION, "version");
  for(int i=0;i<kSharpYuvMatrixNum;i++){
    const SharpYuvConversionMatrix* m=SharpYuvGetConversionMatrix((SharpYuvMatrixType)i);
    check(m != NULL, "missing matrix");
    emit(m, sizeof(*m));
  }
  check(SharpYuvGetConversionMatrix(kSharpYuvMatrixNum) == NULL, "invalid preset");
  check(!SharpYuvOptionsInit(NULL,NULL), "null init");
  SharpYuvOptions opts;
  check(!SharpYuvOptionsInitInternal(SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp),
                                     &opts, 0x00030001), "invalid version");
  int id = 0;
  if (known) {
    run(++id, 8, 8, 0, 13);
    run(++id, 12, 12, 5, 9);
  } else for(int i=0;i<4;i++) for(int j=0;j<3;j++) for(int l=0;l<6;l++){
    for(int t=1;t<=18;t++){
      if(t!=2 && t!=3) run(++id,bits[i],bits[j],l,t);
    }
  }
  check(fflush(stdout) == 0 && !ferror(stdout), "output flush");
  if (events) check(fclose(events) == 0, "event flush");
  if (arguments) check(fclose(arguments) == 0, "argument flush");
  if (inputs) check(fclose(inputs) == 0, "input flush");
  return 0;
}
