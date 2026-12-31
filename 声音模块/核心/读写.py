# -*- coding: utf-8 -*-
"""通用音频读写层：soundfile/libsndfile 优先，FFmpeg 作为扩展解码器。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from 媒体引擎 import (
    ExternalToolError, ExternalToolNotFoundError,
    ExternalToolProcessError, ExternalToolTimeoutError,
    find_executable, run_command,
)

from .数据模型 import AudioData
from .异常 import (
    AudioDecodeError,
    AudioEncodeError,
    AudioFormatError,
    AudioUnsupportedError,
    AudioValidationError,
)

默认编码 = {
    ".wav": ("WAV", "PCM_16"),
    ".flac": ("FLAC", "PCM_16"),
    ".ogg": ("OGG", "VORBIS"),
    ".aiff": ("AIFF", "PCM_16"),
    ".aif": ("AIFF", "PCM_16"),
}


def _run(command: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    try:
        return run_command(command, timeout=timeout)
    except ExternalToolNotFoundError as exc:
        raise AudioUnsupportedError("未找到所需的 FFmpeg/ffprobe 可执行程序") from exc
    except ExternalToolProcessError as exc:
        raise AudioFormatError(str(exc) or "外部音频组件执行失败") from exc
    except ExternalToolTimeoutError as exc:
        raise AudioDecodeError("音频处理超时") from exc
    except ExternalToolError as exc:
        raise AudioFormatError(f"外部音频组件执行失败：{exc}") from exc


def _ffprobe(path: Path) -> dict[str, Any]:
    if find_executable("ffprobe") is None:
        raise AudioUnsupportedError("soundfile 无法读取该格式，且 ffprobe 不可用")
    result = _run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries",
        "stream=sample_rate,channels,codec_name,channel_layout,duration:"
        "format=format_name,duration",
        "-of", "json", str(path),
    ])
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
        stream = payload["streams"][0]
        rate = int(stream["sample_rate"])
        channels = int(stream["channels"])
        if rate <= 0 or channels <= 0:
            raise ValueError("无效的采样率或声道数")
        return {
            "sample_rate_hz": rate,
            "channels": channels,
            "codec": stream.get("codec_name", "unknown"),
            "channel_layout": stream.get("channel_layout"),
            "container": payload.get("format", {}).get("format_name"),
            "duration_seconds": float(
                stream.get("duration")
                or payload.get("format", {}).get("duration")
                or 0.0
            ),
        }
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise AudioFormatError("ffprobe 未返回有效的音频流信息") from exc


def probe_audio(path: str | Path) -> dict[str, Any]:
    """探测文件的容器、编码、采样率、声道和时长。"""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    try:
        info = sf.info(str(source))
        return {
            "source_format": source.suffix.lower().lstrip("."),
            "container": info.format,
            "encoding": info.subtype,
            "sample_rate_hz": int(info.samplerate),
            "channels": int(info.channels),
            "frames": int(info.frames),
            "duration_seconds": float(info.duration),
            "probe": "soundfile/libsndfile",
        }
    except (sf.LibsndfileError, RuntimeError, OSError):
        details = _ffprobe(source)
        return {
            **details,
            "source_format": source.suffix.lower().lstrip("."),
            "frames": None,
            "probe": "ffprobe",
        }


def _read_with_ffmpeg(
    path: Path, start_seconds: float, duration_seconds: float | None
) -> AudioData:
    details = _ffprobe(path)
    rate = details["sample_rate_hz"]
    channels = details["channels"]
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if start_seconds:
        command += ["-ss", f"{start_seconds:.9f}"]
    if duration_seconds is not None:
        command += ["-t", f"{duration_seconds:.9f}"]
    command += [
        "-map", "0:a:0", "-vn", "-ar", str(rate), "-ac", str(channels),
        "-f", "f64le", "-acodec", "pcm_f64le", "pipe:1",
    ]
    result = _run(command)
    frame_width = channels * np.dtype("<f8").itemsize
    if len(result.stdout) == 0 or len(result.stdout) % frame_width:
        raise AudioDecodeError("FFmpeg 输出为空或样本字节数与声道数不匹配")
    samples = np.frombuffer(result.stdout, dtype="<f8").reshape(-1, channels).copy()
    return AudioData(
        samples=samples,
        sample_rate_hz=rate,
        sample_format="float64",
        encoding=str(details["codec"]),
        source_format=path.suffix.lower().lstrip("."),
        metadata={
            "decoder": "FFmpeg",
            "container": details.get("container"),
            "channel_layout": details.get("channel_layout"),
            "start_seconds": start_seconds,
            "duration_seconds": len(samples) / rate,
        },
    )


def read_audio(
    path: str | Path,
    start_seconds: float = 0.0,
    duration_seconds: float | None = None,
) -> AudioData:
    """读取音频为 float64，保留声道；不自动下混、重采样或归一化。"""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    if start_seconds < 0 or (duration_seconds is not None and duration_seconds <= 0):
        raise AudioValidationError("起点不能为负，时长必须大于 0")
    try:
        with sf.SoundFile(str(source)) as handle:
            rate = int(handle.samplerate)
            channels = int(handle.channels)
            total_frames = len(handle)
            start_frame = int(round(start_seconds * rate))
            if start_frame >= total_frames:
                raise AudioValidationError("起点超出音频时长")
            frame_count = (
                total_frames - start_frame
                if duration_seconds is None
                else int(round(duration_seconds * rate))
            )
            if frame_count <= 0:
                raise AudioValidationError("截取区间短于一个采样帧")
            handle.seek(start_frame)
            samples = handle.read(frames=frame_count, dtype="float64", always_2d=True)
            if samples.size == 0:
                raise AudioValidationError("截取区间没有音频样本")
            info = sf.info(str(source))
        return AudioData(
            samples=samples,
            sample_rate_hz=rate,
            sample_format="float64",
            encoding=info.subtype or "unknown",
            source_format=source.suffix.lower().lstrip("."),
            metadata={
                "decoder": "soundfile/libsndfile",
                "container": info.format,
                "original_subtype": info.subtype,
                "original_channels": channels,
                "original_frames": total_frames,
                "start_seconds": start_seconds,
                "duration_seconds": len(samples) / rate,
            },
        )
    except AudioValidationError:
        raise
    except (sf.LibsndfileError, RuntimeError, OSError, ValueError) as primary_error:
        if find_executable("ffmpeg") is None or find_executable("ffprobe") is None:
            raise AudioDecodeError(
                f"soundfile 解码失败，且 FFmpeg/ffprobe 不可用：{primary_error}"
            ) from primary_error
        try:
            return _read_with_ffmpeg(source, start_seconds, duration_seconds)
        except Exception as fallback_error:
            raise AudioDecodeError(
                f"soundfile 与 FFmpeg 均无法解码：{fallback_error}"
            ) from fallback_error


def write_audio(
    path: str | Path,
    audio: AudioData,
    encoding: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """将 AudioData 写入 soundfile 支持的容器；不自动增益或重采样。"""
    output = Path(path)
    if output.exists() and not overwrite:
        raise FileExistsError(f"输出已存在：{output}")
    if output.suffix.lower() not in 默认编码:
        raise AudioUnsupportedError(
            f"当前写入层仅支持 {sorted(默认编码)}；MP3/M4A/AAC 编码将在转换层通过 FFmpeg 实现"
        )
    container, default_subtype = 默认编码[output.suffix.lower()]
    subtype = (encoding or default_subtype).upper()
    if not sf.check_format(container, subtype):
        raise AudioUnsupportedError(f"{container} 不支持编码 {subtype}")

    samples = audio.samples
    if subtype.startswith("PCM") and samples.dtype.kind == "f":
        peak = float(np.max(np.abs(samples)))
        if peak > 1.0:
            raise AudioValidationError(
                "PCM 输出要求样本位于 [-1, 1]；写入层不会自动限幅或归一化"
            )
    if samples.dtype.kind in ("i", "u") and subtype.startswith("PCM"):
        bits = int(subtype.split("_")[-1])
        source_bits = samples.dtype.itemsize * 8
        if source_bits != bits:
            raise AudioValidationError(
                "整数样本写入时必须显式匹配位深；请先转换为 float64 或匹配目标 PCM 位深"
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        sf.write(
            str(output), samples, audio.sample_rate_hz,
            format=container, subtype=subtype,
        )
        info = sf.info(str(output))
    except (sf.LibsndfileError, RuntimeError, OSError, ValueError) as exc:
        raise AudioEncodeError(f"写入音频失败：{exc}") from exc

    return {
        "path": str(output),
        "container": info.format,
        "encoding": info.subtype,
        "sample_rate_hz": int(info.samplerate),
        "channels": int(info.channels),
        "frames": int(info.frames),
        "duration_seconds": float(info.duration),
        "sample_format_in_memory": str(audio.dtype),
    }
