// SPDX-License-Identifier: BSD-3-Clause
// Linux/glibc diagnostic executable. No changes to either library.
// Only record calls made from the loaded SharpYUV object's executable segments.
#define _GNU_SOURCE
#include <inttypes.h>
#include <link.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#ifdef ENCODE
#include <webp/encode.h>
#else
#include <webp/sharpyuv/sharpyuv.h>
#include <webp/sharpyuv/sharpyuv_csp.h>
#endif

extern void* __libc_malloc(size_t);
extern void* __libc_calloc(size_t, size_t);
extern void* __libc_realloc(void*, size_t);
extern void __libc_free(void*);

typedef struct {
  uintptr_t pc, ptr;
  size_t bytes;
  int phase;
  char op;
} Event;
static Event events[1024];
static int count, phase, deny, rejected;
static uintptr_t base, lo, hi;
static const char* provider;
static const char* webp;

static void check(int ok, const char* msg) {
  if (!ok) {
    fprintf(stderr, "invalid %s\n", msg);
    exit(2);
  }
}

static int locate(struct dl_phdr_info* info, size_t size, void* opaque) {
  (void)size;
  (void)opaque;
  const char* path = info->dlpi_name;
  if (strstr(path, "/libwebp.so.")) webp = path;
  if (!strstr(path, "/libsharpyuv.so.")) return 0;
  check(provider == NULL, "multiple providers");
  provider = path;
  base = info->dlpi_addr;
  for (int i = 0; i < info->dlpi_phnum; ++i) {
    const ElfW(Phdr)* p = &info->dlpi_phdr[i];
    if (p->p_type == PT_LOAD && (p->p_flags & PF_X)) {
      check(!lo, "multiple executable segments");
      lo = base + p->p_vaddr;
      hi = lo + p->p_memsz;
    }
  }
  return 0;
}

static int ours(uintptr_t pc) { return phase && pc >= lo && pc < hi; }

static void note(char op, uintptr_t pc, size_t size, void* ptr) {
  if (!ours(pc)) return;
  if (count == 1024) _exit(90);
  events[count++] = (Event){pc - base, (uintptr_t)ptr, size, phase, op};
}

static int fail(uintptr_t pc, size_t size) {
  if (ours(pc) && deny && !rejected && size == 72) {
    rejected = 1;
    return 1;
  }
  return 0;
}

#define PC ((uintptr_t)__builtin_extract_return_addr(__builtin_return_address(0)))
void* malloc(size_t n) {
  uintptr_t pc = PC;
  void* p = fail(pc, n) ? NULL : __libc_malloc(n);
  note('m', pc, n, p);
  return p;
}
void* calloc(size_t n, size_t s) {
  uintptr_t pc = PC;
  void* p = fail(pc, n*s) ? NULL : __libc_calloc(n,s);
  note('c', pc, n*s, p);
  return p;
}
void free(void* p) {
  if (p) note('f', PC, 0, p);
  __libc_free(p);
}
void* realloc(void* p, size_t n) {
  note('r', PC, n, p); // The reviewer rejects unexpected reallocations.
  return __libc_realloc(p,n);
}

static long rss(void) {
  // ru_maxrss can inherit the pre-exec Python process high-water mark.
  char buf[8192];
  int fd = open("/proc/self/status",O_RDONLY);
  check(fd >= 0,"status");
  ssize_t n = read(fd,buf,sizeof(buf)-1);
  close(fd);
  check(n > 0,"status read");
  buf[n]=0;
  const char* line = strstr(buf,"VmHWM:");
  check(line != NULL,"VmHWM");
  return strtol(line+6,NULL,10);
}
static void put(const void* p, size_t n) {
  check(fwrite(p,1,n,stdout) == n, "write");
}

