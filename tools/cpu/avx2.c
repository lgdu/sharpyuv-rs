// SPDX-License-Identifier: BSD-3-Clause
// Independent ISA control. Both CPU models must execute AVX, only one AVX2.
#define _GNU_SOURCE
#include <cpuid.h>
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <ucontext.h>
#include <unistd.h>

static sigjmp_buf retry;
extern const unsigned char avx2_site[];
static void illegal(int sig, siginfo_t* info, void* frame) {
  const ucontext_t* cpu = frame;
  if (sig != SIGILL || info->si_addr != avx2_site ||
      (void*)cpu->uc_mcontext.gregs[REG_RIP] != avx2_site) _exit(2);
  siglongjmp(retry, 1);
}

int main(void) {
  unsigned a, b, c, d, lo, hi;
  if (!__get_cpuid(1, &a, &b, &c, &d) || !(c & bit_OSXSAVE) || !(c & bit_AVX)) return 3;
  __asm__ volatile("xgetbv" : "=a"(lo), "=d"(hi) : "c"(0));
  if ((lo & 6) != 6 || !__get_cpuid_count(7, 0, &a, &b, &c, &d)) return 4;
  const int supported = !!(b & bit_AVX2);
  struct sigaction act = {.sa_flags = SA_SIGINFO, .sa_sigaction = illegal};
  if (sigaction(SIGILL, &act, NULL)) return 5;
  int trapped = sigsetjmp(retry, 1);
  if (!trapped) {
    __asm__ volatile("vxorps %%ymm0, %%ymm0, %%ymm0\n"
                     ".global avx2_site\navx2_site: vpaddd %%ymm0, %%ymm0, %%ymm0\n"
                     "vzeroupper" ::: "xmm0");
  }
  printf("{\"cpuid_avx2\":%d,\"xcr0_low\":%u,\"vpaddd_sigill\":%d}\n", supported, lo, trapped);
  return supported == trapped;
}
