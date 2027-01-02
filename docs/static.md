# Linux x86-64 和 AArch64 静态替换冒烟

本任务按 v0.7 §3.4 和 §8 验证一个标准 WebP 应用的 S1 路径。A 来自 libwebp 1.6.0，B 来自同一轮 [D1](d1.md) 封存的 Rust SDK。只在应用的私有链接目录切换 `libsharpyuv.a`。已链接的应用要切换实现，必须重新链接最终程序。回滚直接运行保留的 A 程序。

## 采集

需要已有的 D1 证据目录，包含首份报告和重放报告。也可以将 D1 证据包保留软链接解到该目录。使用与 D1 对应的 Linux glibc x86-64 或 [AArch64](architecture.md)、Python 3.12 及以上版本、GCC、GNU ld、GNU binutils、启用 Python 的 GDB，允许调试子进程和读取其 `/proc`。输出目录须尚不存在。下列命令从仓库根目录执行。

```sh
python3 -IB tools/static/static_smoke.py target/d1 target/m1-static
python3 -IB tools/check_static_replay.py target/m1-static
tar -C target/m1-static -czf target/m1-static.tar.gz .
sha256sum target/m1-static.tar.gz
```

采集器先在副本上复核 D1、包外构建记录、SDK 解包实体和原装静态安装。复用 `libwebp.a` 及直接 C 的 `client.o`，用原装头文件将 [WebP 客户端](../tools/static/webp.c) 编译一次。该客户端只调用公开 WebP API。在 A 之前冻结以下命令，映射和归档跟踪均由当次正式链接生成。

```sh
/usr/bin/cc webp.o libwebp.a libsharpyuv.a -lm -Wl,-Map=webp.map,--cref,-t,-t -o webp
/usr/bin/cc client.o libsharpyuv.a -lm -pthread -Wl,-Map=client.map,--cref,-t,-t -o client
```

上游静态包的私有依赖包含 `-lm`。直接 C 客户端还使用 pthread 校准并发。每次链接前须确认旧产物和映射已移出链接目录。两份程序分别核查命令、环境、系统输入、对象、归档、实际选中成员及最终符号。S1 只按第一条命令判定。第二条命令单独留证。系统库允许动态链接，需核查 `DT_NEEDED` 及进程实际映射。

S1 链接失败会停在相应目录的 `link.stderr`，不会自动补库。只有已证明缺少系统依赖时才应另立 S2 任务，保留失败日志并逐项记录必要参数。任何 SharpYUV 缺符号、重复定义或缺少来源证据都不能由 S2 修复。

## 从输出追溯提供方

1. 从 `report.json` 的 `primary` 或 `requests` 取运行编号，查阅 `runs/<id>/` 下的请求、输出关联记录、调用方日志、原始进程映射、事件和输出。相同摘要的重复请求也有独立编号。A、B、rollback 各有单独的 F0 绑定、F1 和 F2 记录。
2. 按 `link` 查 `links/<提供方>/<消费者>/`。将当次程序摘要与 `proof.json` 和 `binding.json` 核对。GNU ld 的交叉引用表、成员跟踪和输入代码段，结合 ELF 可执行段偏移及本进程的加载基址，给出函数和调用点所属归档成员。直接 C 不需链接 WebP。
3. 在 `inputs/` 查三个归档的全部成员、符号表、强弱符号差异和实际应用对象引用。查 `spec.json` 获取工具、CPU、链接输入及用例。可在 `d1/` 回查原装安装和 SDK 的构建记录。目录 `link/` 最后恢复上游归档。
4. 在 `links/{missing,omitted,wrong}/` 查缺文件、省略归档和误用上游的三个链接任务。在 `controls/` 和 `runs/mismatch/` 查同路径错程序、差一字节的文件及错误归档的输出。重放还会交换映射和相同位流的输出记录、删去 WebP 成员来源和探针解除记录，要求各自的检查点拒绝。

F0 核对独立 C 记录、返回配对、初始化策略与探针残留。F1 在正式进程核对转换、CPU 分派和调用者，排除库内委托。WebP 用例覆盖 5×5 锐化、预转换 YUV、4×2 旁路、关闭锐化、预处理掩码、无损、渐变透明度及显式 YUVA 转换。F2 只在进程启动和退出时核实状态与身份，不设函数断点，也不据此推断命中次数。位流、固定解码器输出、直接 C 和显式转换平面分别逐字节比较。

## 搬迁后离线重放

先用单独保管的摘要核对证据包。只需 Python 标准库。原始证据与清单在首份报告生成前封存。重放从包内冻结的脚本和原件计算结果，再读取首份报告。重放不会重新构建、链接、运行受测程序、编码或补录缺失数据。

```sh
bundle=$PWD/target/m1-static.tar.gz
check=$(mktemp -d)
mkdir "$check/raw" "$check/empty"
tar -C "$check/raw" -xzf "$bundle"
cd "$check/empty"
python3 -IB "$check/raw/tools/static/static_replay.py" "$check/raw" \
  --output "$check/recomputed.json" --receipt "$check/comparison.json"
cmp "$check/raw/report.json" "$check/recomputed.json"
```

`manifest.json` 列出原件长度和 SHA-256，`seal.json` 保存清单摘要。每份重放回执另存复核编号、解释器、脚本与两份报告摘要。只读文件和本地摘要不提供第三方签名保证。

独立脚本 `tools/check_static_replay.py` 以可信证据的副本验证五项反例。它分别替换比较器、删除返回事件、更改 U 平面的首字节、重复请求和改写首份报告判级。每项直接进入对应检查，保留正式证据和清单原样。

本测试只支持所列标准客户端与实测环境的 M1 最小路径。业务链接命令、多个 Rust 静态库共链、其他架构、最低运行环境、完整 P0 覆盖与发布资格仍需独立验证。