static int request(int id, int w, int h, int pad, int alpha, int pattern, int fault) {
  const int stride = 4*w + pad;
  const size_t bytes = (size_t)stride*h;
  uint8_t* rgba = malloc(bytes);
  check(rgba != NULL,"input");
  memset(rgba, 0xa5, bytes);
  for (int y = 0; y < h; y++) {
    for (int x = 0; x < w; x++) {
      uint8_t* p = rgba + (size_t)stride*y + 4*x;
      // Large memory controls use a periodic, 2x2-cell-aligned input.
      const int n = pattern ? x*37 + y*101 + (x*y)%89 : ((x>>4) + (y>>4)*3)%8;
      p[0] = 41 + 13*n;
      p[1] = 65 + 9*n;
      p[2] = 57 + 17*n;
      p[3] = alpha ? 1 + (x*7 + y*11)%255 : 255;
    }
  }
  if (id == 2) put(rgba, bytes);  // archive the exact frame before conversion
  size_t output = 0, caller = bytes;
  int ok, error = 0;
  long before, peak;
  deny = fault;
#ifdef ENCODE
  WebPConfig cfg;
  WebPPicture pic;
  WebPMemoryWriter writer;
  check(WebPConfigInit(&cfg) && WebPPictureInit(&pic),"init");
  cfg.use_sharp_yuv = 1;
  cfg.thread_level = 0;
  cfg.exact = 1;
  pic.width = w;
  pic.height = h;
  pic.use_argb = 1;
  WebPMemoryWriterInit(&writer);
  pic.writer = WebPMemoryWrite;
  pic.custom_ptr = &writer;
  check(WebPPictureImportRGBA(&pic, rgba, stride) && pic.argb && !pic.y && !writer.size, "fresh ARGB");
  caller += 4ull*pic.argb_stride*h;
  before = rss();
  phase = id;
#ifdef EXPLICIT
  ok = WebPPictureSharpARGBToYUVA(&pic);
#else
  ok = WebPEncode(&cfg,&pic);
#endif
  phase = 0;
  peak = rss();
  output = writer.size;
  error = pic.error_code;
  check(pic.y && pic.u && pic.v, "YUVA allocation");
#ifdef EXPLICIT
  check(!output && (fault ? !ok && error == VP8_ENC_ERROR_OUT_OF_MEMORY : ok && !error),
        "explicit result");
  if (ok) {
    const int cw=(w+1)/2, ch=(h+1)/2;
    output = (size_t)w*h + 2ull*cw*ch + (pic.a ? (size_t)w*h : 0);
    if (id > 1) {
      for (int y=0;y<h;y++) put(pic.y+y*pic.y_stride,w);
      for (int y=0;y<ch;y++) put(pic.u+y*pic.uv_stride,cw);
      for (int y=0;y<ch;y++) put(pic.v+y*pic.uv_stride,cw);
      if (pic.a) for (int y=0;y<h;y++) put(pic.a+y*pic.a_stride,w);
    }
  }
#else
  check(fault ? !ok && error == VP8_ENC_ERROR_OUT_OF_MEMORY && !output
              : ok && !error && output > 12 && !memcmp(writer.mem,"RIFF",4), "encoder result");
  if (id > 1 && output) put(writer.mem,output);
#endif
  WebPPictureFree(&pic);
  WebPMemoryWriterClear(&writer);
#else
  const int half = (w+1)/2;
  const size_t n = (size_t)w*h, uv = (size_t)half*((h+1)/2);
  const size_t total = n + 2*uv;
  uint8_t* plane = malloc(total);
  check(plane != NULL, "destination");
  memset(plane,0x5a,total);
  caller += total;
  const SharpYuvConversionMatrix* m = SharpYuvGetConversionMatrix(kSharpYuvMatrixWebp);
  check(m != NULL,"matrix");
  before = rss();
  phase = id;
#ifdef OPTIONS
  SharpYuvOptions opts;
  check(SharpYuvOptionsInit(m,&opts),"options");
  ok = SharpYuvConvertWithOptions(rgba,rgba+1,rgba+2,4,stride,8,plane,w,plane+n,half,
                                 plane+n+uv,half,8,w,h,&opts);
#else
  ok = SharpYuvConvert(rgba,rgba+1,rgba+2,4,stride,8,plane,w,plane+n,half,
                       plane+n+uv,half,8,w,h,m);
#endif
  phase = 0;
  peak = rss();
  check(ok == !fault, "direct result");
  if (fault) {
    size_t sentinel=0, zeros=0;
    for (size_t i=0; i<total; ++i) {
      sentinel += plane[i]==0x5a;
      zeros += plane[i]==0;
    }
    fprintf(stderr,"failed_plane %zu %zu %zu\n",total,sentinel,zeros);
  }
  output = ok ? total : 0;
  if (id > 1 && ok) put(plane,output);
  free(plane);
#endif
  fprintf(stderr, "request %d %d %d %d %d %d %d %d %zu %zu %ld %ld %d\n",
          id,w,h,pad,alpha,pattern,ok,error,caller,output,before,peak,rejected);
  free(rgba);
  return ok;
}

int main(int argc, char** argv) {
  check(argc==7, "width height pad partial_alpha pattern fault");
  int w=atoi(argv[1]), h=atoi(argv[2]), pad=atoi(argv[3]), a=atoi(argv[4]);
  int pattern=atoi(argv[5]), fault=atoi(argv[6]);
  check(w>=4 && w<=8192 && h>=4 && h<=6100 && pad>=0 && pad<=128,"dimensions");
  dl_iterate_phdr(locate,NULL);
  check(lo && hi>lo,"provider mapping");
  fprintf(stderr,"image %d %s %s %" PRIuPTR " %" PRIuPTR "\n",getpid(),provider,
          webp ? webp : "-",lo-base,hi-base);
  request(1,256,66,0,0,0,0);
  request(2,w,h,pad,a,pattern,0);
  if (fault) {
    request(3,w,h,pad,a,pattern,1);
    check(rejected,"required allocation not reached");
    request(4,w,h,pad,a,pattern,0);
  }
  for (int i=0; i<count; ++i) {
    Event e=events[i];
    fprintf(stderr,"event %d %c %" PRIuPTR " %zu %" PRIuPTR "\n",
            e.phase,e.op,e.pc,e.bytes,e.ptr);
  }
  return fflush(stdout)!=0;
}
