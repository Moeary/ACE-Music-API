# 部署指南

[ACE Music](https://acemusic.ai) · [首页](../README.md) · [English](../README.en.md) · [权重仓库](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend)

本指南面向一台机器上的个人使用。选择一个后端。使用前阅读[协议及附件 A](../LICENSE-MODEL)，同意后再设置 `ACE_ACCEPT_LICENSE=1`。软件和模型文件的公开分发不代表取得了对外运营音乐生成 API 的许可。

## 1. 下载模型和生成密钥

为使用[已测镜像](validation.md)，可在以下所有 Compose 操作前执行 `export COMPOSE_FILE=compose.yaml:compose.verified.yaml`。直接使用 `docker run` 时，把示例中的镜像标签替换为[相同平台的完整 ref](images.json)。如需使用后续最新标签，取消该环境变量即可。

在仓库根目录执行。需要 Docker Engine 和 Compose v2。请以有权访问 Docker 的普通账号操作。示例中的 `ACE_UID` 与 `ACE_GID` 需要能读模型、能写作品目录。请在同一个终端内运行所选分支。

```bash
export ACE_UID=$(id -u) ACE_GID=$(id -g)
export WEIGHTS_DIR="$HOME/models/ACE-Music-V1-Flash"
export DATA_DIR="$PWD/data"
export ACE_ACCEPT_LICENSE=1
mkdir -p "$WEIGHTS_DIR" "$DATA_DIR"
if ! test -e "$DATA_DIR/api.token"; then
  (umask 077 && set -C && openssl rand -hex 32 > "$DATA_DIR/api.token")
fi
```

密钥由服务和浏览器共用。保存在私有目录，避免上传到仓库。不要把它写入 URL。可在同机两个服务中使用不同的目录、密钥、物理设备和 `ACE_PORT`。

有本机 Pixi 环境的用户，按[首页](../README.md)的命令安装后执行下面两行。

```bash
pixi run --locked weights --source mirror --root "$WEIGHTS_DIR"
pixi run --locked weights --verify --root "$WEIGHTS_DIR"
```

如果没有 Python 环境，可直接用对应镜像拉取并验证。ARM64 选 ascend，x86-64 选 cuda。CUDA 需要先安装本地运行卷，运行下载命令时同样挂载该卷。下载阶段不占用加速卡。

```bash
backend=ascend
image=ghcr.io/moeary/ace-music-api:$backend
runtime=()
if [ "$backend" = cuda ]; then runtime=(-v ace-music-cuda-runtime:/opt/ace/.pixi); fi
docker run --rm --user "$ACE_UID:$ACE_GID" "${runtime[@]}" \
  -v "$WEIGHTS_DIR:/weights" -e ACE_ACCEPT_LICENSE "$image" weights --source mirror
docker run --rm --network none --user "$ACE_UID:$ACE_GID" "${runtime[@]}" \
  -v "$WEIGHTS_DIR:/weights:ro" "$image" weights --verify
```

也可以从[原始模型](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash)下载，改用 `--source upstream`。若在联网机上下载后复制到离线机，请保留 `lm/loop`、`dit/tokenizer`、`decoder` 等相对目录和根目录许可文件。启动时会对全部 20 个文件重新计算 SHA-256。避免把数据目录放在权重目录内。

## 2A. NVIDIA 容器

需要与 CUDA 12.8 兼容的驱动及 NVIDIA Container Toolkit。镜像仅包含原生程序、已适配源码、界面和 Pixi。首次启动会联网安装 CUDA 相关依赖，后续在相同配置下复用 `ace-music-cuda-runtime`。在同一 UID 下创建和复用该卷。用 `nvidia-smi` 查看负载，指定一张空闲卡。

```bash
export CUDA_DEVICE_ID=0
docker compose --profile cuda up -d cuda
docker compose logs -f cuda
```

可先在有网络的环境执行 `docker run --rm --user "$ACE_UID:$ACE_GID" -v ace-music-cuda-runtime:/opt/ace/.pixi ghcr.io/moeary/ace-music-api:cuda init`。不使用容器时，优先选[原生 Pixi](../README.md)。

## 2B. Ascend 容器

使用 Linux ARM64，镜像包含完整 Pixi 环境。实测组合为 910C、CANN 9.2.1、torch-npu 2.12.0.post3 和 PyTorch 2.12.0。需要匹配的宿主机驱动。容器仅可见一个指定的物理芯片，应用内部使用逻辑 `npu:0`。板卡号和芯片的设备文件编号可能不同。先查看 `npu-smi info` 与 `/dev/davinci*`，下例的 0 请换成实际空闲编号。

```bash
export ASCEND_DEVICE_ID=0
export ASCEND_DEVICE_GID=$(stat -c %g "/dev/davinci$ASCEND_DEVICE_ID")
export CANN_ROOT=/usr/local/Ascend/cann-9.2.1
export ACE_ACCELERATION=graph
```

**已有 CANN 目录**时指定父目录，要求其中存在 `cann-9.2.1/set_env.sh` 和驱动挂载点。

```bash
export ASCEND_CANN_PATH=/usr/local/Ascend
```

**只有本地厂商镜像**时，确认授权允许在本机复用，然后用空卷导入。只在本机复制，默认禁止拉取厂商镜像。不会覆盖非空卷。若厂商镜像标签不同，请将 `CANN_IMAGE` 改为对应的本地名称。

```bash
unset ASCEND_CANN_PATH
export CANN_IMAGE=quay.io/ascend/vllm-ascend:v0.32.0rc1-a3
export ACE_CANN_VOLUME=ace-music-cann
docker compose --profile cann-init run --rm cann-init
```

两条路径任选其一，随后启动。

```bash
docker compose --profile ascend up -d ascend
docker compose logs -f ascend
```

`ACE_ACCELERATION` 可设为 `standard`、`graph` 或 `fast`。默认图回放只加速语言模型的单 token 阶段。`fast` 会额外改变 DiT 的求解顺序，使用前请看[误差记录](../benchmarks/README.md)。切换时在任务结束后重新执行 `docker compose --profile ascend up -d ascend`。部署文件不使用特权容器，无须映射所有 NPU。

## 3. 访问和检查

- 默认监听主机回环端口 23765。远程机器可在个人电脑运行 `ssh -N -L 127.0.0.1:23765:127.0.0.1:23765 user@host`。连接第二台时换用另一个本地端口，例如 23766。
- `curl -fsS http://127.0.0.1:23765/health` 返回进程状态。等到 `ready` 为真。首次安装 CUDA 依赖时 HTTP 进程尚未启动。权重检查和预热阶段都可能耗时。
- 用 [创作工作台](http://127.0.0.1:23765/) 试听，或用 [API 控制台](http://127.0.0.1:23765/docs) 测试接口。修改映射端口后相应替换浏览器地址。新模型与生成文件均不会被上传到外部服务。
- 关闭请在当前配置中运行 `docker compose --profile ascend down` 或 `docker compose --profile cuda down`。保留本地模型、数据和运行卷。不要在生成中途重建容器。
- 本地构建可用 `docker build -f Dockerfile.ascend -t ghcr.io/moeary/ace-music-api:ascend .`，在 ARM64 机器执行。CUDA 同理换成 x86-64 和对应 Dockerfile。已发布版本优先直接拉取。

## 排查

| 现象 | 检查 |
| --- | --- |
| `401` | 在当前端口重新登录。服务重启后浏览器会话失效。API 请求使用 Bearer。 |
| `421` 或 `403` | 使用同源的 localhost 或 127.0.0.1 地址，通过 SSH 转发。不要改写 Host 或跨站提交。 |
| 模型校验失败 | 用 `weights --verify` 找出缺件。确认后用原来源和 `--repair` 仅替换错误文件。 |
| `libhccl.so` 加载失败 | 核对 CANN 根目录、驱动挂载和版本。在没有 CANN 的 ARM64 宿主机直接导入 Transformers 可能触发此错误。 |
| NPU 打开失败 | 检查设备文件组、映射和板卡占用，确认只向该服务分配了一张芯片。 |
| 图捕获不受支持 | 显式选择 `standard` 并重启。项目不会擅自切到 CPU。 |
| 原生构建机无法联网 | 可传 `pixi run --locked prepare --archive /path/to/source.tar.gz`。使用固定提交的 GitHub 源码包，预先准备 Cargo 和 Pixi 缓存，程序会校验包摘要。 |
