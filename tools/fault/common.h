// SPDX-License-Identifier: BSD-3-Clause
// Private to the two acceptance executables. No allocator or conversion hooks.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define P(x) ((uintptr_t)(x))
enum { W=5, H=5, N=3, UV=3, SIZE=4*W*H };
static uint8_t pixels[N][SIZE];
static const char *directory;

static void check(int ok, const char* what) {
  if (!ok) {
    fprintf(stderr, "fault client: %s\n", what);
    exit(EXIT_FAILURE);
  }
}

static void setup(int argc, char** argv) {
  check(argc == 5, "entry depth input output-directory");
  FILE *f = fopen(argv[3],"rb");
  check(f && fread(pixels,1,sizeof(pixels),f)==sizeof(pixels) &&
        fgetc(f)==EOF && !ferror(f) && fclose(f)==0,"input length");
  directory = argv[4];
}

static size_t save(int id, const void *data, size_t len) {
  char path[256];
  const int n = snprintf(path,sizeof(path),"%s/%d.bin",directory,id);
  check(n>0 && n<(int)sizeof(path) && len>0, "output name or length");
  FILE *file = fopen(path,"wbx");
  check(file!=NULL && fwrite(data,1,len,file)==len && !ferror(file) &&
        fclose(file)==0,"write");
  return len;
}

static void flush_line(int len) {
  check(len>0 && fflush(stdout)==0 && !ferror(stdout),"event log");
}
