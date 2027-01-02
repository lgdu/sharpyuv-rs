// SPDX-License-Identifier: BSD-3-Clause
// Standalone public WebP API consumer. One fresh picture per process.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <webp/encode.h>

static void check(int ok, const char* reason) {
  if (!ok) {
    fprintf(stderr, "%s\n", reason);
    exit(EXIT_FAILURE);
  }
}

static void plane(FILE* file, const uint8_t* p, int stride, int w, int h) {
  check(p && stride >= w, "missing or short plane");
  for (int y = 0; y < h; ++y) {
    check(fwrite(p + stride*y, 1, w, file) == (size_t)w, "plane write");
  }
}

int main(int argc, char** argv) {
  check(argc == 7, "usage: webp entry mode width height input output");
  const char* entry = argv[1];
  const char* mode = argv[2];
  const int explicit = !strcmp(entry, "explicit");
  const int ready = !strcmp(mode, "ready");
  const int w = atoi(argv[3]), h = atoi(argv[4]);
  check(w > 0 && h > 0 && w <= 16383 && h <= 16383, "dimensions");
  uint8_t* pixels = malloc(4*w*h);
  FILE* in = fopen(argv[5], "rb");
  check(pixels && in && fread(pixels, 4, w*h, in) == (size_t)(w*h) &&
        fgetc(in) == EOF && !ferror(in) && !fclose(in), "RGBA input");
  if (!strcmp(entry, "rgb") || !strcmp(entry, "rgba")) {
    uint8_t* data = NULL;
    int rgb = !strcmp(entry, "rgb");
    if (rgb) {
      for (int i = 0; i < w*h; ++i) memmove(pixels+3*i, pixels+4*i, 3);
    }
    size_t n = rgb ? WebPEncodeRGB(pixels, w, h, 3*w, 75, &data)
                   : WebPEncodeRGBA(pixels, w, h, 4*w, 75, &data);
    FILE* out = fopen(argv[6], "wbx");
    check(n && data && out && fwrite(data, 1, n, out) == n && !fclose(out), "encode");
    printf("{\"bytes\":%zu,\"result\":1,\"writer\":%" PRIuPTR "}\n", n, (uintptr_t)data);
    WebPFree(data);
    free(pixels);
    return fflush(stdout) != 0 || ferror(stdout);
  }
  check(explicit || !strcmp(entry, "encode"), "entry");
  WebPConfig cfg;
  WebPPicture pic;
  WebPMemoryWriter writer;
  check(WebPConfigInit(&cfg) && WebPPictureInit(&pic), "WebP ABI");
  cfg.quality = !strcmp(mode, "q30") ? 30 : !strcmp(mode, "q95") ? 95 : 75;
  cfg.method = !strcmp(mode, "m0") ? 0 : !strcmp(mode, "m6") ? 6 : 4;
  cfg.thread_level = !strcmp(mode, "mt");
  cfg.exact = !strcmp(mode, "exact");
  cfg.preprocessing = !strcmp(mode, "compat") ? 4 : 0;
  cfg.use_sharp_yuv = !cfg.preprocessing && strcmp(mode, "off") != 0;
  cfg.lossless = !strcmp(mode, "lossless");
  check(WebPValidateConfig(&cfg), "WebP configuration");
  pic.width = w;
  pic.height = h;
  pic.use_argb = 1;
  check(WebPPictureImportRGBA(&pic, pixels, w*4) && pic.use_argb &&
        pic.argb && pic.argb_stride >= w, "fresh ARGB");
  if (ready) {
    check(WebPPictureARGBToYUVA(&pic, WEBP_YUV420) && !pic.use_argb &&
          pic.y && pic.u && pic.v, "preconverted image");
  }
  WebPMemoryWriterInit(&writer);
  check(!writer.mem && !writer.size, "nonempty writer");
  pic.writer = WebPMemoryWrite;
  pic.custom_ptr = &writer;
  const int argb = pic.use_argb;
  const uintptr_t first = (uintptr_t)pic.argb;
  const int ok = explicit ? (!strcmp(mode, "off") ? WebPPictureARGBToYUVA(&pic, WEBP_YUV420)
                                               : WebPPictureSharpARGBToYUVA(&pic))
                          : WebPEncode(&cfg, &pic);
  check(ok == 1 && pic.error_code == VP8_ENC_OK, "WebP operation failed");

  FILE* output = fopen(argv[6], "wbx");
  check(output != NULL, "fresh output");
  if (explicit) {
    const int cw = (w+1)/2, ch = (h+1)/2;
    check(!pic.use_argb && !writer.size, "explicit conversion");
    plane(output, pic.y, pic.y_stride, w, h);
    plane(output, pic.u, pic.uv_stride, cw, ch);
    plane(output, pic.v, pic.uv_stride, cw, ch);
    if (pic.a) plane(output, pic.a, pic.a_stride, w, h);
  } else {
    check(writer.mem && writer.size > 0 &&
          fwrite(writer.mem, 1, writer.size, output) == writer.size, "WebP output");
  }
  long size = ftell(output);
  check(size > 0 && !fclose(output), "output flush");
  printf("{\"mode\":\"%s\",\"width\":%d,\"height\":%d,\"quality\":%.0f,"
         "\"method\":%d,\"threads\":%d,\"exact\":%d,\"sharp\":%d,\"preprocessing\":%d,"
         "\"lossless\":%d,\"argb\":%d,\"pixels\":%" PRIuPTR ",\"config\":%" PRIuPTR
         ",\"picture\":%" PRIuPTR ",\"writer\":%" PRIuPTR ",\"bytes\":%ld,"
         "\"planes\":[%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d,%" PRIuPTR ",%d],"
         "\"result\":%d,\"error\":%d}\n",
         mode, w, h, cfg.quality, cfg.method, cfg.thread_level, cfg.exact, cfg.use_sharp_yuv,
         cfg.preprocessing, cfg.lossless, argb, first, (uintptr_t)&cfg, (uintptr_t)&pic,
         (uintptr_t)writer.mem, size,
         (uintptr_t)pic.y, pic.y_stride, (uintptr_t)pic.u, pic.uv_stride,
         (uintptr_t)pic.v, pic.uv_stride, (uintptr_t)pic.a, pic.a_stride, ok, pic.error_code);
  WebPMemoryWriterClear(&writer);
  WebPPictureFree(&pic);
  free(pixels);
  return fflush(stdout) != 0 || ferror(stdout);
}
