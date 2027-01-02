# M4 · Linux P1 交付记录

**可以按下表显式选用。保留上游默认实现。** 适用范围为 libwebp 1.6.0 原装消费者和本次验证的 Linux GNU 布局。以下目录为完整验证交付包的布局。公开 SDK 见[下载和校验](linux-sdk.md)。x86-64 的 D2 小图端到端退化已由 [24 号机](m3-scan3-x64.md)确认。AArch64 [2 号机](m3-scan3-arm.md)的同一指标未能确认稳定收益。性能单列，不能用照片均值覆盖小图结论。

| 组合 | 上游不变 | ABI 部署 | 来源 | 实际执行 | 消费者 | 结果与错误 | 证据可信 | 新增 F1 / F2 | 默认 |
|---|---|---|---|---|---|---|---|---:|---|
| x86-64 D1 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 60 / 60 | A |
| x86-64 D2 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 60 / 60 | A |
| x86-64 S1 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 45 / 45 | A |
| AArch64 D1 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 60 / 60 | A |
| AArch64 D2 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 60 / 60 | A |
| AArch64 S1 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 通过 | 45 / 45 | A |

## 交付和安装

SDK 来自提交 `b82f5d9eea7ad890ccd35ffb2dbdff5929f3eb34`。选取 `packages/<arch>/sdk.tar.gz`。同目录提供包外构建记录、原始产物、编译日志、交付清单、原 CPU 参数和 SHA256SUMS。报告独立存放。两份 SDK 的原始归档均逐字节沿用 P1。

| 架构 | 构建编号 | SDK SHA-256 |
|---|---|---|
| x86_64 | `dad4a59ff9e14971a3ceaa267551c4db` | `bbee5d89b23d0abc73652d164b9091b6a94a44d98cd5dfb49d7d2160fb1bd8d2` |
| aarch64 | `711cd2e0d4504e1f99789191e0dcec46` | `6a0f644d195e4f77a778faa86397b4e1b5f0e62525ea9811562037c369d590e6` |

在交付包根目录运行以下命令。第二条命令要求目标路径尚不存在。开发用头文件和 pkg-config 描述位于解出的 sdk 内。

```bash
a=$(uname -m)
(cd "packages/$a" && sha256sum -c SHA256SUMS)
/usr/bin/python3 -IBS tools/release/sdk_gate.py receive "packages/$a" "$a" "$PWD/received"
```

1. D1 在原私有安装前缀操作。D2 先在隔离根中复原相同绝对路径、启动方式和冻结的运行依赖。先运行原装 A，再停掉相关进程并保留原文件、权限和两条链接。只在原位置切换 libsharpyuv.so.0.1.2 和两条相对链接。运行名 libsharpyuv.so.0 指向实体，开发名 libsharpyuv.so 指向运行名。不要覆盖上游开发文件。重启并校验消费者、映射、输出及调用归属。
2. 动态回滚时停止使用 B 的进程，恢复保留的 A 实体及原链接，重新启动。S1 保留 libwebp.a 和原客户端对象，按原顺序选用 SDK 的 libsharpyuv.a，只重链直接 C 和 WebP 最终程序。回滚切回已保留的 A 程序。若摘要、映射、事件、位流或解码结果不符，停止该组合部署。
3. 验收实例使用 4×2、5×5 样本。每个动态组 20 项、静态组 15 项，依次覆盖 A、B、恢复 A 的 F1 和 F2。校准 82 次，正式 660 次，包含 372 个 WebP 输出。逐请求核对身份、事件、参数、输出、平面、填充及解码 RGBA。S1 另核对正式映射、选中成员和重链程序字节。每组使用新的 F0 和独立进程，回滚后地址重新归属 A。
4. 新增安装演练采用 Linux 6.12.117、glibc 2.41、Haswell-noTSX 和 Cortex-A72 的系统级 TCG 功能环境。无 AVX2 覆盖还使用独立的 Ivy Bridge 验证记录。兼容下限仅按实际验证的环境声明。S2、macOS、其他 libc、系统全局替换及尚未测试的组合不列入本版。

## CI 与下游

