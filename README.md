# ACE Music API

[ACE Music](https://acemusic.ai) · [English](README.en.md) · [实测权重](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend) · [部署](docs/deploy.md) · [API](docs/api.md) · [实测与复现](benchmarks/README.md) · [镜像与验证](docs/validation.md)

在本地生成 48 kHz 双声道音乐。浏览器使用 [ACE Music v1 Flash 官方工作台](https://github.com/ACE-Music/ACE-Music-V1-Flash)，FastAPI 提供同一个曲库和任务队列。支持中文歌词、纯音乐、ABC 乐谱、流式试听、暂停续写和 FLAC、WAV、MP3 导出。

Moeary 独立维护的社区适配。使用官方 BF16 权重，优化集中在推理运行时。没有改动模型参数。NVIDIA 用户优先选 Linux 原生 Pixi。Ascend 用户优先选 ARM64 镜像，使用宿主机驱动和本地受许可的 CANN。

> 使用权重前请阅读并接受[原模型协议和附件 A](LICENSE-MODEL)。不同意请勿使用。这里提供个人本地部署软件。向他人提供主要用于生成音乐的托管服务或 API，一般需要另行取得书面许可，详见第 4.3 节。

试听用同一份[中文歌词和请求参数](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/blob/main/examples/river36.json)生成的 36 秒《河堤》 · [RTX 6000D](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/resolve/main/examples/river-cuda.flac) · [Ascend 910C](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/resolve/main/examples/river-ascend.flac)

[离线试听包](https://github.com/Moeary/ACE-Music-API/releases/download/v0.1.0/ACE-Music-examples.zip)含六段 FLAC 和两个版本的 ABC 乐谱。解压后打开 `index.html`，按 A、B 可在同一时间位置切换 910C 的图回放与快速档。[曲目与打包方法](examples/README.md)

![官方创作工作台与本地曲库](docs/editor.png)

## NVIDIA 快速启动

已实测 Linux x86-64 RTX 6000D，锁定 Python 3.12、PyTorch 2.11.0 + CUDA 12.8。需要兼容的 NVIDIA 驱动、Git、C/C++ 工具链、系统链接器、curl 和基础构建工具。Ubuntu 可用 `sudo apt install build-essential ca-certificates curl git pkg-config`。首次需联网下载环境、固定版本源码和 10.55 GB 模型。

```bash
git clone https://github.com/Moeary/ACE-Music-API.git
cd ACE-Music-API
bash scripts/install-pixi.sh
export PATH="$PWD/.tools:$PATH"
pixi install --locked --all
pixi run --locked prepare
pixi run --locked weights --source mirror --accept-license
pixi run --locked serve --init-token
pixi run --locked serve --accept-license
```

在 [工作台](http://127.0.0.1:23765/) 输入本机 `data/api.token` 中的密钥。在 [本地 API 页](http://127.0.0.1:23765/docs) 查看设备状态、调参数、复制请求并试听。服务载入权重并预热后才会开始接收生成任务。第二个终端可在仓库根目录运行 `.tools/pixi run --locked smoke --abc --out demo.flac`。

![本地 API 调用和试听](docs/console.png)

## Ascend 910C 与 Docker

ARM64 镜像预装 Pixi 运行环境、PyTorch 2.12.0 和 torch-npu 2.12.0.post3，实测 CANN 9.2.1。CUDA 镜像使用本地卷安装锁定环境。两种镜像都编译好原生引擎，权重从外部目录只读挂载。按[部署文档](docs/deploy.md)准备模型、密钥和设备映射后，任选一个配置启动。

```bash
docker compose -f compose.yaml -f compose.verified.yaml --profile cuda up -d cuda
# 或在 ARM64 Ascend 主机上运行
docker compose -f compose.yaml -f compose.verified.yaml --profile ascend up -d ascend
```

以上命令固定到[公开镜像摘要](docs/images.json)。910C 容器完成 9 次生成验证。6000D 实卡使用原生 Pixi，CUDA 容器另做了无 GPU 环境下的安装和离线重启测试。[验证详情](docs/validation.md)

## 可以下载的模型

[Moear/ACE-Music-V1-Flash-Ascend](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/tree/main) 包括实测所用的 `lm/model.safetensors`、`lm/loop/weights.safetensors`、`dit/weights.safetensors`、`decoder/weights.safetensors` 以及配套文件。共 20 个文件，10,554,643,261 字节。所有文件与[原始版本](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/tree/5d871e92f030e22ff9f2f8b1c61c78ffc7de6549)按 SHA-256 一一核验。此组合不需要可选的草稿模型和其他量化变体。

`--source upstream` 和 `--source mirror` 对应两处固定提交。默认模型路径为 `~/models/ACE-Music-V1-Flash`，可用 `ACE_WEIGHTS` 改写。已有权重可直接运行 `pixi run --locked weights --verify` 离线校验。不同文件不会被自动覆盖。

## 性能

预热后，同设备按 8 秒爵士、12 秒电子乐、再一次 8 秒爵士的顺序生成。表中是两次爵士任务从开始到完成的事件耗时中位数，包含计划、音乐 token、扩散和解码，排除模型预热与下载。每档只有两次爵士测量。不同设备可能产生不同旋律。

| 设备 | 标准路径 | 默认图回放 | 可选快速档 | 同机对照 |
| --- | ---: | ---: | ---: | --- |
| NVIDIA RTX 6000D | 16.36 s | **6.14 s** | — | 图回放约 2.67× |
| Ascend 910C | 26.60 s | **16.54 s** | **11.06 s** | 图回放约 1.61×，快速档约 2.40× |

`graph` 在本次同机样本中与 `standard` 的 FLAC 逐字节相同。`fast` 仅适用于 Ascend，额外使用 FP32 分块三角求解，爵士和电子乐波形相对于标准路径的信噪比约 29.35 和 23.1 dB。快速档会改变波形，默认关闭。[逐次记录和测量口径](benchmarks/README.md) · [算子分析](benchmarks/anomaly_report_ace_dit.md)

## 范围与许可

- 仅支持单机单设备、本地回环与密钥访问。需要跨机器访问时请用 SSH 端口转发。避免将服务直接暴露到公网。
- 此版本固定 PyTorch + Transformers 后端。官方桌面设置、任意服务器目录修改、热切换精度、SheetSage2 音频转谱和内置整机跑分未开放。可直接生成 ABC 或随请求提交已有乐谱。
- [Apache-2.0](LICENSE) 适用于本仓库适配代码。权重与可接受使用政策见 [LICENSE-MODEL](LICENSE-MODEL)，署名与第三方条款见 [NOTICE](NOTICE) 和 [THIRD_PARTY.md](THIRD_PARTY.md)。请保留 [ACE Music](https://acemusic.ai) 的可见链接。
- 第 4 节对年收入、关联方和代部署另有规定。按协议定义的年收入首次超过 50 万美元时，须在 30 天内通知授权方，已有用途的过渡期为 90 天，此后需要另行书面许可。向其他人提供使用权前还须落实第 5 节和附件 A 的约束。请以原协议为准。
