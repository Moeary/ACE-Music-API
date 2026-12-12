# 本地 HTTP API

[ACE Music](https://acemusic.ai) · [模型协议](../LICENSE-MODEL) · [部署指南](deploy.md) · [English](../README.en.md)

把服务用于自己的机器和受信任的本地应用。默认端口 23765。创作页面为 `/`，交互式 API 控制台为 `/docs`，完整结构为 `/openapi.json`。除健康检查、登录与许可外，使用 `Authorization: Bearer <token>`。浏览器采用同源 HttpOnly 会话。请求体使用 JSON 和固定 Content-Length，普通请求最大 2 MiB。

## 一个完整的例子

终端示例使用 Bash、curl 与 jq。若从其他目录启动，请调整密钥路径。避免将密钥提交到源码。

```bash
BASE=http://127.0.0.1:23765
export ACE_API_TOKEN="$(cat data/api.token)"
auth=(-H "Authorization: Bearer $ACE_API_TOKEN")
curl -fsS "$BASE/health"
curl -fsS "${auth[@]}" "$BASE/v1/info"
id=$(curl -fsS "${auth[@]}" -H 'Content-Type: application/json' \
  "$BASE/v1/generate" -d '{"caption":"Instrumental. Soft piano with upright bass and brushed drums.","duration":8,"max_duration":8,"abc":true,"seed":42}' | jq -er .id)
curl -fsSN "${auth[@]}" "$BASE/v1/jobs/$id/events?stream=true"
curl -fsS "${auth[@]}" "$BASE/v1/jobs/$id"
curl -fsS "${auth[@]}" "$BASE/v1/jobs/$id/result?format=flac" -o song.flac
curl -fsS "${auth[@]}" "$BASE/v1/jobs/$id/score" -o song.abc
```

## 输入

`POST /v1/generate` 接受以下字段。校验成功返回 202、任务的 `Location`、`id`、`batch`、`status`、`options`、`song` 和 `links`。同一 ID 可在官方工作台和 `/api/sessions/{id}` 查询。

| 字段 | 含义 |
| --- | --- |
| `caption` | 必填。描述风格、编制、节奏、声音或演唱语言。 |
| `lyrics` | 歌词，可含 [Verse] 等分段。纯音乐留空。 |
| `duration`、`max_duration` | 目标时长与上限，0.08–600 秒。音乐 token 以 80 毫秒为粒度。 |
| `seed`、`batch` | 随机种子，省略或用 -1 由引擎决定。一次提交 1–8 首，按队列串行执行。 |
| `abc`、`music`、`score` | 先写乐谱、是否生成音频、可选已有 ABC。仅生成乐谱时传 `"abc":true,"music":false`。 |
| `bpm`、`keyscale`、`timesignature` | 指定速度、调性和每小节拍数。 |
| `streaming` | 默认启用，允许按窗口输出音频。与 HTTP 事件订阅方式独立。 |
| `workspace` | 官方曲库中的工作区 ID。 |
| `sampling` | 按 plan、abc、music 分阶段传入 temperature、top_k、top_p、penalty 和 window。 |
| `sampler`、`steps`、`cfg_scale`、`redo`、`score_batch` | 高级参数，用于选择 ab3 或 euler16、扩散步数、引导、窗口交接和乐谱批次。默认沿用上游设置。 |

## 跟踪、暂停和续写

| 方法与路径 | 结果 |
| --- | --- |
| `GET /health` | 只返回服务状态、是否就绪和版本。 |
| `GET /v1/info` | 设备、运行配置、队列长度、模型版本、采样默认值和许可。 |
| `GET /v1/jobs?q=&offset=0` | 每页 20 首，按 `more` 翻页。 |
| `GET /v1/jobs/{id}` | 当前状态与实际选项。 |
| `GET /v1/jobs/{id}/events?since=0` | 每次至多 256 条。下一次把 `since` 设为最后一条的 `seq`，满页时继续读取。 |
| `GET /v1/jobs/{id}/events?stream=true` | SSE 事件，结束时收到名为 end 的事件。断线后用 `since` 续读。 |
| `GET /v1/jobs/{id}/result?format=flac` | 支持 flac、wav、mp3。暂停或停止时可导出已生成的片段。 |
| `GET /v1/jobs/{id}/score` | 导出 ABC 文本。使用最新的累计乐谱，兼容仅发 `abc` 的引擎。 |
| `POST /v1/jobs/{id}/pause`、`/resume` | 到安全边界后暂停，或恢复。恢复后重新订阅事件。 |
| `POST /v1/jobs/{id}/cancel`、`/stop` | 两者等效，停止并保留已有结果。 |
| `POST /v1/jobs/{id}/retake` | 用 `{"seconds":4,"seed":13}` 或 `{"abc_prefix":"X:1\\nK:C\\nCDEF|" }` 指定保留的开头。另建任务，保留原曲。 |

状态可能为 created、queued、running、pausing、paused、complete、stopped、failed。错误详情见 error 事件。直到出现音频后，可按 audio 事件的 start、end 范围通过 `GET /api/sessions/{id}/pcm?start=0&end=215040` 取得原生 PCM。原生曲库、试听和作品元数据接口沿用[固定版本文档](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/54cc0996633b726a1d01c7cec9e05816ef9b758e/docs/API.md)。管理类路由使用白名单。内部引擎端口有独立密钥。

未授权响应 401，模型未就绪为 503，过早下载为 409，非法参数为 422。仅生成乐谱的任务没有音频。重复提交会产生新任务，请在客户端保存 `id`。默认不跨域，API 密钥不接受 URL 参数。
