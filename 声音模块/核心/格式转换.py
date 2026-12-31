# -*- coding: utf-8 -*-
"""格式转换接口：显式重采样/声道映射，不自动限幅或恢复有损信息。"""
from __future__ import annotations

import tempfile
from math import gcd
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from 媒体引擎 import (
    ExternalToolError, ExternalToolNotFoundError,
    ExternalToolProcessError, ExternalToolTimeoutError,
    find_executable, run_command,
)

from .数据模型 import AudioData
from .异常 import AudioEncodeError, AudioUnsupportedError, AudioValidationError
from .读写 import probe_audio, read_audio, write_audio

外部编码器 = {".mp3": "libmp3lame", ".m4a": "aac", ".aac": "aac"}
有损编码标记 = ("mp3", "mpeg layer iii", "aac", "vorbis", "opus", "ac3", "eac3", "wma")


def _重采样(samples: np.ndarray, input_rate: int, output_rate: int) -> np.ndarray:
    if input_rate <= 0 or output_rate <= 0:
        raise AudioValidationError("输入和目标采样率必须大于 0")
    if input_rate == output_rate:
        return np.array(samples, dtype=np.float64, copy=True)
    divisor = gcd(input_rate, output_rate)
    return resample_poly(
        np.asarray(samples, dtype=np.float64),
        output_rate // divisor,
        input_rate // divisor,
        axis=0,
    ).astype(np.float64, copy=False)


def _声道映射(samples: np.ndarray, target_channels: int) -> tuple[np.ndarray, str]:
    source_channels = samples.shape[1]
    if target_channels <= 0:
        raise AudioValidationError("目标声道数必须大于 0")
    if target_channels == source_channels:
        return samples, "preserved"
    if source_channels == 1 and target_channels > 1:
        return np.repeat(samples, target_channels, axis=1), "mono_duplicate"
    if target_channels == 1 and source_channels > 1:
        return samples.mean(axis=1, keepdims=True, dtype=np.float64), "average_downmix"
    raise AudioUnsupportedError(
        "当前只支持保留声道、单声道复制到多声道或多声道平均下混；"
        "任意多声道布局重映射需要显式混音矩阵"
    )



def resample_audio_samples(
    samples: np.ndarray, input_rate: int, output_rate: int
) -> np.ndarray:
    """使用 polyphase FIR 重采样；返回 float64，不执行归一化或限幅。"""
    return _重采样(samples, input_rate, output_rate)


def map_audio_channels(
    samples: np.ndarray, target_channels: int
) -> tuple[np.ndarray, str]:
    """显式映射声道：保留、单声道复制或多声道平均下混。"""
    return _声道映射(samples, target_channels)


def _lossy_status(codec: str | None) -> str:
    value = (codec or "").lower()
    if any(token in value for token in 有损编码标记):
        return "lossy"
    if value.startswith("pcm") or value in ("flac", "alac", "wavpack"):
        return "lossless"
    return "unknown"


def _write_lossy_ffmpeg(
    output: Path, audio: AudioData, encoder: str, bitrate: str, overwrite: bool
) -> dict[str, Any]:
    if find_executable("ffmpeg") is None:
        raise AudioUnsupportedError("输出该格式需要 FFmpeg，但当前环境不可用")
    peak = float(np.max(np.abs(audio.samples)))
    if peak > 1.0:
        raise AudioValidationError(
            "有损编码输入超出 [-1, 1]；转换器不会自动限幅或归一化"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fsg-audio-convert-") as directory:
        intermediate = Path(directory) / "intermediate.wav"
        sf.write(
            str(intermediate), audio.samples, audio.sample_rate_hz,
            format="WAV", subtype="FLOAT",
        )
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-y" if overwrite else "-n",
            "-i", str(intermediate), "-map", "0:a:0",
            "-c:a", encoder, "-b:a", bitrate, str(output),
        ]
        try:
            run_command(command, timeout=180)
        except ExternalToolNotFoundError as exc:
            raise AudioUnsupportedError("未找到 FFmpeg") from exc
        except ExternalToolProcessError as exc:
            raise AudioEncodeError(str(exc) or "FFmpeg 编码失败") from exc
        except ExternalToolTimeoutError as exc:
            raise AudioEncodeError("FFmpeg 编码超时") from exc
        except ExternalToolError as exc:
            raise AudioEncodeError(f"FFmpeg 编码失败：{exc}") from exc
    return probe_audio(output)


