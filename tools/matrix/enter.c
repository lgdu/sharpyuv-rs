// SPDX-License-Identifier: BSD-3-Clause
// VM-only exec wrapper, lives outside the runtime root.
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char** argv) {
  if (argc < 4 || strncmp(argv[3],argv[1],strlen(argv[1]))) return 125;
  char pwd[128];
  if (snprintf(pwd,sizeof(pwd),"PWD=%s",argv[2]) >= (int)sizeof(pwd)) return 125;
  char* env[] = {"COLUMNS=80","LC_ALL=C","LINES=24","PATH=/usr/bin:/bin",pwd,"SHELL=/bin/sh",
#ifdef __aarch64__
                 "SHLVL=1",
#endif
                 NULL};
  argv[3] += strlen(argv[1]);
  if (chroot(argv[1]) || chdir(argv[2])) return 126;
  execve(argv[3],argv+3,env);
  perror("execve");
  return 127;
}
