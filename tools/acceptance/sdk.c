// SPDX-License-Identifier: BSD-3-Clause
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include <webp/sharpyuv/sharpyuv.h>
#include <sharpyuv/sharpyuv_csp.h>

_Static_assert(sizeof(SharpYuvOptions)==16 && _Alignof(SharpYuvOptions)==8 &&
               offsetof(SharpYuvOptions, transfer_type)==8, "LP64 options");
_Static_assert(sizeof(SharpYuvColorSpace)==16 && _Alignof(SharpYuvColorSpace)==4 &&
               offsetof(SharpYuvColorSpace, kb)==4 && offsetof(SharpYuvColorSpace, bit_depth)==8 &&
               offsetof(SharpYuvColorSpace, range)==12, "color space");
_Static_assert(sizeof(SharpYuvConversionMatrix)==48 && _Alignof(SharpYuvConversionMatrix)==4 &&
               offsetof(SharpYuvConversionMatrix, rgb_to_u)==16 &&
               offsetof(SharpYuvConversionMatrix, rgb_to_v)==32, "matrix");

int main(void) {
  const SharpYuvConversionMatrix* m = SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp);
  SharpYuvOptions o;
  unsigned char pixels[75], y[25], u[9], v[9];
  for (int i = 0; i < 75; i++) pixels[i] = (unsigned char)(i*17);
  Dl_info info;
  if (!dladdr((void*)SharpYuvGetVersion,&info)) return 2;
  char* path = realpath(info.dli_fname,NULL);
  if (!path) return 4;
  fprintf(stderr, "%s\n", path);
  if (!m || SharpYuvGetVersion() != SHARPYUV_VERSION || !SharpYuvOptionsInit(m,&o)) return 2;
  if (o.yuv_matrix != m || o.transfer_type != kSharpYuvTransferFunctionSrgb) return 5;
  SharpYuvColorSpace cs = {0.299f,0.114f,8,kSharpYuvRangeLimited};
  SharpYuvConversionMatrix computed;
  SharpYuvComputeConversionMatrix(&cs,&computed);
  if (memcmp(&computed,SharpYuvGetConversionMatrix(kSharpYuvMatrixRec601Limited),
             sizeof(computed))) return 6;
  if (!SharpYuvConvertWithOptions(pixels,pixels+1,pixels+2,3,15,8,y,5,u,3,v,3,8,5,5,&o)) return 3;
  printf("%s\n%d\n",path,SharpYuvGetVersion());
  free(path);
  for (int i=0;i<25;i++) printf("%02x",y[i]);
  for (int i=0;i<9;i++) printf("%02x",u[i]);
  for (int i=0;i<9;i++) printf("%02x",v[i]);
  return puts("")<0;
}
