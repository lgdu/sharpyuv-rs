# M2 · v0.7 §4.4 转换失败与恢复

在 Linux glibc 的 x86-64 和 AArch64 上独立验证 D1、D2、S1。每个进程按顺序处理三张不同的 5×5 图片。第一张确认健康，中间一张测试单一条件，第三张检验解除故障后能否立即恢复。健康对照三张都成功。用同组合上游 A 健康进程的**同一张图**逐字节比对每个成功结果。所有原始像素、输出、进程记录和判定工具都在证据中。

## 复核已有交付

从已校验的交付目录运行 `bash verify.sh /tmp/sharpyuv-fault-review`，参数应为尚不存在的绝对路径。复核机为 Linux x86-64，使用与冻结清单一致的 Debian Python 3.13.5、glibc 和加载器，另需 Bash、GNU tar、zstd、sha256sum、cmp。只需该交付包，无需 SDK、编译器、QEMU、联网或原采集目录。

1. 解出只读证据，检查工具、原件、文件集合、长度和摘要。空目录中的 `offline.py` 以 `-IBS` 运行。审计钩子限制读写，禁用套接字与子进程，允许用封存的 M1 x86-64 解码器复验两架构的 WebP。
2. `result.py` 和 `provenance.py` 从原件复核 M1 安装、头文件、SDK、链接命令、成员、进程映射和校准。依据 `controls.py` 的独立名册分别检查预期清单及原始运行。每个进程核对请求 1、2、3 的身份、顺序和输出集合。
3. `check.py` 按实际地址、线程、返回点、栈位置及时间区间复算故障。成功时核对有效 Y/U/V、适用的 Alpha、完整位流和解码 RGBA。WebP 失败时要求编码器没有写出，文件不存在。任何不匹配都会使复核中止。
4. 重算完毕才读取随包的首报、重放报告和回执。逐字节比对两份规范报告，复验工具和报告变更反例，单独签出回执并比较四份 CSV。报告内第七项保持待比对，最终状态见 `receipt.json`。七项仅描述故障测试适用部分，不代表完整 M2 或 P0 结论。

## 验证路径

| 运行 | 中间请求 | 判定依据 |
|---|---|---|
| F0 | M1 独立校准进程 | A、B 先各做 8 组，自检包含 0、1、100 次、错误、冷启动、策略和并发。动态回滚重新绑定并校准 1 次 |
| F1 normal | 正常执行四个入口 | 真实调用、返回、分配点、内核、输出与健康基线 |
| F1 invalid | 直接调用两个入口，YUV 输出位深 9 | 返回 0，43 字节哨兵保持不变，无成功文件 |
| FI allocation | 四个入口均在转换内部拒绝一次必要分配 | 分配器真实返回 NULL，转换本身返回 0。WebP 两个入口还须映射为错误 1 |
| FI external | 显式转换与 WebPEncode 分别验证 | SharpYuvConvert 实际返回 1，向 libwebp 交付 0。仅计传播对照 |
| F2 | 在新进程重复 normal、invalid | 没有函数探针、注入或区间内绑定变更。保留退出系统调用观察点以读取映射。F2 不填库内实测值 |

`direct.c` 使用上游头文件，直接调用 SharpYuvConvert 和 SharpYuvConvertWithOptions。独立的 `webp.c` 仅使用公开 WebP API。每次重新初始化 WebPConfig、WebPPicture 和 WebPMemoryWriter，前一请求的对象保持存活。导入带部分透明度的 RGBA，得到步长为 5 的 ARGB，使用有损、质量 75、method 4、exact 和 sharp。显式 WebPPictureSharpARGBToYUVA 与 WebPEncode 分开执行。检查 WebPPictureAllocYUVA 先返回 1，平面地址随后传给转换函数。按同一 picture 检查转换失败至显式入口返回之间的 WebPEncodingSetError，排除初始化时的零错误。两层都必须返回 0，picture.error_code 必须为 VP8_ENC_ERROR_OUT_OF_MEMORY，不能调用普通 YUV 入口。成功位流要与所有写出块拼接结果一致，解码后再次核对 Alpha。

