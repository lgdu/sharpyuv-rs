// SPDX-License-Identifier: BSD-3-Clause
// Child-scoped Linux MMAP2 records only. No samples, function probes or ptrace.
#define _GNU_SOURCE
#include <fcntl.h>
#include <inttypes.h>
#include <linux/perf_event.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x) do { if (!(x)) { perror(#x); exit(2); } } while (0)

static uint64_t stamp(void) {
  struct timespec t;
  CHECK(!clock_gettime(CLOCK_MONOTONIC,&t));
  return t.tv_sec*UINT64_C(1000000000)+t.tv_nsec;
}
int main(int argc,char **argv) {
  CHECK(argc>=7);
  cpu_set_t cpus;
  CPU_ZERO(&cpus);
  CPU_SET(0,&cpus);
  CHECK(!sched_setaffinity(0,sizeof(cpus),&cpus));
  int start[2],ready[2];
  CHECK(!pipe2(start,O_CLOEXEC) && !pipe2(ready,O_CLOEXEC));
  char pwd[256],path[256],buf[4096],byte;
  CHECK(snprintf(pwd,sizeof(pwd),"PWD=%s",argv[2])<(int)sizeof(pwd));
  char *env[]={"COLUMNS=80","LC_ALL=C","LINES=24","PATH=/usr/bin:/bin",pwd,"SHELL=/bin/sh",
#ifdef __aarch64__
    "SHLVL=1",
#endif
    NULL};
  pid_t child=fork();
  CHECK(child>=0);
  if(!child) {
    close(start[1]); close(ready[0]);
    int out=open(argv[3],O_WRONLY|O_CREAT|O_EXCL,0600);
    CHECK(out>=0 && dup2(out,1)==1);
    close(out);
    CHECK(!chroot(argv[1]) && !chdir(argv[2]));
    CHECK(write(ready[1],"r",1)==1 && read(start[0],&byte,1)==1);
    execve(argv[5],argv+5,env);
    _exit(127);
  }
  close(start[0]); close(ready[1]);
  CHECK(read(ready[0],&byte,1)==1);
  snprintf(path,sizeof(path),"/proc/%d/stat",child);
  FILE *stat=fopen(path,"r");
  CHECK(stat && fgets(buf,sizeof(buf),stat) && !fclose(stat));
  printf("%s",buf);
  snprintf(path,sizeof(path),"/proc/%d/status",child);
  stat=fopen(path,"r");
  CHECK(stat);
  while(fgets(buf,sizeof(buf),stat)) {
    if(!strncmp(buf,"TracerPid:",10) || !strncmp(buf,"Cpus_allowed_list:",18)) printf("%s",buf);
  }
  CHECK(!fclose(stat));
  struct perf_event_attr attr={.size=sizeof(attr),.type=PERF_TYPE_SOFTWARE,
    .config=PERF_COUNT_SW_DUMMY,.mmap=1,.mmap2=1,.task=1,.comm=1,.comm_exec=1,
    .sample_id_all=1,.sample_type=PERF_SAMPLE_TIME,.use_clockid=1,.clockid=CLOCK_MONOTONIC,
    .disabled=1,.enable_on_exec=1,.exclude_kernel=1};
  int fd=syscall(SYS_perf_event_open,&attr,child,-1,-1,PERF_FLAG_FD_CLOEXEC);
  CHECK(fd>=0);
  size_t page=sysconf(_SC_PAGESIZE), bytes=page*65;
  struct perf_event_mmap_page *meta=mmap(NULL,bytes,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
  CHECK(meta!=MAP_FAILED);
  int status;
  struct rusage ru;
  const uint64_t t0=stamp();
  CHECK(write(start[1],"s",1)==1 && wait4(child,&status,0,&ru)==child);
  const uint64_t t1=stamp();
  size_t n=__atomic_load_n(&meta->data_head,__ATOMIC_ACQUIRE);
  CHECK(n>0 && !meta->data_tail && n<=meta->data_size);
  int log=open(argv[4],O_WRONLY|O_CREAT|O_EXCL,0600);
  CHECK(log>=0 && write(log,(char*)meta+meta->data_offset,n)==(ssize_t)n && !close(log));
  printf("{\"start\":%"PRIu64",\"end\":%"PRIu64",\"pid\":%d,\"status\":%d,\"rss_kib\":%ld,"
         "\"nvcsw\":%ld,\"nivcsw\":%ld,\"head\":%zu,\"tail\":%llu,\"cpu\":%d}\n",
         t0,t1,child,status,ru.ru_maxrss,ru.ru_nvcsw,ru.ru_nivcsw,n,meta->data_tail,sched_getcpu());
  return status!=0;
}
