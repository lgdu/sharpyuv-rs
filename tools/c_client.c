// SPDX-License-Identifier: BSD-3-Clause
// This single object is linked against libwebp's C reference, then both Rust libraries.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sharpyuv/sharpyuv.h>
#include <sharpyuv/sharpyuv_csp.h>

enum { W=35, H=13, CW=(W+1)/2, CH=(H+1)/2 };
static void run(int in, int out, int layout, int transfer) {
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
  assert(SharpYuvOptionsInit(&matrix,&opts));
  assert(opts.yuv_matrix==&matrix && opts.transfer_type==kSharpYuvTransferFunctionSrgb);
  opts.transfer_type=(SharpYuvTransferFunctionType) transfer;
  const int dir=last ? -1 : 1;
#define ARGS input[0],input[1],input[2],(layout==5 ? -step:step),dir*row,in, \
    y+(last?(H-1)*ys:0),dir*ys,u+(last?(CH-1)*us:0),dir*us,v+(last?(CH-1)*vs:0),dir*vs,out,W,H
  if(transfer==kSharpYuvTransferFunctionSrgb) {
    assert(SharpYuvConvert(ARGS,&matrix));
  } else {
    assert(SharpYuvConvertWithOptions(ARGS,&opts));
  }
#undef ARGS
  fwrite(&matrix,1,sizeof(matrix),stdout);
  fwrite(y,1,sizeof(y),stdout);
  fwrite(u,1,sizeof(u),stdout);
  fwrite(v,1,sizeof(v),stdout);
}
int main(void){
  const int bits[] = {8,10,12,16};
  assert(SharpYuvGetVersion()==SHARPYUV_VERSION);
  for(int i=0;i<kSharpYuvMatrixNum;i++){
    const SharpYuvConversionMatrix* m=SharpYuvGetConversionMatrix((SharpYuvMatrixType)i);
    assert(m);
    fwrite(m,1,sizeof(*m),stdout);
  }
  assert(!SharpYuvGetConversionMatrix(kSharpYuvMatrixNum));
  assert(!SharpYuvOptionsInit(NULL,NULL));
  SharpYuvOptions opts;
  assert(!SharpYuvOptionsInitInternal(SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp),&opts,0x00030001));
  for(int i=0;i<4;i++) for(int j=0;j<3;j++) for(int l=0;l<6;l++){
    for(int t=1;t<=18;t++){
      if(t!=2 && t!=3) run(bits[i],bits[j],l,t);
    }
  }
  return ferror(stdout)!=0;
}
