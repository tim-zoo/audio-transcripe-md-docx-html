#!/usr/bin/env python3
"""Decode, recognize and diarize recordings locally, caching relative-time results."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen

from local_io import atomic_output, file_lock, read_json, write_json

RATE = 16000
CACHE = Path.home() / ".audio-transcribe"
SCHEMA = 1
# Change the respective revision when its model defaults or output semantics change.
RECOGNITION_REVISION = 1
DIARIZATION_REVISION = 2
SENSE_LANGUAGES = {"zh", "en", "ja", "ko", "yue"}
SENSE_RELEASE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
SENSE_HUB = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SEGMENTATION = "sherpa-onnx-pyannote-segmentation-3-0"
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
EMBEDDING = "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
VOICE_FILES = ("av", "numpy", "sherpa_onnx")
PACKAGES = ("av>=14,<20", "numpy>=1.26,<3", "sherpa-onnx==2.0.3")
LANGUAGE_ALIASES = {
    "cmn": "zh", "zho": "zh", "chi": "zh", "eng": "en", "jpn": "ja",
    "kor": "ko", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
    "spa": "es", "rus": "ru", "ara": "ar", "por": "pt", "ita": "it", "hin": "hi",
}


def log(message):
    print(message, file=sys.stderr, flush=True)


def language_code(value):
    code = value.strip().lower().replace("_", "-").split("-", maxsplit=1)[0]
    code = LANGUAGE_ALIASES.get(code, code)
    if not re.fullmatch(r"[a-z]{2,3}", code) or code in {"und", "mul", "zxx"}:
        raise argparse.ArgumentTypeError("请填写已确认的语言代码，例如 zh、en、yue 或 fr。")
    return code


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, nargs="+", help="按交付顺序列出本地录音")
    parser.add_argument("--inspect", action="store_true", help="仅检查音轨语言、创建时间及媒体时长")
    parser.add_argument("--language", type=language_code, help="已确认的主要语言")
    parser.add_argument("--also-language", type=language_code, action="append", default=[], help="已确认的混用语言，可重复")
    parser.add_argument("--model", choices=("auto", "sensevoice", "whisper"), default="auto")
    parser.add_argument("--whisper-size", default="small", help="多语 faster-whisper 模型尺寸；默认 small")
    parser.add_argument("--track", type=int, default=0, help="音轨序号，从 0 起")
    parser.add_argument("--speakers", type=int, default=-1, help="已知发言人数；默认自动聚类")
    parser.add_argument("--threshold", type=float, default=0.52, help="自动聚类阈值")
    parser.add_argument("--device", choices=("auto", "cpu"), default="auto")
    parser.add_argument("--cache-dir", type=Path, default=CACHE)
    parser.add_argument("--runtime-python", type=Path, help="已有本地运行环境的 Python，可使用 CUDA 版 sherpa-onnx")
    parser.add_argument("--offline", action="store_true", help="只用现有本地依赖及模型")
    parser.add_argument("--output", type=Path, help="转写和分段结果 JSON")
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.track < 0 or args.speakers < -1 or args.speakers == 0 or not 0 < args.threshold <= 1:
        parser.error("请检查 --track、--speakers 和 --threshold 的取值。")
    if not args.inspect and not (args.language and args.output):
        parser.error("转写需要 --language 和 --output。可先用 --inspect 检查音轨。")
    args.languages = list(dict.fromkeys([args.language, *args.also_language])) if args.language else []
    if args.model == "auto":
        args.model = "sensevoice" if set(args.languages) <= SENSE_LANGUAGES else "whisper"
    if args.model == "sensevoice" and not set(args.languages) <= SENSE_LANGUAGES:
        parser.error("该语言组合请使用本地 Whisper 模型。")
    if args.model == "whisper" and args.whisper_size not in {
        "tiny", "base", "small", "medium", "large-v1", "large-v2", "large-v3", "large-v3-turbo", "turbo"
    }:
        parser.error("请选择 faster-whisper 的多语模型尺寸。")
    args.cache_dir = args.cache_dir.expanduser().resolve()
    args.audio = [path.expanduser().resolve(strict=True) for path in args.audio]
    if any(not path.is_file() for path in args.audio):
        parser.error("请输入本地录音文件。")
    if args.output and args.output.resolve() in args.audio:
        parser.error("输出路径与原录音相同。")
    return args


def work_items(args):
    settings = {
        "revision": RECOGNITION_REVISION,
        "model": args.model,
        "languages": args.languages,
        "whisper_size": args.whisper_size if args.model == "whisper" else None,
    }
    clustering = {
        "revision": DIARIZATION_REVISION,
        "speakers": args.speakers,
        "threshold": args.threshold if args.speakers < 0 else None,
    }
    asr_key = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:20]
    diar_key = hashlib.sha256(json.dumps(clustering, sort_keys=True).encode()).hexdigest()[:20]
    items = []
    for source in args.audio:
        with source.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        recording = f"r-{digest[:24]}-a{args.track}"
        job = args.cache_dir / "jobs" / recording
        items.append((source, recording, job / f"asr-{asr_key}.json", job / f"speakers-{diar_key}.json"))
    if len({item[1] for item in items}) != len(items):
        raise ValueError("输入含相同音轨，请按录音顺序各列一次。")
    return items


def cached(path, kind):
    try:
        value = read_json(path)
        if value["schema"] == SCHEMA and isinstance(value[kind], list):
            if kind == "segments" and not (value["duration"] > 0 and isinstance(value["media"], dict)):
                return None
            return value
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def emit(args, items):
    recordings = []
    for source, recording, asr_path, diar_path in items:
        asr = cached(asr_path, "segments")
        diar = cached(diar_path, "speakers")
        if asr is None or diar is None:
            raise RuntimeError(f"缓存生成不完整：{source.name}")
        recordings.append({
            "id": recording, "name": source.name,
            **{key: asr[key] for key in ("duration", "media", "model", "device", "languages", "segments")},
            "speakers": diar["speakers"],
        })
    write_json(args.output, {"schema": SCHEMA, "recordings": recordings})
    print(args.output.resolve())


def runtime(args):
    if args.runtime_python:
        # A virtual environment can symlink its console Python to the system interpreter.
        interpreter = args.runtime_python.expanduser().absolute()
        if not interpreter.is_file():
            raise FileNotFoundError(f"找不到本地 Python 解释器：{interpreter}")
        return interpreter
    modules = ("av",) if args.inspect else VOICE_FILES
    packages = PACKAGES[:1] if args.inspect else PACKAGES
    if args.model == "whisper" and not args.inspect:
        modules += ("faster_whisper",)
        packages += ("faster-whisper>=1.2,<2",)
    venv = args.cache_dir / "venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    with file_lock(args.cache_dir / "venv.lock"):
        if not python.exists() and all(importlib.util.find_spec(module) for module in modules):
            return Path(sys.executable)
        uv = shutil.which("uv")
        if not python.exists():
            if not uv:
                raise RuntimeError("运行环境缺少依赖。请安装 uv，或用 --runtime-python 指定已有环境。")
            command = [uv, "venv", "--python", "3.12", str(venv)]
            if args.offline:
                command.append("--offline")
            subprocess.run(command, check=True)
        test = "; ".join("import " + module for module in modules)
        if subprocess.run([python, "-c", test], capture_output=True).returncode:
            if not uv:
                raise RuntimeError(f"请用 uv 在 {venv} 安装缺失的依赖。")
            command = [uv, "pip", "install", "--python", str(python), *packages]
            if args.offline:
                command.append("--offline")
            subprocess.run(command, check=True)
    return python


def download(url, destination):
    log(f"下载本地运行所需的模型资源：{url}")
    with urlopen(Request(url, headers={"User-Agent": "audio-transcribe/1.0"}), timeout=60) as source:
        if source.status != 200:
            raise OSError(f"模型下载返回 HTTP {source.status}")
        length = source.headers.get("Content-Length")
        with atomic_output(destination) as temporary:
            with temporary.open("wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
            size = temporary.stat().st_size
            if not size or (length is not None and size != int(length)):
                raise OSError("模型下载不完整")


def present(path):
    return path.is_file() and path.stat().st_size > 0


def single_model(destination, url, offline):
    if present(destination):
        return
    if offline:
        raise FileNotFoundError(f"离线模式缺少模型 {destination}")
    download(url, destination)


def archive_models(root, url, targets, offline, fallback=None):
    if all(present(root / path) for path in targets):
        return
    if offline:
        absent = next(root / path for path in targets if not present(root / path))
        raise FileNotFoundError(f"离线模式缺少模型 {absent}")
    try:
        with tempfile.TemporaryDirectory(prefix="model-", dir=root) as folder:
            archive = Path(folder) / "model.tar.bz2"
            download(url, archive)
            with tarfile.open(archive) as package:
                for path in targets:
                    if present(root / path):
                        continue
                    name = Path(path).name
                    entries = [item for item in package.getmembers() if item.isfile() and Path(item.name).name == name]
                    if len(entries) != 1 or not entries[0].size:
                        raise ValueError(f"模型归档文件缺少唯一的 {name}")
                    with package.extractfile(entries[0]) as source, atomic_output(root / path) as target:
                        with target.open("wb") as handle:
                            shutil.copyfileobj(source, handle)
    except (OSError, tarfile.TarError, ValueError):
        if fallback is None:
            raise
        for path in targets:
            single_model(root / path, f"{fallback}/{Path(path).name}", offline=False)


def models(args, need_asr, need_diarization):
    root = args.cache_dir / "models"
    with file_lock(root / "models.lock"):
        if need_asr:
            single_model(root / "silero_vad.onnx", f"{RELEASES}/asr-models/silero_vad.onnx", args.offline)
            if args.model == "sensevoice":
                archive_models(
                    root, f"{RELEASES}/asr-models/{SENSE_RELEASE}.tar.bz2",
                    ("sensevoice/model.int8.onnx", "sensevoice/tokens.txt"), args.offline,
                    fallback=f"https://huggingface.co/csukuangfj/{SENSE_HUB}/resolve/main",
                )
            else:
                from faster_whisper.utils import download_model

                whisper = root / "whisper" / args.whisper_size
                required = ("model.bin", "config.json", "tokenizer.json")
                if not all(present(whisper / part) for part in required):
                    if args.offline:
                        raise FileNotFoundError(f"离线模式缺少完整的 Whisper 权重：{whisper}")
                    download_model(args.whisper_size, output_dir=str(whisper))
                if not all(present(whisper / part) for part in required):
                    raise FileNotFoundError(f"Whisper 权重下载不完整：{whisper}")
        if need_diarization:
            archive_models(
                root, f"{RELEASES}/speaker-segmentation-models/{SEGMENTATION}.tar.bz2",
                (f"{SEGMENTATION}/model.onnx",), args.offline,
            )
            single_model(root / "eres2net.onnx", f"{RELEASES}/speaker-recongition-models/{EMBEDDING}", args.offline)
    return root


def metadata(source, stream):
    def creation(tags):
        return {key: value for key, value in tags.items() if "creation" in key.lower() or key.lower() == "date"}

    return {
        "language": stream.metadata.get("language"),
        "container_time_tags": creation(source.metadata),
        "track_time_tags": creation(stream.metadata),
    }


def open_track(source, track):
    try:
        return source.streams.audio[track]
    except IndexError as exc:
        raise ValueError(f"音轨 {track} 不存在，文件共有 {len(source.streams.audio)} 条音轨。") from exc


def inspect_audio(paths):
    import av

    results = []
    for path in paths:
        with av.open(str(path), options={"protocol_whitelist": "file,crypto,data"}) as source:
            streams = []
            for index, stream in enumerate(source.streams.audio):
                streams.append({
                    "track": index,
                    **metadata(source, stream),
                    "stream_duration_seconds": (
                        float(stream.duration * stream.time_base)
                        if stream.duration is not None and stream.time_base is not None else None
                    ),
                })
            results.append({
                "name": path.name,
                "container_duration_seconds": source.duration / av.time_base if source.duration is not None else None,
                "audio_streams": streams,
            })
    print(json.dumps(results, indent=2, ensure_ascii=False))


def decode(path, track):
    import av
    import numpy as np

    resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
    samples = []
    with av.open(str(path), options={"protocol_whitelist": "file,crypto,data"}) as source:
        stream = open_track(source, track)
        info = metadata(source, stream)
        for frame in source.decode(stream):
            samples.extend(output.to_ndarray().reshape(-1) for output in resampler.resample(frame))
        samples.extend(output.to_ndarray().reshape(-1) for output in resampler.resample(None))
    if not samples:
        raise ValueError(f"音轨为空：{path.name}")
    return np.concatenate(samples), info


def vad_intervals(samples, root):
    import numpy as np
    import sherpa_onnx as sherpa

    config = sherpa.VadModelConfig()
    config.sample_rate = RATE
    config.num_threads = 1
    config.silero_vad.model = str(root / "silero_vad.onnx")
    config.silero_vad.threshold = 0.39
    config.silero_vad.min_speech_duration = 0.17
    config.silero_vad.min_silence_duration = 0.34
    config.silero_vad.max_speech_duration = 17
    vad = sherpa.VoiceActivityDetector(config, buffer_size_in_seconds=100)
    window = config.silero_vad.window_size

    def drain():
        while not vad.empty():
            start = vad.front.start
            end = min(len(samples), start + len(vad.front.samples))
            vad.pop()
            if end > start:
                yield max(0, start), end

    for start in range(0, len(samples), window):
        piece = samples[start:start + window]
        if len(piece) < window:
            piece = np.pad(piece, (0, window - len(piece)))
        vad.accept_waveform(piece)
        yield from drain()
    vad.flush()
    yield from drain()


def recognizer(model, root, languages, whisper_size, device):
    if model == "sensevoice":
        import sherpa_onnx as sherpa

        engine = sherpa.OfflineRecognizer.from_sense_voice(
            model=str(root / "sensevoice/model.int8.onnx"), tokens=str(root / "sensevoice/tokens.txt"),
            num_threads=4, use_itn=True, language=languages[0] if len(languages) == 1 else "auto",
            provider="cuda" if device == "cuda" else "cpu",
        )

        def sense(samples):
            stream = engine.create_stream()
            stream.accept_waveform(RATE, samples)
            engine.decode_stream(stream)
            result = stream.result
            return result.text.strip(), [
                {"start": float(at), "text": token}
                for token, at in zip(result.tokens, result.timestamps, strict=False)
            ]

        return sense

    from faster_whisper import WhisperModel

    engine = WhisperModel(
        str(root / "whisper" / whisper_size), device=device,
        compute_type="int8_float16" if device == "cuda" else "int8", cpu_threads=4, local_files_only=True,
    )

    def whisper(samples):
        segments, _ = engine.transcribe(
            samples, language=languages[0] if len(languages) == 1 else None,
            task="transcribe", word_timestamps=True, beam_size=3, condition_on_previous_text=False,
            vad_filter=False,
        )
        text, pieces = [], []
        for segment in segments:
            text.append(segment.text)
            pieces.extend(
                {"start": word.start, "end": word.end, "text": word.word} for word in (segment.words or [])
            )
        return " ".join(part.strip() for part in text).strip(), pieces

    return whisper


def probe(args):
    """Run the GPU probe in a subprocess because native provider failures can terminate it."""
    import numpy as np

    root, model, size, languages, sample = args
    run = recognizer(model, Path(root), languages.split(","), size, "cuda")
    text, _ = run(np.load(sample, allow_pickle=False))
    if not any(char.isalnum() for char in text):
        raise RuntimeError("GPU 短样本未识别到文字")
    if model == "sensevoice":
        # sherpa-onnx can fall back inside ONNX Runtime, even after decoding successfully.
        if sys.platform.startswith("linux"):
            loaded = Path("/proc/self/maps").read_text()
            provider_loaded = "libonnxruntime_providers_cuda" in loaded
        elif os.name == "nt":
            from ctypes import windll
            provider_loaded = bool(windll.kernel32.GetModuleHandleW("onnxruntime_providers_cuda.dll"))
        else:
            provider_loaded = False
        if not provider_loaded:
            raise RuntimeError("SenseVoice 未加载 CUDA 执行提供程序")
    print("gpu-ok")


def select_device(args, root, samples, intervals):
    import numpy as np

    if args.device == "cpu" or not intervals:
        return "cpu"
    if not (shutil.which("nvidia-smi") or Path("/dev/nvidia0").exists() or Path("/dev/dxg").exists()):
        log("未发现 NVIDIA GPU，使用本地 CPU。")
        return "cpu"
    begin, end = max(intervals, key=lambda pair: min(pair[1] - pair[0], 6 * RATE))
    with tempfile.TemporaryDirectory(prefix="probe-", dir=args.cache_dir) as temporary:
        sample = Path(temporary) / "speech.npy"
        np.save(sample, samples[begin:min(end, begin + 6 * RATE)], allow_pickle=False)
        command = [
            sys.executable, __file__, "_probe", str(root), args.model, args.whisper_size,
            ",".join(args.languages), str(sample),
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=45)
            diagnostics = result.stderr.lower()
            fallback = re.search(
                r"fall(?:ing)?\s*back|fallback to cpu|cuda.*(?:not available|not supported|not enabled)", diagnostics
            )
            if result.returncode == 0 and "gpu-ok" in result.stdout.splitlines() and not fallback:
                log("GPU 短样本推理通过，启用 CUDA。")
                return "cuda"
        except subprocess.TimeoutExpired:
            log("GPU 短样本推理超时。")
    log("GPU 短样本推理未通过，使用本地 CPU。")
    return "cpu"


def recognition(args, root, samples):
    intervals = list(vad_intervals(samples, root))
    device = select_device(args, root, samples, intervals)

    def run_all(selected):
        if not intervals:
            return []
        run = recognizer(args.model, root, args.languages, args.whisper_size, selected)
        segments = []
        for begin, end in intervals:
            text, pieces = run(samples[begin:end])
            if not text:
                continue
            offset, limit = begin / RATE, end / RATE
            for piece in pieces:
                piece["start"] = max(offset, min(offset + piece["start"], limit))
                if "end" in piece:
                    piece["end"] = max(piece["start"], min(offset + piece["end"], limit))
            segments.append({"start": offset, "end": limit, "text": text, "pieces": pieces})
        return segments

    try:
        return device, run_all(device)
    except RuntimeError:
        if device == "cpu":
            raise
        log("GPU 全程推理失败，改用本地 CPU 重新识别。")
        return "cpu", run_all("cpu")


def diarize(args, root, samples):
    import sherpa_onnx as sherpa

    config = sherpa.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(root / SEGMENTATION / "model.onnx")
            ), provider="cpu", num_threads=4,
        ),
        embedding=sherpa.SpeakerEmbeddingExtractorConfig(
            model=str(root / "eres2net.onnx"), provider="cpu", num_threads=3,
        ),
        clustering=sherpa.FastClusteringConfig(num_clusters=args.speakers, threshold=args.threshold),
        min_duration_on=0.24, min_duration_off=0.28,
    )
    engine = sherpa.OfflineSpeakerDiarization(config)
    duration = len(samples) / RATE
    return [
        {"start": max(0.0, float(row.start)), "end": min(duration, float(row.end)), "speaker": int(row.speaker)}
        for row in engine.process(samples).sort_by_start_time()
        if min(duration, row.end) > max(0.0, row.start)
    ]


def process(args, items):
    for source, recording, asr_path, diar_path in items:
        with file_lock(asr_path.parent / "job.lock"):
            asr = cached(asr_path, "segments")
            diar = cached(diar_path, "speakers")
            if asr is not None and diar is not None:
                log(f"复用缓存：{source.name}（{recording}）")
                continue
            root = models(args, asr is None, diar is None)
            audio, media = decode(source, args.track)
            duration = len(audio) / RATE
            log(f"本地处理：{source.name}（{duration:.3f} 秒）")
            if asr is None:
                device, segments = recognition(args, root, audio)
                asr = {
                    "schema": SCHEMA, "duration": duration, "media": media, "model": args.model,
                    "device": device, "languages": args.languages, "segments": segments,
                }
                write_json(asr_path, asr)
            if diar is None:
                speakers = diarize(args, root, audio)
                write_json(diar_path, {"schema": SCHEMA, "speakers": speakers})
    emit(args, items)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "_probe":
        probe(sys.argv[2:])
        return
    args = arguments()
    items = [] if args.inspect else work_items(args)
    if items and all(cached(a, "segments") is not None and cached(d, "speakers") is not None for _, _, a, d in items):
        log(f"复用已有本地转写和发言人分段（{len(items)} 段录音）。")
        emit(args, items)
        return
    if args._worker:
        if args.inspect:
            inspect_audio(args.audio)
        else:
            process(args, items)
        return
    interpreter = runtime(args)
    command = [str(interpreter), __file__, "--_worker", *sys.argv[1:]]
    result = subprocess.run(command)
    if result.returncode != 0:
        raise SystemExit(result.returncode if result.returncode > 0 else 1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
