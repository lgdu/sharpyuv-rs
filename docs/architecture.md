# Linux 跨架构验证

## 支持范围

M1 分别验证原装 cwebp 的 [D1 原位换库](d1.md) 和标准 WebP 应用的 [S1 静态重链](static.md)。CI 在 x86-64 与 AArch64 原生运行器使用同一套步骤。跨机构建、虚拟机和物理机各自记录环境，报告只覆盖实际完成的组合。冒烟结论不覆盖最低 glibc、完整 P0、业务链接命令或性能。

| 项目 | x86-64 | AArch64 |
|---|---|---|
| 调用约定 | SysV，前六项由 RDI、RSI、RDX、RCX、R8、R9 传递，余下十项从 RSP+8 读取 | AAPCS64，前八项由 X0 至 X7 传递，余下八项从 SP 读取 |
| 返回配对 | 取栈顶返回地址，返回时栈指针增加 8，读取 RAX | 取 X30 返回地址，返回时 SP 恢复原值，读取 X0 |
| 实际内核 | 上游 SSE2 或 C，Rust AVX2 或 Scalar | 默认上游仅 NEON，Rust 对应 NEON |
| 129×81 Log100 样本 | (91,78) 的 Y 在 SSE2 算术下为 3367，宽算术为 3341 | 默认 NEON 使用宽算术，七步均为 3341 |

F0 独立 C 调用记录核对两个转换入口的全部 16 项实参、选项、矩阵、返回值和输出。每个线程分别维护调用栈。负行距在解析时按有符号 32 位整数还原，指针保留 64 位。重放按 ELF 的机器类型和采集时的 ABI 判定，允许在另一种架构重放。

## AArch64

本轮使用启用 SIMD 的上游默认构建。校验要求来宾报告 ASIMD，且上游符号表中有 `SharpYuvUpdateY_NEON`、没有 `SharpYuvUpdateY_C`。此配置下传入 NULL 或拒绝所有特性的回调仍然执行 NEON，`-noasm` 也遵循该行为。回调指针、初始化来源和运行内核分开核对。另行启用 C 回退的上游配置和 Rust 的 `neon-scalar-fallback` 尚未纳入这套规则。

原生机器直接运行 D1、S1 两个脚本即可。跨机构建需要干净的 Git 检出、Rust 1.85 的 `aarch64-unknown-linux-gnu` 标准库、匹配的 GCC、GNU binutils、带有 libpng 和 zlib 的目标 sysroot。通过外部 CMake 工具链文件设置系统、处理器、交叉编译器和 sysroot。参数 `--cc` 指向能独立找到自己 sysroot 的交叉编译器或驱动脚本。构建环境会清除继承的 Rust 编译参数。示例在宿主执行。

```sh
python3 -B tools/d1/prepare_arm64.py /work/arm \
  --archive /work/libwebp-1.6.0.tar.gz --cc /work/cross-cc \
  --toolchain /work/toolchain.cmake --environment /work/machine.json
```

将输出目录中的 `upstream`、`dynamic`、`static`、`libwebp-1.6.0`、`baseline`、`candidate` 按原绝对路径传入 AArch64 Linux 来宾，保留软链接。同步相同提交的验证工具。来宾需要 Python、GDB 的 Python 支持、GNU binutils、C 工具链和运行依赖。下面两步在来宾内执行。

```sh
python3 -B tools/d1/smoke.py --prepared /work/arm
python3 -IB tools/static/static_smoke.py /work/arm /work/arm-static
```

来宾复核跨机构建清单、归档、安装、工具和源文件摘要。静态客户端对象和最终链接均由目标架构工具链产生。所有正式函数观测、进程映射、解码和反例在 Linux 目标环境内执行。S1 证据包内嵌 D1 原件，可在空目录按[离线复核步骤](static.md)重新计算。

## 同一 x86-64 产物的 CPU 验证

`tools/cpu` 用于补测已封存的 M1 证据。针对初次 x86-64 任务的绝对路径，D 在 `/workspace/d1-smoke`，S 在 `/workspace/m1-static`。验证前需先核对可信的 M1 包摘要。程序使用该包内的冻结脚本，不会重新生成上轮 SDK、应用、归档或链接映射。

1. 在一个专用的 Linux 根文件系统中准备 Python、GDB、shell 和运行依赖。运行 `python3 -IB tools/cpu/prepare.py PARENT ROOT`。唯一新编译的程序是独立的指令对照。保留来宾输入和启动记录。
2. 使用同一镜像分别启动 QEMU TCG 的 IvyBridge 和 Haswell-noTSX 模型，来宾执行 `python3 -IBu /workspace/guest.py`。两者须能执行 AVX，且 XCR0 已启用 XMM 和 YMM。独立程序在同一指令位置执行 256 位 VPADDD，只接受 IvyBridge 在该位置发生 SIGILL、Haswell 正常执行。仅修改特性位或禁用回调无法通过此项。
3. 两台来宾均按 A、B、回滚重新绑定程序和库。动态和静态分别采集直接 C 的冷启动、并发和禁用恢复校准，以及 WebP 主配置和小图旁路。每次正式 F2 重新检查函数探针退出。另用原装 cwebp 对八种尺寸做无函数计数的补充编码，其中包括 1024×768 和 sRGB 面积边界。
4. 从每台来宾的 `/workspace` 导出包含 `plan.json guest.py observations d1-smoke/runs m1-static/runs` 的 tar。用下列命令封存并复核。MACHINE 目录应包含两台虚拟机的实际启动命令、CPU 参数、镜像和工具摘要以及控制台日志。

```sh
python3 -IB tools/cpu/seal.py PARENT ROOT CPU \
  --ivy ivy.tar --haswell haswell.tar --machine MACHINE
python3 -IB CPU/raw/replay_cpu.py PARENT CPU --output /tmp/cpu-check.json
cmp CPU/report.json /tmp/cpu-check.json
```

PARENT 指已经解出的原 x86-64 静态证据包。重放逐项关联原程序、映射、提供方、请求、CPU 指令验证和实际执行内核，并比较两台来宾的原始字节与上轮对应记录。补充尺寸按相同输入在 A、B、回滚和两台来宾之间比较。这里不对额外尺寸声明逐函数命中次数，也不据此判定完整 D2。
