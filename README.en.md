# ACE Music API

[ACE Music](https://acemusic.ai) · [中文](README.md) · [Weights](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend) · [Measurements](benchmarks/README.md) · [OpenAPI on localhost](http://127.0.0.1:23765/openapi.json)

Generate 48 kHz stereo songs locally with the [upstream editor](https://github.com/ACE-Music/ACE-Music-V1-Flash) or FastAPI. They share a queue, library and song IDs. The integration supports instrumentals, lyrics, ABC scores, incremental audio, retakes and three export formats. Moeary maintains this community integration independently. It uses the original BF16 parameters.

Read and accept the [model agreement and acceptable use policy](LICENSE-MODEL) before downloading or using the files. If you disagree, do not download or use them. This project targets personal use on a loopback port. Section 4.3 generally requires separate written authorization for hosted services whose main purpose is music generation for third parties, including APIs. See the agreement for its exceptions. Section 4.2 defines annual revenue including affiliates and certain client deployments. The threshold is USD 500,000 with a 30-day notice requirement and a 90-day transition for existing uses. Bind downstream users to the obligations in Section 5 and Exhibit A.

Try the [offline listening bundle](https://github.com/Moeary/ACE-Music-API/releases/download/v0.1.0/ACE-Music-examples.zip). Extract it, open `index.html` and press A or B to switch between takes at the same position. Six FLAC files, two ABC scores and the input JSON files are included. [Example details](examples/README.md)

## NVIDIA on Linux x86-64

The tested machine used an RTX 6000D with a CUDA 12.8 compatible driver. Install Git, curl, a C/C++ build toolchain, pkg-config and CA certificates. Rust and Python are managed by Pixi.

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

Open the [editor](http://127.0.0.1:23765/) or [interactive console](http://127.0.0.1:23765/docs) and enter the private value from `data/api.token`. Wait for `GET /health` to report `ready: true`. The console is in Chinese. The upstream editor includes a language selector. In a second terminal run `.tools/pixi run --locked smoke --abc --out demo.flac` from the same checkout.

Set `ACE_WEIGHTS` to change the model folder. The default is `~/models/ACE-Music-V1-Flash`. Both `--source upstream` and `--source mirror` select fixed revisions of the 20 files in the [manifest](ace_api/assets.json). They total 10,554,643,261 bytes. Use `weights --verify` for an offline integrity check. An existing mismatch requires explicit `--repair`.

## Containers

The [validation report](docs/validation.md) and [image manifest](docs/images.json) record the tested images. Use the commands below to pin both digests. The Ascend container ran on a 910C. On RTX 6000D we tested native Pixi inference. The CUDA image passed installation and offline initialization on a CPU runner.

Use the ARM64 image for Ascend. It contains the locked CPU PyTorch and torch-npu wheels, Python code, native server and UI. The tested combination used an Ascend 910C, CANN 9.2.1, PyTorch 2.12 and torch-npu 2.12.0.post3. Bring the driver, a compatible licensed CANN tree and the 20 original files. The CUDA x86-64 image installs the locked runtime into a local volume on first use. Both images mount weights read-only at /weights.

From the checkout, after reviewing the license, use the following commands with Docker Compose v2. Point WEIGHTS_DIR at an already downloaded model or follow [the download options](docs/deploy.md). Keep these environment variables in the same shell.

```bash
export ACE_UID=$(id -u) ACE_GID=$(id -g)
export WEIGHTS_DIR="$HOME/models/ACE-Music-V1-Flash"
export ACE_ACCEPT_LICENSE=1
mkdir -p data
(umask 077 && set -C && openssl rand -hex 32 > data/api.token)
```

On NVIDIA with the NVIDIA Container Toolkit, set `CUDA_DEVICE_ID` and run `docker compose -f compose.yaml -f compose.verified.yaml --profile cuda up -d cuda`. On ARM64, use the actual free physical device number and set the CANN tree mount to the **parent** containing `cann-9.2.1/set_env.sh`.

```bash
export ASCEND_DEVICE_ID=0
export ASCEND_DEVICE_GID=$(stat -c %g "/dev/davinci$ASCEND_DEVICE_ID")
export ASCEND_CANN_PATH=/usr/local/Ascend
docker compose -f compose.yaml -f compose.verified.yaml --profile ascend up -d ascend
```

If CANN is only available inside an authorized local image, omit ASCEND_CANN_PATH and prepare a new external volume using the [local import instructions](docs/deploy.md). The Compose file exposes a single loopback port. Use SSH port forwarding for remote desktops. Avoid multi-user or internet-facing access.

## Requests

```bash
export ACE_API_TOKEN="$(cat data/api.token)"
BASE=http://127.0.0.1:23765
curl -fsS "$BASE/v1/generate" -H "Authorization: Bearer $ACE_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"caption":"Acoustic piano and brushed drums","duration":8,"seed":42,"abc":true}'
```

Use the returned ID in `GET /v1/jobs/{id}`, poll `/events?since=0` or read SSE with `/events?stream=true`. Download `/result?format=flac` after completion or choose WAV or MP3. Use `/score` for the ABC file. POST `/pause`, `/resume`, `/cancel` or `/retake` on the job. Cancelling preserves any audio already generated. See [the request examples](docs/api.md) and the local OpenAPI schema.

## Performance and limitations

Each warmed configuration ran the same 8 s jazz, 12 s electronic and 8 s jazz requests. Median jazz generation time excluding export was 16.36 → 6.14 s on RTX 6000D and 26.60 → 16.54 s on Ascend 910C. The default graph preset produced byte-identical FLACs to the corrected standard path on the same device in these tests. The optional Ascend fast preset took 11.06 s for jazz. Its paired FP32 block solver changes rounding and the final waveform. The two examples had about 29.35 and 23.1 dB SNR relative to standard on the same device. Do not assume identical output across different hardware or software versions. Run `python benchmarks/summary.py --check` to reproduce the summary offline.

Choose `ACE_ACCELERATION=standard`, `graph` (default), or `fast` (Ascend only) at launch. This release fixes the runtime and paths at startup. It omits desktop settings, profile runs, hot-swapping precision and optional SheetSage2 transcription. Native Windows installation has not been tested.

The [Apache license](LICENSE) covers our integration. See [third-party credits](THIRD_PARTY.md), [NOTICE](NOTICE) and the separate [model terms](LICENSE-MODEL). Retain the visible [ACE Music](https://acemusic.ai) attribution on derived interfaces and project pages.
