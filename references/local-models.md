# 本地模型与运行环境

## 语言与音轨

使用 `transcribe_local.py --inspect 音频文件` 查看每条音轨的语言和时长，以及媒体里的时间标签。音轨序号从 0 开始。音轨标注为 `und`、缺失或与用户说明冲突时，请用户确认语言。多音轨用 `--track` 指定。某批录音的语言或音轨不同，可以分批识别，再按交付顺序合并两份原始清单的 `recordings` 数组。

- 普通话、粤语、英语、日语、韩语及其混用优先使用 SenseVoice INT8。其中一种语言用 `--language`，多语再按需重复 `--also-language`，模型按语音段自动识别语言。 [SenseVoice 模型说明](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html)
- 其他语言或跨上述范围的混用走本地 faster-whisper。默认使用多语 `small`，可用 `--whisper-size` 调整，或用 `--model whisper` 显式选择。多语按语音段分辨，短的切换和术语需要复核。 [faster-whisper 项目说明](https://github.com/SYSTRAN/faster-whisper)
- 所有模型路径都在本机。PyAV 解码为 16 kHz 单声道浮点样本，Silero VAD 找语音区间。sherpa-onnx 用 Pyannote 3.0 分段和 ERes2Net 聚类，已知发言人数时可以传 `--speakers`。区间可能重叠。 [sherpa-onnx 发言人分段](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/index.html)

## 准备和复用

脚本优先读取相同音轨和参数的识别、分段缓存。不同聚类配置可以复用识别结果。缓存约定为 `~/.audio-transcribe/jobs/<录音ID>/`，文件按识别语言、模型或分段设置区分。路径和文件名不参与音轨 ID 的计算。需要独立重跑时可以指定另一个 `--cache-dir`。

首次缺失时只下载公开依赖和模型。已有权重可放在下列位置。打开 `--offline` 时使用已有依赖缓存和模型文件，缺失时提示相应资源。

| 模型 | `~/.audio-transcribe/models/` 下的路径 |
| --- | --- |
| Silero VAD | `silero_vad.onnx` |
| SenseVoice INT8 | `sensevoice/model.int8.onnx` 和 `sensevoice/tokens.txt` |
| Pyannote 3.0 | `sherpa-onnx-pyannote-segmentation-3-0/model.onnx` |
| ERes2Net Base | `eres2net.onnx` |
| faster-whisper | `whisper/<模型尺寸>/` |

自动模式检测 NVIDIA GPU，抽取最多 6 秒的有声片段，实际跑通短样本推理后才启用 CUDA。SenseVoice 需要可用的 CUDA 版 sherpa-onnx 执行提供程序。faster-whisper 需要与 CTranslate2 版本匹配的 CUDA 及 cuDNN。已准备好 GPU 环境时用 `--runtime-python` 指向它。探测失败时使用本地 CPU；也可以直接传 `--device cpu`。发言人分段和 VAD 在 CPU 上运行。 [CUDA 依赖说明](https://github.com/SYSTRAN/faster-whisper#gpu)

对于较长录音，等待脚本成功退出，再用 JSON 的 `duration` 与末尾段落核对覆盖。末尾有静音时，最后一条文本可以早于文件终点。复听末尾疑点，并保留“不清楚”等必要标记。
