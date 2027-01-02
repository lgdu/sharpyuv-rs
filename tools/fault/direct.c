// SPDX-License-Identifier: BSD-3-Clause
#include "common.h"
#include <webp/sharpyuv/sharpyuv.h>
#include <webp/sharpyuv/sharpyuv_csp.h>

int main(int argc, char** argv) {
  setup(argc,argv);
  const int opt = !strcmp(argv[1],"options");
  check(opt || !strcmp(argv[1],"convert"),"entry");
  const int invalid = !strcmp(argv[2],"invalid");
  check(invalid || !strcmp(argv[2],"valid"),"depth");
  const SharpYuvConversionMatrix* m = SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp);
  check(m && SharpYuvGetVersion()==SHARPYUV_VERSION,"version/matrix");
  SharpYuvOptions options[N];
  uint8_t dst[N][43];
  for (int i=0;i<N;i++) {
    const uint8_t* src = pixels[i];
    uint8_t* y = dst[i];
    memset(y,0xa5,sizeof(dst[i]));
    const int bits = invalid && i==1 ? 9 : 8;
    check(SharpYuvOptionsInit(m,options+i)==1 && options[i].yuv_matrix==m &&
          options[i].transfer_type==kSharpYuvTransferFunctionSrgb,"options");
    flush_line(printf("{\"id\":%d,\"pid\":%ld,\"entry\":\"%s\",\"matrix\":%" PRIuPTR
          ",\"args\":[%" PRIuPTR ",%" PRIuPTR ",%" PRIuPTR ",4,20,8,%" PRIuPTR
          ",5,%" PRIuPTR ",3,%" PRIuPTR ",3,%d,5,5,%" PRIuPTR "]}\n",i+1,(long)getpid(),argv[1],
          P(m),P(src),P(src+1),P(src+2),P(y),P(y+25),P(y+34),bits,opt?P(options+i):P(m)));
#define ARGS src,src+1,src+2,4,20,8,y,5,y+25,3,y+34,3,bits,5,5
    const int ok = opt ? SharpYuvConvertWithOptions(ARGS,options+i) : SharpYuvConvert(ARGS,m);
#undef ARGS
    const size_t size = ok ? save(i+1,y,43) : 0;
    flush_line(printf("{\"id\":%d,\"pid\":%ld,\"result\":%d,\"bytes\":%zu,\"storage\":\"",
                      i+1,(long)getpid(),ok,size));
    for (int k=0;k<43;k++) check(printf("%02x",y[k])==2,"hex dump");
    flush_line(printf("\"}\n"));
    check((ok==1 || (i==1 && ok==0)) && (!invalid || i!=1 || !ok),"return");
  }
  return 0;
}
