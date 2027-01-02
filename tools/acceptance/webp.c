// SPDX-License-Identifier: BSD-3-Clause
// Public WebP APIs only. Keep each output separate, including intentionally stale requests.
#define _GNU_SOURCE
#include <webp/encode.h>
#include <pthread.h>
#include <stddef.h>
#include <sys/types.h>
#include "../fault/common.h"

typedef struct {
  WebPPicture pic;
  WebPConfig cfg;
  WebPMemoryWriter writer;
  int id, image, parallel, entered;
} Task;
static Task tasks[6];
static pthread_barrier_t barrier;

static void wait_for_peer(void) {
  int r = pthread_barrier_wait(&barrier);
  check(!r || r == PTHREAD_BARRIER_SERIAL_THREAD, "join");
}
static int store(const uint8_t* data, size_t len, const WebPPicture* p) {
  // writer is part of Task. Both worker encoders must be active at once.
  Task* t = (Task*)((char*)p->custom_ptr - offsetof(Task, writer));
  if (t->parallel && !t->entered++) wait_for_peer();
  return WebPMemoryWrite(data, len, p);
}
static void init(Task* t, int id, int image, int parallel) {
  t->id = id;
  t->image = image;
  t->parallel = parallel;
  check(WebPPictureInit(&t->pic) && WebPConfigInit(&t->cfg), "init");
  t->cfg.use_sharp_yuv = 1;
  t->cfg.exact = 1;
  t->cfg.method = 4;
  t->cfg.quality = 75;
  check(WebPValidateConfig(&t->cfg) && !t->cfg.lossless && !t->cfg.thread_level &&
        !t->cfg.preprocessing, "configuration");
  t->pic.width = W;
  t->pic.height = H;
  t->pic.use_argb = 1;
  check(WebPPictureImportRGBA(&t->pic, pixels[image], W*4) && t->pic.argb &&
        t->pic.use_argb && !t->pic.y && !t->pic.u && !t->pic.v, "import");
  t->pic.writer = store;
  t->pic.custom_ptr = &t->writer;
}
static void* encode(void* arg) {
  Task* t = arg;
  WebPPicture* p = &t->pic;
  WebPMemoryWriter* w = &t->writer;
  WebPMemoryWriterInit(w);
  check(!w->size && !w->mem, "new writer");
  const int fresh = p->use_argb;
  check(fresh || (p->y && p->u && p->v && p->a), "YUV not ready");
  if (t->parallel) wait_for_peer();
  const int ok = WebPEncode(&t->cfg,p);
  check(ok && !p->error_code && !p->use_argb && w->mem && w->size, "encoding");
  const size_t n = save(t->id,w->mem,w->size);
  flush_line(printf("{\"id\":%d,\"tid\":%d,\"image\":%d,\"parallel\":%d,\"fresh\":%d,"
      "\"pic\":%" PRIuPTR ",\"config\":%" PRIuPTR ",\"writer\":%" PRIuPTR ","
      "\"argb\":%" PRIuPTR ",\"y\":%" PRIuPTR ",\"result\":%d,\"size\":%zu}\n",
      t->id,(int)gettid(),t->image,t->parallel,fresh,P(p),P(&t->cfg),P(w),
      P(p->argb),P(p->y),ok,n));
  WebPMemoryWriterClear(w);
  return NULL;
}
int main(int argc, char** argv) {
  setup(argc,argv);
  init(&tasks[0],1,0,0);
  encode(&tasks[0]);
  if (!strcmp(argv[1],"known")) {
    WebPPictureFree(&tasks[0].pic);
    return 0;
  }
  check(!strcmp(argv[1],"series"), "mode");
  tasks[0].id = 2;
  encode(&tasks[0]);  // sharp flag still set, picture has ready YUV
  for (int i=1;i<=2;++i) {
    init(&tasks[i],i+2,i,0);
    encode(&tasks[i]);
  }
  init(&tasks[3],5,2,0);
  for (int i=5;i<105;++i) {
    tasks[3].id = i;
    encode(&tasks[3]);  // 1 fresh plus 99 resets, same picture
  }
  pthread_t threads[2];
  check(!pthread_barrier_init(&barrier,NULL,2), "barrier");
  for (int i=0;i<2;++i) {
    init(&tasks[4+i],105+i,i,1);
    check(!pthread_create(&threads[i],NULL,encode,&tasks[4+i]), "worker");
  }
  for (int i=0;i<2;++i) check(!pthread_join(threads[i],NULL), "worker exit");
  pthread_barrier_destroy(&barrier);
  for (int i=0;i<6;++i) WebPPictureFree(&tasks[i].pic);
  return 0;
}
