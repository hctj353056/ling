# -*- coding: utf-8 -*-
"""FSGSound 时间轴混音与 WAV 输出。"""
from __future__ import annotations

from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Mapping

import numpy as np

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError
from 核心.格式转换 import map_audio_channels, resample_audio_samples
from 核心.读写 import write_audio

from .描述 import TimelinePlan, compile_timeline, parse_fsg
from .资源 import load_fsg_assets


def _ceil_sample_index(seconds: Decimal, sample_rate_hz: int) -> int:
    return int(
        (seconds * sample_rate_hz).to_integral_value(rounding=ROUND_CEILING)
    )


def _resolve_output_format(
    assets: Mapping[int, AudioData],
    sample_rate_hz: int | None,
    channels: int | None,
) -> tuple[int, int]:
    source_rates = {audio.sample_rate_hz for audio in assets.values()}
    source_channels = {audio.channels for audio in assets.values()}

    if sample_rate_hz is None:
        if len(source_rates) != 1:
            raise AudioValidationError(
                "素材采样率不一致；请显式指定输出 sample_rate_hz"
            )
        output_rate = next(iter(source_rates))
    else:
        if (
            isinstance(sample_rate_hz, bool)
            or not isinstance(sample_rate_hz, (int, np.integer))
            or sample_rate_hz <= 0
        ):
            raise AudioValidationError("输出采样率必须是正整数")
        output_rate = int(sample_rate_hz)

    if channels is None:
        if len(source_channels) != 1:
            raise AudioValidationError(
                "素材声道数不一致；请显式指定输出 channels"
            )
        output_channels = next(iter(source_channels))
    else:
        if (
            isinstance(channels, bool)
            or not isinstance(channels, (int, np.integer))
            or channels <= 0
        ):
            raise AudioValidationError("输出声道数必须是正整数")
        output_channels = int(channels)

    return output_rate, output_channels


def mix_timeline(
    plan: TimelinePlan,
    assets: Mapping[int, AudioData],
    *,
    sample_rate_hz: int | None = None,
    channels: int | None = None,
) -> AudioData:
    """按时间轴执行 float64 线性混音；格式转换仅在调用方显式指定时执行。"""
    if not isinstance(plan, TimelinePlan):
        raise TypeError("plan 必须是 TimelinePlan")
    if not isinstance(assets, Mapping) or not assets:
        raise AudioValidationError("混音至少需要一个已加载的音频素材")

    for asset_id, audio in assets.items():
        if isinstance(asset_id, bool) or not isinstance(asset_id, int) or asset_id < 0:
            raise AudioValidationError("素材映射键必须是非负整数")
        if not isinstance(audio, AudioData):
            raise AudioValidationError(f"素材 {asset_id} 不是 AudioData")

    output_rate, output_channels = _resolve_output_format(
        assets, sample_rate_hz, channels
    )
    total_frames = _ceil_sample_index(plan.duration, output_rate)
    if total_frames <= 0:
        raise AudioValidationError("成品时长映射后没有有效采样帧")

    prepared: dict[int, np.ndarray] = {}
    mapping_actions: dict[int, str] = {}
    for asset_id, audio in assets.items():
        samples = audio.samples.astype(np.float64, copy=False)
        if audio.sample_rate_hz != output_rate:
            samples = resample_audio_samples(
                samples, audio.sample_rate_hz, output_rate
            )
        samples, channel_action = map_audio_channels(samples, output_channels)
        prepared[asset_id] = samples
        mapping_actions[asset_id] = channel_action

    mixed = np.zeros((total_frames, output_channels), dtype=np.float64)
    for event in plan.events:
        audio = assets.get(event.asset_id)
        if audio is None:
            raise AudioValidationError(f"时间轴引用了未加载的素材 {event.asset_id}")
        if audio.sample_rate_hz != event.source_sample_rate_hz:
            raise AudioValidationError(
                f"素材 {event.asset_id} 的采样率与时间轴事件记录不一致"
            )
        if event.source_start_frame < 0 or event.source_end_frame > audio.frames:
            raise AudioValidationError(
                f"素材 {event.asset_id} 的源采样区间越界"
            )
        if event.source_end_frame <= event.source_start_frame:
            raise AudioValidationError(
                f"素材 {event.asset_id} 的源采样区间为空"
            )
        if event.start < 0 or event.end <= event.start:
            raise AudioValidationError("时间轴事件的成品时间区间无效")

        source_start_time = (
            Decimal(event.source_start_frame)
            / Decimal(event.source_sample_rate_hz)
        )
        source_end_time = (
            Decimal(event.source_end_frame)
            / Decimal(event.source_sample_rate_hz)
        )
        source_start = _ceil_sample_index(source_start_time, output_rate)
        source_end = _ceil_sample_index(source_end_time, output_rate)
        source = prepared[event.asset_id]
        if source_start < 0 or source_end > source.shape[0]:
            raise AudioValidationError(
                f"素材 {event.asset_id} 重采样后的取样区间越界"
            )
        source_count = source_end - source_start
        if source_count <= 0:
            raise AudioValidationError(
                f"素材 {event.asset_id} 的片段短于目标采样网格"
            )

        destination_start = _ceil_sample_index(event.start, output_rate)
        if destination_start >= total_frames:
            continue
        count = min(source_count, total_frames - destination_start)
        if count <= 0:
            continue

        mixed[destination_start:destination_start + count] += (
            source[source_start:source_start + count] * float(event.gain)
        )

    return AudioData(
        samples=mixed,
        sample_rate_hz=output_rate,
        sample_format="float64",
        encoding="FLOAT",
        source_format=None,
        metadata={
            "renderer": "FSGSound",
            "mixing": "float64_linear_sum",
            "normalization": "none",
            "limiter": "none",
            "asset_ids": sorted(assets),
            "event_count": len(plan.events),
            "source_sample_rates_hz": sorted(
                {audio.sample_rate_hz for audio in assets.values()}
            ),
            "output_sample_rate_hz": output_rate,
            "output_channels": output_channels,
            "channel_mapping": mapping_actions,
            "resampling": any(
                audio.sample_rate_hz != output_rate for audio in assets.values()
            ),
            "timeline_duration_seconds": str(plan.duration),
        },
    )