def convert_audio(
    input_path: str | Path,
    output_path: str | Path,
    sample_rate_hz: int | None = None,
    channels: int | None = None,
    encoding: str | None = None,
    bitrate: str = "192k",
    overwrite: bool = False,
) -> dict[str, Any]:
    """转换音频；采样率和声道变更均显式执行，返回实际输出参数。"""
    source, output = Path(input_path), Path(output_path)
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.resolve() == output.resolve():
        raise AudioValidationError("输入与输出不能是同一个文件")
    if output.exists() and not overwrite:
        raise FileExistsError(f"输出已存在：{output}")

    input_info = probe_audio(source)
    audio = read_audio(source)
    original_rate = audio.sample_rate_hz
    target_rate = original_rate if sample_rate_hz is None else int(sample_rate_hz)
    if target_rate <= 0:
        raise AudioValidationError("目标采样率必须大于 0")
    samples = audio.samples
    if target_rate != original_rate:
        samples = resample_audio_samples(samples, original_rate, target_rate)
    channel_action = "preserved"
    if channels is not None:
        samples, channel_action = map_audio_channels(samples, int(channels))

    converted = AudioData(
        samples=samples,
        sample_rate_hz=target_rate,
        sample_format="float64",
        encoding="FLOAT",
        source_format=audio.source_format,
        metadata={
            **dict(audio.metadata),
            "conversion_source": source.name,
            "resampled": target_rate != original_rate,
            "channel_mapping": channel_action,
        },
    )

    output_suffix = output.suffix.lower()
    if output_suffix in 外部编码器:
        target_codec = 外部编码器[output_suffix]
        if encoding is not None and encoding.lower() != target_codec:
            raise AudioValidationError(
                f"{output_suffix} 使用编码器 {target_codec}，不接受 {encoding}"
            )
        output_info = _write_lossy_ffmpeg(
            output, converted, target_codec, bitrate, overwrite
        )
        writer = "FFmpeg"
    else:
        selected_encoding = encoding
        if selected_encoding is None:
            # 若输入样本编码可被目标容器原样承载，则优先保留位深/浮点类型。
            candidate = str(audio.encoding).upper()
            container = {
                ".wav": "WAV", ".flac": "FLAC", ".ogg": "OGG",
                ".aiff": "AIFF", ".aif": "AIFF",
            }.get(output_suffix)
            if container and sf.check_format(container, candidate):
                selected_encoding = candidate
        output_info = write_audio(
            output, converted, encoding=selected_encoding, overwrite=overwrite
        )
        writer = "soundfile/libsndfile"

    input_codec = str(
        audio.metadata.get("codec")
        or audio.metadata.get("original_subtype")
        or audio.encoding
    )
    output_codec = str(
        output_info.get("encoding")
        or output_info.get("codec")
        or encoding
        or output_info.get("container")
    )
    return {
        "input": str(source),
        "output": str(output),
        "input_info": input_info,
        "output_info": output_info,
        "writer": writer,
        "input_lossy_status": _lossy_status(input_codec),
        "output_lossy_status": (
            "lossy" if output_suffix in 外部编码器
            else _lossy_status(output_codec)
        ),
        "resampled": target_rate != original_rate,
        "input_sample_rate_hz": original_rate,
        "output_sample_rate_hz": target_rate,
        "channel_mapping": channel_action,
        "input_channels": audio.channels,
        "output_channels": converted.channels,
        "automatic_gain_or_clipping": False,
        "information_boundary": "有损输入转换只保存其解码结果，不恢复编码前已丢失的信息。",
    }
