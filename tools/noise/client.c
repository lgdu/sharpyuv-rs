// SPDX-License-Identifier: BSD-3-Clause
// Standalone callers. Only the API invocation is inside the measured interval.
#define _GNU_SOURCE
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef DIRECT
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
#else
#include <webp/encode.h>
#endif
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"failure %d\n",__LINE__); exit(2); } } while (0)
#define PTR(x) ((uintptr_t)(x))
typedef struct {
  int sample, warm, lane, tid, cpu, result, error, step, stride, fresh;
  uint64_t start, end;
  uintptr_t pixels, pic, config, writer, y, u, v;
  size_t size;
  uint8_t *out;
#ifndef DIRECT
  WebPPicture picture;
  WebPConfig cfg;
  WebPMemoryWriter mem;
#endif
} Record;
static Record rows[32];
static int count, timing;
static const char *mode;
static const int widths[]={39,11,22,768}, heights[]={31,7,18,512};
static uint8_t *source[4];

static uint64_t now(void) {
  struct timespec t;
  CHECK(!clock_gettime(CLOCK_MONOTONIC,&t));
  return t.tv_sec*UINT64_C(1000000000)+t.tv_nsec;
}
static void pin(int lane) {
  cpu_set_t mask;
  CPU_ZERO(&mask);
  CPU_SET(lane,&mask);
  CHECK(!sched_setaffinity(0,sizeof(mask),&mask));
}
static void add(int sample,int warm,int lane) {
  CHECK(count<32);
  rows[count++]=(Record){.sample=sample,.warm=warm,.lane=lane};
}
#ifndef DIRECT
static pthread_barrier_t gate;
#endif

static void run(Record *r) {
  int k=r->sample,w=widths[k],h=heights[k];
  r->tid=gettid();
  r->cpu=sched_getcpu();
  CHECK(r->cpu==r->lane);
#ifdef DIRECT
  const int rgb=!strcmp(mode,"rgb");
  const int step=rgb?3:4, stride=w*step+(!strcmp(mode,"pad")?23:0);
  const int cw=(w+1)/2,ch=(h+1)/2,ys=w+8,cs=cw+8;
  uint8_t *src=malloc(stride*h);
  CHECK(src);
  memset(src,0xb7,stride*h);
  for(int j=0;j<h;j++) for(int i=0;i<w;i++) {
    const uint8_t *p=source[k]+4*(w*j+i);
    uint8_t *q=src+stride*j+step*i;
    q[0]=p[rgb?0:2]; q[1]=p[1]; q[2]=p[rgb?2:0];
    if(!rgb) q[3]=p[3];
  }
  r->step=step; r->stride=stride; r->pixels=PTR(src);
  r->size=ys*h+2*cs*ch;
  uint8_t *y=r->out=malloc(r->size);
  CHECK(y);
  uint8_t *u=y+ys*h,*v=u+cs*ch;
  memset(y,0xa5,r->size);
  r->y=PTR(y); r->u=PTR(u); r->v=PTR(v);
  const SharpYuvConversionMatrix *matrix=SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp);
  CHECK(matrix);
  if(timing) r->start=now();
  r->result=SharpYuvConvert(src+(rgb?0:2),src+1,src+(rgb?2:0),step,stride,8,
                            y,ys,u,cs,v,cs,8,w,h,matrix);
  if(timing) r->end=now();
  free(src);
#else
  WebPConfig *cfg=&r->cfg;
  WebPPicture *pic=&r->picture;
  WebPMemoryWriter *mem=&r->mem;
  CHECK(WebPConfigInit(cfg) && WebPPictureInit(pic));
  cfg->method=4; cfg->quality=75; cfg->use_sharp_yuv=1;
  CHECK(WebPValidateConfig(cfg) && !cfg->thread_level && !cfg->exact &&
        !cfg->lossless && !cfg->preprocessing);
  pic->width=w; pic->height=h; pic->use_argb=1;
  CHECK(WebPPictureImportRGBA(pic,source[k],w*4));
  WebPMemoryWriterInit(mem);
  pic->writer=WebPMemoryWrite; pic->custom_ptr=mem;
  r->fresh=pic->use_argb && pic->argb && !pic->y && !pic->u && !pic->v && !mem->mem && !mem->size;
  CHECK(r->fresh && pic->argb_stride==w);
  r->pixels=PTR(pic->argb); r->pic=PTR(pic); r->config=PTR(cfg);
  r->step=4; r->stride=4*w;
  if(!strcmp(mode,"duo")) {
    int rc=pthread_barrier_wait(&gate);
    CHECK(!rc || rc==PTHREAD_BARRIER_SERIAL_THREAD);
  }
  if(timing) r->start=now();
  r->result=WebPEncode(cfg,pic);
  if(timing) r->end=now();
  r->error=pic->error_code; r->writer=PTR(mem->mem);
  r->size=mem->size; r->out=mem->mem;
  r->y=PTR(pic->y); r->u=PTR(pic->u); r->v=PTR(pic->v);
  CHECK(!pic->use_argb && !r->error && r->size && r->out);
  WebPPictureFree(pic);
