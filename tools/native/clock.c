// SPDX-License-Identifier: BSD-3-Clause
// Parent observes only the child it launches. No ptrace, injected code or profiling.
#define _GNU_SOURCE
#include <fcntl.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define REQUIRE(x) do { if (!(x)) { perror(#x); exit(2); } } while (0)
static unsigned long long now(void) {
  struct timespec ts;
  REQUIRE(!clock_gettime(CLOCK_MONOTONIC, &ts));
  return 1000000000ULL * ts.tv_sec + ts.tv_nsec;
}
static void pin(int cpu) {
  cpu_set_t mask;
  CPU_ZERO(&mask);
  CPU_SET(cpu, &mask);
  REQUIRE(!sched_setaffinity(0, sizeof(mask), &mask));
}
static int readproc(pid_t pid, const char *name, char *buf, int cap) {
  char path[80];
  snprintf(path,sizeof(path),"/proc/%d/%s",pid,name);
  int fd = open(path,O_RDONLY|O_CLOEXEC);
  int n=0;
  if (fd>=0) {
    ssize_t part;
    while ((part=read(fd,buf+n,cap-1-n))>0) n+=part;
    close(fd);
  }
  buf[n]=0;
  return n;
}
int main(int argc, char** argv) {
  REQUIRE(argc>=10);
  int cpu=atoi(argv[5]), observer=atoi(argv[6]);
  int go[2], ready[2];
  REQUIRE(!pipe2(go,O_CLOEXEC) && !pipe2(ready,O_CLOEXEC));
  char pwd[256],byte;
  REQUIRE(snprintf(pwd,sizeof(pwd),"PWD=%s",argv[2])<(int)sizeof(pwd));
  char* env[]={"COLUMNS=80","LC_ALL=C","LINES=24","PATH=/usr/bin:/bin",pwd,"SHELL=/bin/sh",
#ifdef __aarch64__
                "SHLVL=1",
#endif
                NULL};
  pid_t pid=fork();
  REQUIRE(pid>=0);
  if (!pid) {
    close(go[1]); close(ready[0]);
    pin(cpu);
    int fd=open(argv[3],O_WRONLY|O_CREAT|O_EXCL,0600);
    REQUIRE(fd>=0 && dup2(fd,1)==1);
    close(fd);
    REQUIRE(!chroot(argv[1]) && !chdir(argv[2]));
    REQUIRE(write(ready[1],"r",1)==1 && read(go[0],&byte,1)==1);
    execve(argv[8],argv+8,env);
    _exit(127);
  }
  pin(observer);
  close(go[0]); close(ready[1]);
  REQUIRE(read(ready[0],&byte,1)==1);
  char stat[4096], status[8192], maps[65536], target[512];
  REQUIRE(readproc(pid,"stat",stat,sizeof(stat))>0);
  REQUIRE(snprintf(target,sizeof(target),"%s%s\n",argv[1],argv[8])<(int)sizeof(target));
  char* required[32];
  int count=0;
  char *save=NULL;
  for (char* x=strtok_r(argv[7],",",&save);x;x=strtok_r(NULL,",",&save)) {
    REQUIRE(count<32);
    required[count++]=x;
  }
  int statuscode=0, done=0, ok=0, n=0, tries=0;
  struct rusage usage;
  unsigned long long t0=now(), tmap=0;
  REQUIRE(write(go[1],"x",1)==1);
  do {
    ++tries;
    n=readproc(pid,"maps",maps,sizeof(maps));
    if(n>0 && strstr(maps,target)) {
      int i=0;
      while (i<count && strstr(maps,required[i])) ++i;
      if(i==count && readproc(pid,"status",status,sizeof(status))>0) {
        tmap=now();
        ok=1;
        break;
      }
    }
    done=wait4(pid,&statuscode,WNOHANG,&usage);
    REQUIRE(done>=0);
  } while (!done);
  if(!done) REQUIRE(wait4(pid,&statuscode,0,&usage)==pid);
  unsigned long long end=now();
  printf("%s",stat);
  printf("{\"pid\":%d,\"start\":%llu,\"end\":%llu,\"sample\":%llu,"
         "\"cpu\":%d,\"status\":%d,\"rss_kib\":%ld,\"reads\":%d,\"ok\":%d}\n",
         pid,t0,end,tmap,cpu,statuscode,usage.ru_maxrss,tries,ok);
  if(ok) {
    FILE *out=fopen(argv[4],"wx");
    REQUIRE(out && fwrite(maps,1,n,out)==(size_t)n && !fclose(out));
    printf("%s",status);
  }
  return statuscode ? 2 : (ok ? 0 : 3);
}
