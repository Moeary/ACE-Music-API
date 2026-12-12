# 测量与复现

[ACE Music](https://acemusic.ai) · [逐层分析](model_architecture_report_ace_dit.md) · [算子热点](anomaly_report_ace_dit.md) · [对照输入](prompts.json) · [NVIDIA 数据](6000d.json) · [Ascend 数据](910c.json)

## 同机对照

实测 Linux x86-64 RTX 6000D 和 Linux ARM64 Ascend 910C，各使用一张设备。软件版本由 [pixi.lock](../pixi.lock) 固定。RTX 使用 PyTorch 2.11.0+cu128，Ascend 使用 PyTorch 2.12.0+cpu、torch-npu 2.12.0.post3、CANN 9.2.1。两侧使用同一套 BF16 参数和原生服务，统一采用修正 KV 缓存传参后的 `standard` 作为对照。它与未经调整的上游程序有差异。

每种配置启动一次，等预热结束，按相同顺序发出三份请求。下表列出引擎结束事件相对起始时刻的秒数。8 秒爵士重复两次取中位数，12 秒电子乐只测一次。加速倍率均以同机标准路径为基准。硬件、采样和编译缓存差异可能影响耗时与内容。

| 设备 | 模式 | 爵士 首次 PCM | 爵士 完成 | 爵士 含下载 | 爵士 token/s | 电子乐 完成 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| RTX 6000D | standard | 16.22 | 16.36 | 18.41 | 24.9 | 22.25 |
| RTX 6000D | graph | 6.00 | 6.14 | 8.54 | 77.7 | 9.21 |
| Ascend 910C | standard | 26.26 | 26.60 | 28.28 | 18.8 | 38.03 |
| Ascend 910C | graph | 16.19 | 16.54 | 18.08 | 39.8 | 23.61 |
| Ascend 910C | fast | 10.72 | 11.06 | 12.65 | 39.7 | 15.22 |

上表取自适配后的原生服务，图回放和分块求解在模型工作进程内生效。含下载一列包括请求提交、轮询、FLAC 导出和本机读取。预热时长单独保存在每条记录的 `warmup_s`，不参与加速比。另用 FastAPI 和原生 WebUI 交叉提交验证。36 秒中文歌词加 ABC 的单次独立请求在 NVIDIA 图回放与 Ascend 快速档中分别用时 22.15 和 43.67 秒，均产生 1,728,000 个双声道采样帧。

## 精度与回退策略

- 固定 Transformers 5.20.2。原语言模型把 `cache` 当作关键字传给新接口，改为 `past_key_values` 并穿过循环边界。单样例检查中，逐步 logits 与全前缀参考的余弦从 0.901534 到 0.999927。所有模式都应用这一兼容修复。
- 默认 `graph` 仅捕捉单请求、单 token、已初始化缓存的线性注意力层。每次从当前歌曲的卷积状态和递归状态恢复，计算后写回。预填充、带掩码或不符合条件的形状仍调用原实现。相同输入的 40 步 NPU 解码实验中，逐步 logits 最大差为零。两侧实测图回放与各自标准声音文件的 SHA-256 一致，包括改变长度、种子后再次生成原请求。
- Ascend `fast` 将 DiT 的两次单位三角求解替换为共享 FP32 分块逆和合并的右端项。8 秒爵士 PCM 相对标准路径的余弦为 0.99942，信噪比 29.35 dB。12 秒电子乐为 0.99755、约 23.1 dB。不同计算次序会改变最终波形。它不需要自定义二进制扩展、量化或 CPU 数学回退。算子计数、差异和未优化的 AI CPU 部分见[单步报告](anomaly_report_ace_dit.md)。

## 自行核验

另见[公开镜像的九次生成与两台服务的回归记录](../docs/validation.md)。下列脚本只读本地数据。

```bash
python benchmarks/summary.py --check
python benchmarks/verify_release.py
pixi run --locked test
```

正式复测时，在同一台设备上分别以 `ACE_ACCELERATION=standard`、`graph` 和可选 `fast` 启动。每次等到就绪且队列空闲，在另一个终端执行对应一行。脚本使用本地 API。自定义目录用 `--token-file`，远程部署请先转发端口。

```bash
pixi run --locked python benchmarks/run.py --out .qa/standard
pixi run --locked python benchmarks/run.py --out .qa/graph --compare .qa/standard
pixi run --locked python benchmarks/run.py --out .qa/fast --compare .qa/standard
```

在可访问 CANN、模型和一张空闲 NPU 的 ARM64 环境中，安装好项目后采集纯 DiT 性能。此操作另起模型，请勿与现有推理抢占同一张设备。

```bash
export ACE_WEIGHTS=/weights
python benchmarks/profile_dit.py standard --out .qa/profile-standard
python benchmarks/profile_dit.py fast --out .qa/profile-fast
python benchmarks/kernel_report.py "$(find .qa/profile-standard -name kernel_details.csv -print -quit)" \
  "$(find .qa/profile-fast -name kernel_details.csv -print -quit)"
```

项目单元测试包含接口、权限、校验和分块数值回归。缺少 PyTorch 时明确跳过两项数值测试。两种架构另对原生服务运行 Cargo 测试和 Clippy。上游 Python 全集存在旧版文档、平台安装脚本和函数签名不匹配，不能声称全绿。适配相关的 88 个用例和两个独立补传 `sdpa` 参数的 refiner 检查均通过。