#endif
  CHECK(r->result==1 && sched_getcpu()==r->lane);
}
#ifndef DIRECT
static void *worker(void *arg) {
  int lane=(int)PTR(arg);
  pin(lane);
  for(int i=lane;i<count;i+=2) run(rows+i);
  return NULL;
}
#endif
int main(int argc,char **argv) {
  CHECK(argc==8);
  mode=argv[1]; timing=!strcmp(argv[2],"measure");
  CHECK(timing || !strcmp(argv[2],"check"));
  pin(0);
  for(int k=0;k<4;k++) {
    size_t n=4*widths[k]*heights[k];
    FILE *in=fopen(argv[3+k],"rb");
    source[k]=malloc(n);
    CHECK(in && source[k] && fread(source[k],1,n,in)==n && fgetc(in)==EOF && !fclose(in));
  }
#ifdef DIRECT
  CHECK(!strcmp(mode,"rgb") || !strcmp(mode,"bgra") || !strcmp(mode,"pad"));
  SharpYuvInit(native);
  for(int i=0;i<6;i++) add(0,i<2,0);
  for(int i=0;i<2;i++) add(3,i==0,0);
  for(int i=0;i<count;i++) run(rows+i);
#else
  if(!strcmp(mode,"duo")) {
    pthread_t threads[2];
    for(int i=0;i<4;i++) add(3,i<2,i%2);
    CHECK(!pthread_barrier_init(&gate,NULL,2));
    for(uintptr_t i=0;i<2;i++) CHECK(!pthread_create(threads+i,NULL,worker,(void*)i));
    for(int i=0;i<2;i++) CHECK(!pthread_join(threads[i],NULL));
    CHECK(!pthread_barrier_destroy(&gate));
  } else {
    if(!strcmp(mode,"gate")) add(2,0,0);
    else {
      CHECK(!strcmp(mode,"serial"));
      for(int i=0;i<6;i++) for(int j=0;j<3;j++) add(j,i<2,0);
      for(int i=0;i<2;i++) add(3,i==0,0);
    }
    for(int i=0;i<count;i++) run(rows+i);
  }
#endif
  FILE *out=fopen(argv[7],"wbx");
  CHECK(out);
  for(int i=0;i<count;i++) {
    Record *r=rows+i;
    CHECK(fwrite(r->out,1,r->size,out)==r->size);
    printf("{\"i\":%d,\"sample\":%d,\"warm\":%d,\"lane\":%d,\"cpu\":%d,\"pid\":%d,\"tid\":%d,"
           "\"result\":%d,\"error\":%d,\"size\":%zu,\"step\":%d,\"stride\":%d,\"fresh\":%d,"
           "\"start\":%"PRIu64",\"end\":%"PRIu64",\"pixels\":%"PRIuPTR",\"picture\":%"PRIuPTR","
           "\"config\":%"PRIuPTR",\"writer\":%"PRIuPTR",\"y\":%"PRIuPTR",\"u\":%"PRIuPTR",\"v\":%"PRIuPTR"}\n",
           i,r->sample,r->warm,r->lane,r->cpu,getpid(),r->tid,r->result,r->error,r->size,r->step,r->stride,
           r->fresh,r->start,r->end,r->pixels,r->pic,r->config,r->writer,r->y,r->u,r->v);
#ifdef DIRECT
    free(r->out);
#else
    WebPMemoryWriterClear(&r->mem);
#endif
  }
  CHECK(!fclose(out) && !fflush(stdout));
  return 0;
}
