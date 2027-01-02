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
  check(argc == 4, "usage: webp MODE input.rgba output");
  const char* mode = argv[1];
  const int small = !strcmp(mode, "small") || !strcmp(mode, "planes-small");
  const int explicit = !strncmp(mode, "planes", 6);
  const int ready = !strcmp(mode, "ready");
  const int w = small ? 4 : 5, h = small ? 2 : 5;
  uint8_t pixels[5*5*4];
  FILE* in = fopen(argv[2], "rb");
  check(in && fread(pixels, 4, w*h, in) == (size_t)(w*h) &&
        fgetc(in) == EOF && !ferror(in) && !fclose(in), "RGBA input");

  WebPConfig cfg;
  WebPPicture pic;
  WebPMemoryWriter writer;
  check(WebPConfigInit(&cfg) && WebPPictureInit(&pic), "WebP ABI");
  cfg.quality = 75;
  cfg.method = 4;
  cfg.thread_level = 0;
  cfg.exact = 0;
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
  const int ok = explicit ? WebPPictureSharpARGBToYUVA(&pic) : WebPEncode(&cfg, &pic);
  check(ok == 1 && pic.error_code == VP8_ENC_OK, "WebP operation failed");

  FILE* output = fopen(argv[3], "wbx");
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
  return fflush(stdout) != 0 || ferror(stdout);
}
