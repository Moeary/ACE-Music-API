# 离线听音对照

[ACE Music](https://acemusic.ai) · [试听包](https://github.com/Moeary/ACE-Music-API/releases/download/v0.1.0/ACE-Music-examples.zip) · [6 个原始 FLAC 与乐谱](https://huggingface.co/Moear/ACE-Music-V1-Flash-Ascend/tree/main/examples) · [测试方法](../benchmarks/README.md)

完整解压 `ACE-Music-examples.zip`，用支持 FLAC 的浏览器打开包内 `index.html`。无需启动服务、下载模型或联网。选择曲目，拖动波形定位。播放中点击版本按钮或按 A、B 可以在同一时间位置切换。波形按每段音频的均方根单独归一化显示，音频文件未改变。

- 《河堤》是两台设备使用同一份歌词、描述和种子分别生成的中文演唱。A 为 RTX 6000D 图回放，B 为 910C 快速档。两版旋律和节奏有别。
- 爵士和电子乐是同一台 910C 的求解器对照。A 为默认图回放，B 为快速档。页面记录的是引擎完成时间，不包含预热和下载。信噪比描述 PCM 波形差异。

## 从源码生成试听包

本目录是页面模板。打包脚本校验已发布的音频、请求和乐谱，再生成本地数据文件。需要 Python 3.11 或更新版本、FFmpeg 和 Hugging Face CLI。直接在仓库根目录运行下面的命令可只下载示例。输出路径须尚不存在。

```bash
hf download Moear/ACE-Music-V1-Flash-Ascend \
  --revision f1ffbe723cc77ae1256ba3ed760bd1bdf938bb2e \
  --include 'examples/*' --include SHA256SUMS --local-dir .qa/preview
python scripts/pack_examples.py .qa/preview .qa/ACE-Music-examples.zip
```

## English

Extract the release archive and open its `index.html` in a browser with FLAC support. No server or weights are needed. Use A and B to switch versions while keeping the playback position. The first pair shares a Mandarin prompt and lyrics across two devices. The other two compare the default and fast solvers on the same Ascend 910C. Each displayed envelope is normalized independently. Use the commands above to build the bundle from the verified audio files with Python 3.11+, FFmpeg and the Hugging Face CLI.
