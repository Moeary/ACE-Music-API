# 0.1.0 发布验证

[ACE Music](https://acemusic.ai) · [部署步骤](deploy.md) · [镜像清单](images.json) · [模型与示例](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend) · [测量方法](../benchmarks/README.md)

## 使用验证过的镜像

两个公开镜像由 [d722e48](https://github.com/Moeary/ACE-Music-API/tree/d722e48ad6d68c7f0df504571f16415f65ee20f1) 构建。[构建记录](https://github.com/Moeary/ACE-Music-API/actions/runs/48959439326)包含两种架构的原生构建和离线检查。镜像不含模型、CANN 或宿主驱动。CUDA 依赖在首次启动时安装到本机卷。[镜像清单](images.json)中的大小为压缩层之和，不包含卷与模型。

先完成[部署指南](deploy.md)中的协议确认、设备选择、权重和密钥准备。在同一终端中按设备选择下面一组命令。覆盖文件会把可变的镜像标签固定到验证过的摘要。

```bash
# Linux ARM64 · Ascend
docker compose -f compose.yaml -f compose.verified.yaml --profile ascend up -d ascend
# Linux x86-64 · NVIDIA
docker compose -f compose.yaml -f compose.verified.yaml --profile cuda up -d cuda
```

**Ascend** 在 910C 上使用公开 ARM64 镜像和本地 CANN 9.2.1 实际生成。**NVIDIA** 在 RTX 6000D 上使用原生 Pixi 实际生成。CUDA 镜像另在[无 GPU 的 CI](https://github.com/Moeary/ACE-Music-API/actions/runs/48959773093)中完成匿名拉取、空卷安装、断网重启与依赖导入。该项只验证安装，未测容器内的 GPU 推理。

## 910C 容器复测

每档预热后依次生成 8 秒爵士、12 秒电子乐和同一份爵士。完成时间来自引擎事件，不含预热、打包和下载。爵士取两次中位数，电子乐为单次。九个 FLAC 的 SHA-256 均与[开发环境同档位、同输入、同次序的记录](../benchmarks/910c.json)一致。

| 记录 | 爵士完成 | 电子乐完成 | 与同机标准输出的关系 |
| --- | ---: | ---: | --- |
| [standard](../benchmarks/containers/ascend-standard.json) | 26.87 s | 39.10 s | 同机参考 |
| [graph](../benchmarks/containers/ascend-graph.json) | 16.48 s | 23.55 s | 本组样本逐字节一致 |
| [fast](../benchmarks/containers/ascend-fast.json) | 11.17 s | 15.53 s | 波形变化，见[精度对照](../benchmarks/README.md) |

## 服务回归

最终运行的 [RTX 6000D 原生服务](../benchmarks/containers/service-6000d.json)和 [910C 容器](../benchmarks/containers/service-910c.json)都使用默认图回放。更换运行环境后，先读回历史 36 秒中文歌曲的 ABC 乐谱，再从 FastAPI 提交 8 秒爵士并下载 FLAC、WAV、MP3。FLAC 各含 384,000 个双声道采样帧，且与各自设备上的基准哈希一致。服务回归测试和性能测量分开记录。共享设备的单次耗时会有波动。

两端均在 Chromium 完成登录、官方工作台提交、API 控制台播放与退出。在 1440 和 390 像素视口中检查了页面宽度。服务使用回环地址和独立密钥。示例与网页测试均使用本地文件，未向外提供托管 API。

## 离线核对

在源码根目录运行。前两条命令只读已提交的记录，用 Python 3.11 或更新版本即可。第三条可额外检查包含 `examples/` 的[完整模型仓库快照](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/tree/f1ffbe723cc77ae1256ba3ed760bd1bdf938bb2e)。它验证 20 个部署文件和四段对照音频。只下载了模型文件时，使用 `pixi run --locked weights --verify`。

```bash
python benchmarks/summary.py --check
python benchmarks/verify_release.py
python benchmarks/verify_release.py --snapshot /path/to/full-snapshot
```

项目 CI 检查接口、权限、归档、摘要、部署配置、网页脚本与上述离线记录。未安装 PyTorch 时跳过两项数值用例。两台实际运行环境中的 14 项测试和各 79 项 Rust 测试通过。上游 Python 全集仍有平台、文档与旧测试签名问题，具体范围见[测试说明](../benchmarks/README.md)。

## English

Follow the [setup steps](../README.en.md) and add `-f compose.yaml -f compose.verified.yaml` after `docker compose` to use the tested digests. The ARM64 image generated nine FLACs on Ascend 910C. All nine matched the development run at the same setting and seed on that device. Graph replay preserved the reference bytes for the tested cases. The optional fast path changes the waveform. RTX 6000D inference ran in native Pixi. The CUDA container check covered installation and offline reinitialization on a CPU runner. Both live services passed browser, download and score recovery checks. The offline verifier can also compare a complete, licensed model snapshot with the recorded deployment hashes and audio samples.