- 保留 Rust 1.85、fmt、Clippy、双平台 native/scalar、sRGB 边界、D1、静态及原有反例检查。开发 CI 额外用刚通过冒烟验证的 SDK 运行两种断言配置和零调用等反例。开发构建不进入发布包。
- `channels/linux-<arch>.tar.gz` 是 CI 传输包，内含原 SDK 及独立的 A 对照。安装只取 candidate 中的发布件。工具 `distribute.sh` 接受 packages、已核验的 P0 evidence 和全新输出目录，校验生成的传输包摘要。原生接收器 `ci.py` 检查包外记录及两库实体，仅编译和链接 C 客户端。私有 CI 运行 53307634775 的 24 号和 2 号任务分别为 165087380474、165087380246。每机 1,152 × 2 断言 × 2 链接 × 3 阶段，共 13,824 请求。原始回执在 ci 目录，复算结果见 second/native.json。ARM 任务临时解包已核验的 pkgconf，未修改宿主安装。测试分支恢复到原始文件树。
- 仓库的 linux-rc.yml 提供手动接收入口。公开接收器固定到 v0.1.0 的核准传输包，缺失或摘要不符即失败。实际执行的私有工作流保存在 ci/m4-private.yml。
- libheif-rs 固定 `b047520111be6bf75c592daf54498e88054d2f83`，只重建下游。按绑定日志核对实际提供方。x86-64 原生及 AArch64 用户态模拟分别比较 constant、gradient、line 三组各 38,332 条，以及后两组各 210 条 opaque 记录。每次 6 项测试全部通过，无忽略。结果见 second/clients.json。此处仅判断功能。
- F3 使用原生实测。旧版 26 图完整编码、扫描及并发结果保留各自范围。24 号复测使用 bubblewrap，无 Docker，未用模拟器计时。D2 小图计时两轮分别慢 5.27% 和 5.70%，超过重新测得的 2.1232% 噪声上界。默认切换仍被阻止。

## 独立复核

外部完整性依据为 m4-linux.tar 的单独 SHA-256，先核对归档再运行其中的脚本。重放使用本次 Linux x86-64 版本的 /usr/bin/python3 3.13.5、libseccomp、Bash、GNU tar、zstd 及父包固定的解码依赖。建议在解包后另外留出 6 GiB。末级重放目录不能预先存在。

```bash
sha256sum -c m4-linux.tar.sha256
tar -xf m4-linux.tar
cd delivery
sha256sum -c --quiet SHA256SUMS
bash tools/release/verify.sh "$PWD/../m4-check"
```

重放拒绝新建网络套接字，使用空环境和新的目录，不重编、重链、重新编码或计时。父包逐份核验。P0 全量复核了 6,720 条矩阵、87,552 条网格和 864 条故障记录。新演练补充安装、来源、校准、回滚和消费者证据。正式扫描独立复算。AArch64 原生 F3 的完整重放在原机执行，x86-64 复核端用独立数据读取器重算统计并核对原机回执。24 号专项还在本机完整复算全部计时和诊断。各任务的 SDK 摘要必须相同。

从 signed/gates.csv 和 signed/report.json 进入每组，按 second/requests.csv 的 group 与 id 回查 evidence.tar.zst 中的 e/runs/组合/results/请求号。trace.json、output、阶段快照和 switch 分别提供调用记录、原输出、映射及回滚依据。P0 的完整名册、来源和计时原件在 parents 中。e/launch.json 是新增 VM 启动前清单。沿用父包校准规则，新增汇总读取器在采集后、正式报告前固定。读取器明细见 toolchain.sha256。CI 的原始回执由独立任务和归档摘要绑定。首份和重放报告在信任项中保留 pending，比较通过后才生成 signed 结果。对照反例见 second/controls.json 和各父包。不要把同一位流摘要当成唯一请求键。

| 项目 | 标识 |
|---|---|
| P0 重放 | `M3-P1-9bfbc4697200-343f8ca253d0` |
| M4 原始记录 | 3,593 项，清单 SHA-256 为 `0b8c4dfba3484916c475bec1f33d85686a017cd27918970c3dcef1fb5c2507fa` |
| M4 封存摘要 | `113135b13a07efbe26632df7cc43157b7ab5ead4bc5e5d3e1eaed1f2e297e505` |
| M4 复核编号 | `M4-113135b13a07-731581375ae7` |
| signed/receipt.json SHA-256 | `0f312894ed2a78ec805914fcc46deecaeab169035cfea84415c3c7c9203178ec` |
