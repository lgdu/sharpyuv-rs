// SPDX-License-Identifier: BSD-3-Clause
#include "common.h"
#include <stddef.h>
#include <webp/encode.h>

// Fix the ELF64 layout used for independent picture snapshots in the VM.
_Static_assert(offsetof(WebPPicture,y)==16 && offsetof(WebPPicture,argb)==72 &&
               offsetof(WebPPicture,custom_ptr)==104 && offsetof(WebPPicture,error_code)==136 &&
               offsetof(WebPPicture,memory_)==224 && sizeof(WebPPicture)==256, "WebP ABI");
_Static_assert(VP8_ENC_ERROR_OUT_OF_MEMORY==1, "error ABI");

static size_t copy(uint8_t* dst, const uint8_t* p, int stride, int w, int h) {
  check(p && stride>=w,"plane layout");
  for (int j=0;j<h;j++) memcpy(dst+j*w,p+j*stride,w);
  return w*h;
}

int main(int argc, char** argv) {
  setup(argc,argv);
  const int full = !strcmp(argv[1],"encode");
  check((full || !strcmp(argv[1],"explicit")) && !strcmp(argv[2],"valid"),"entry");
  WebPPicture pics[N];
  WebPConfig cfg[N];
  WebPMemoryWriter writers[N];
  // All three pictures and writers stay live. No address can be recycled.
  for (int i=0;i<N;i++) {
    WebPPicture *p = pics+i;
    WebPConfig *c = cfg+i;
    WebPMemoryWriter *w = writers+i;
    check(WebPConfigInit(c) && WebPPictureInit(p),"init");
    c->use_sharp_yuv = 1;
    c->exact = 1;
    c->quality = 75;
    c->method = 4;
    check(WebPValidateConfig(c) && !c->lossless && !c->preprocessing && !c->thread_level,"config");
    p->width=W; p->height=H; p->use_argb=1;
    check(WebPPictureImportRGBA(p,pixels[i],4*W) && p->argb && p->argb_stride==W &&
          p->use_argb && !p->y && !p->u && !p->v && !p->a && !p->error_code,"new ARGB");
    WebPMemoryWriterInit(w);
    check(!w->mem && !w->size && !w->max_size,"empty writer");
    p->writer=WebPMemoryWrite;
    p->custom_ptr=w;
    flush_line(printf("{\"id\":%d,\"pid\":%ld,\"entry\":\"%s\",\"picture\":%" PRIuPTR
        ",\"rgba\":%" PRIuPTR ",\"argb\":%" PRIuPTR ",\"writer\":%" PRIuPTR
        ",\"config\":%" PRIuPTR ",\"sharp\":%d,\"lossless\":%d,\"exact\":%d,"
        "\"preprocessing\":%d,\"quality\":%.0f,\"method\":%d,\"threads\":%d,\"initial\":%zu}\n",
        i+1,(long)getpid(),argv[1],P(p),P(pixels[i]),P(p->argb),P(w),P(c),c->use_sharp_yuv,
        c->lossless,c->exact,c->preprocessing,c->quality,c->method,c->thread_level,w->size));
    const int ok = full ? WebPEncode(c,p) : WebPPictureSharpARGBToYUVA(p);
    const int error = p->error_code;
    size_t size = 0;
    if (ok && full) {
      check(w->mem && w->size>0,"encoded bytes");
      size=save(i+1,w->mem,w->size);
    } else if (ok) {
      uint8_t data[68];
      size+=copy(data,p->y,p->y_stride,W,H);
      size+=copy(data+size,p->u,p->uv_stride,UV,UV);
      size+=copy(data+size,p->v,p->uv_stride,UV,UV);
      size+=copy(data+size,p->a,p->a_stride,W,H);
      size=save(i+1,data,size);
    }
    flush_line(printf("{\"id\":%d,\"pid\":%ld,\"result\":%d,\"error\":%d,\"bytes\":%zu,"
        "\"mem\":%" PRIuPTR ",\"size\":%zu,\"capacity\":%zu,\"use_argb\":%d,"
        "\"planes\":[%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d]}\n",
        i+1,(long)getpid(),ok,error,size,P(w->mem),w->size,w->max_size,p->use_argb,
        P(p->y),p->y_stride,P(p->u),p->uv_stride,P(p->v),p->uv_stride,P(p->a),p->a_stride));
    check((ok==1 && error==VP8_ENC_OK) ||
          (i==1 && !ok && error==VP8_ENC_ERROR_OUT_OF_MEMORY),"WebP status");
    check((ok && full) || (!w->mem && !w->size && !w->max_size),"unexpected writer");
  }
  for (int i=0;i<N;i++) {
    WebPMemoryWriterClear(writers+i);
    WebPPictureFree(pics+i);
  }
  return 0;
}
