# -*- coding: utf-8 -*-
"""FSGSound 时间轴混音与 WAV 输出。"""
from __future__ import annotations

from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Mapping

import numpy as np

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError
from 核心.读写 import write_audio

from .描述 import TimelinePlan, compile_timeline, parse_fsg
from .资源 import load_fsg_assets


def _ceil_sample_index(seconds: Decimal, sample_rate_hz: int) -> int:
    return int(
        (seconds * sample_rate_hz).to_integral_value(rounding=ROUND_CEILING)
    )


def mix_timeline(
    plan: TimelinePlan,
    assets: Mapping[int, AudioData],
) -> AudioData:
    """按时间轴执行 float64 线性混音；不重采样、不映射声道、不限幅。"""
    if not isinstance(plan, TimelinePlan):
        raise TypeError("plan 必须是 TimelinePlan")
    if not isinstance(assets, Mapping) or not assets:
        raise AudioValidationError("混音至少需要一个已加载的音频素材")

    for asset_id, audio in assets.items():
        if isinstance(asset_id, bool) or not isinstance(asset_id, int) or asset_id < 0:
            raise AudioValidationError("素材映射键必须是非负整数")
        if not isinstance(audio, AudioData):
            raise AudioValidationError(f"素材 {asset_id} 不是 AudioData")

    sample_rates = {audio.sample_rate_hz for audio in assets.values()}
    channel_counts = {audio.channels for audio in assets.values()}
    if len(sample_rates) != 1:
        raise AudioValidationError(
            "第一版 FSGSound 混音要求所有素材采样率一致；不会隐式重采样"
        )
    if len(channel_counts) != 1:
        raise AudioValidationError(
            "第一版 FSGSound 混音要求所有素材声道数一致；不会隐式映射声道"
        )

    sample_rate_hz = next(iter(sample_rates))
    channels = next(iter(channel_counts))
    total_frames = _ceil_sample_index(plan.duration, sample_rate_hz)
    if total_frames <= 0:
        raise AudioValidationError("成品时长映射后没有有效采样帧")

    mixed = np.zeros((total_frames, channels), dtype=np.float64)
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

        destination_start = _ceil_sample_index(event.start, sample_rate_hz)
        destination_end = min(
            total_frames, _ceil_sample_index(event.end, sample_rate_hz)
        )
        count = destination_end - destination_start
        source_count = event.source_end_frame - event.source_start_frame
        if count <= 0:
            continue
        if count > source_count:
            raise AudioValidationError(
                f"素材 {event.asset_id} 的事件长度超过源片段采样数"
            )

        source = audio.samples[
            event.source_start_frame:event.source_start_frame + count
        ].astype(np.float64, copy=False)
        mixed[destination_start:destination_end] += source * float(event.gain)

    return AudioData(
        samples=mixed,
        sample_rate_hz=sample_rate_hz,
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
            "timeline_duration_seconds": str(plan.duration),
        },
    )


def render_timeline(
    plan: TimelinePlan,
    assets: Mapping[int, AudioData],
    output_path: str | Path,
    *,
    encoding: str = "PCM_16",
    overwrite: bool = False,
) -> dict:
    """执行时间轴混音并写出 WAV；默认不覆盖已有文件。"""
    if not isinstance(encoding, str) or not encoding.strip():
        raise AudioValidationError("encoding 必须是非空编码名称")
    if not isinstance(overwrite, bool):
        raise TypeError("overwrite 必须是 bool")
    mixed = mix_timeline(plan, assets)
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
    }


def render_fsg(
    xml_text: str,
    description_path: str | Path,
    output_path: str | Path,
    *,
    encoding: str = "PCM_16",
    overwrite: bool = False,
) -> dict:
    """从 FSGSound 描述文本加载素材、编译时间轴、混音并写出 WAV。"""
    description = parse_fsg(xml_text)
    assets = load_fsg_assets(description, description_path)
    plan = compile_timeline(description, assets)
    result = render_timeline(
        plan, assets, output_path, encoding=encoding, overwrite=overwrite
    )
    return {
        "operation": "render-fsg",
        "description": str(description_path),
        "event_count": len(plan.events),
        "duration_seconds": str(plan.duration),
        "output": result,
    }