在隔离虚拟机里，`inject.py` 从 SharpYuvConvertWithOptions 进入后追踪本次第一处必要工作区分配。A 是上游 `sharpyuv.c` 的 72 字节 tmp_buffer。B 输入像素步长 4，必须在 `capi/src/lib.rs` 中通过 `buffer::<u8>` 的 `try_reserve_exact` 取得 75 字节 RGB 暂存区。B 跟踪 buffer、`__rust_alloc`、`__rdl_alloc`、malloc 及逐层返回。只在 FI allocation 第二张图将匹配的 malloc 长度实参改为 SIZE_MAX，观察 glibc 实际拒绝，保留分配器和 SharpYUV 原始返回。没有制造系统内存压力。外部传播对照仅在转换已成功返回后改变交付值。工具使用本批 M1 构建对应的符号、ELF64 调用约定和 Rust 返回布局，不能将内部偏移或表示当作通用 ABI。

## 证据索引

- `freeze.json`、`inputs.json`、`manifest.json`、`seal.json`、`index.json` 分别标明工具与输入身份、图片摘要、原件长度与摘要、封存摘要、运行与请求归属。每个架构下保留 C 目标文件和上游库和候选库、静态 map、编译链接记录、头文件摘要、安装前的 M1 证据链。
- `raw/<架构>-<等级>/results/<运行编号>/` 中的 stdout 每请求各有发起和结束一行。trace.json 保留原始入口、返回、分配事件、干预前后值与注册和解除记录。files 中按请求 ID 保存成功输出。decoded 保存首次解码的 100 字节 RGBA。没有输出的失败请求仍有发起、返回和错误记录。
- `requests.csv` 和 `failures.csv` 供逐例查询。后者将每次预期失败与下一请求的 PID、返回和 A 对照摘要并列。按 group、job、id 定位，PID 仅在该次虚拟机内有效。coverage.csv 按独立名册列进程数，controls.csv 列校准反例与深层变异检查。单个反例的输入和判定规则可由封存的正例及对应检查函数重放。
- `report.json` 与 `replay.json` 包含实际地址、原始记录引用、分组状态及统计。主组只计 A 和 B 的三请求进程，另列动态回滚。F0 校准单独统计。失败数表示按预期返回 0 的请求。

在规范重放和回执比对结束后，`test_evidence.py` 另外对每组 B 的实际 WebPEncode 分配失败记录做文件级反例。在独立副本里分别放入空文件和旧位流，清零 OOM 错误，改写 Rust 暂存返回。另在单独目录替换比较工具。预期与实测拒绝原因写入 `negative.json`，不参与首报或重放判定。

## 重新采集

在还原的双架构验收机上运行 `bash tools/fault/run.sh /workspace/new-fault-run`。路径须全新。该流程依赖 `/workspace/arch/use`、交叉编译器、M1/D2/矩阵原封存包与已展开的 `/workspace/matrix/e`、`/workspace/m2/verified/x86`、`/workspace/arch/verified/arm-static`、`/workspace/m2/{has3,arm3}`、上游 1.6.0 参考树和 Git 历史。快速自测可单独运行 `/usr/bin/python3 -IBS tools/fault/test_fault.py`。

只编译本轮测试程序。D1 按原布局使用完整动态安装，D2 使用原路径的最小运行树，A→B→A 仅替换 libsharpyuv.so.0.1.2。S1 只重链最终程序，WebP 程序保留原装 libwebp.a，直接 C 程序独立链接。每个架构和等级启动独立的全系统 QEMU TCG 虚拟机，两个 vCPU、1536 MiB 内存、无网卡。观测器留在应用根目录外。采集端的 init、guest.py、inject.py 仅供这些临时虚拟机运行。此项不验证无 AVX2 环境、硬件性能或扫描次数。