def render_timeline(
    plan: TimelinePlan,
    assets: Mapping[int, AudioData],
    output_path: str | Path,
    *,
    encoding: str = "PCM_16",
    sample_rate_hz: int | None = None,
    channels: int | None = None,
    overwrite: bool = False,
) -> dict:
    """执行时间轴混音并写出 WAV；格式转换必须显式指定。"""
    if not isinstance(encoding, str) or not encoding.strip():
        raise AudioValidationError("encoding 必须是非空编码名称")
    if not isinstance(overwrite, bool):
        raise TypeError("overwrite 必须是 bool")
    mixed = mix_timeline(
        plan, assets, sample_rate_hz=sample_rate_hz, channels=channels
    )
    written = write_audio(
        output_path, mixed, encoding=encoding, overwrite=overwrite
    )
    peak = float(np.max(np.abs(mixed.samples))) if mixed.samples.size else 0.0
    return {
        **written,
        "peak_amplitude": peak,
        "mixing": "float64_linear_sum",
        "normalization": "none",
        "limiter": "none",
        "event_count": len(plan.events),
        "resampling": mixed.metadata["resampling"],
        "channel_mapping": dict(mixed.metadata["channel_mapping"]),
    }


def render_fsg(
    xml_text: str,
    description_path: str | Path,
    output_path: str | Path,
    *,
    encoding: str = "PCM_16",
    sample_rate_hz: int | None = None,
    channels: int | None = None,
    overwrite: bool = False,
) -> dict:
    """从 FSGSound 描述文本加载素材、编译时间轴、混音并写出 WAV。"""
    description = parse_fsg(xml_text)
    assets = load_fsg_assets(description, description_path)
    plan = compile_timeline(description, assets)
    result = render_timeline(
        plan, assets, output_path,
        encoding=encoding, sample_rate_hz=sample_rate_hz,
        channels=channels, overwrite=overwrite,
    )
    return {
        "operation": "render-fsg",
        "description": str(description_path),
        "event_count": len(plan.events),
        "duration_seconds": str(plan.duration),
        "output": result,
    }
