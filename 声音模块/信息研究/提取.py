# -*- coding: utf-8 -*-
"""按瞬态候选时间截取 WAV，并生成可审计索引。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from 核心.异常 import AudioValidationError
from 核心.数据模型 import AudioData
from 核心.读写 import write_audio
from 核心.序列化 import save_json
from UDSR.单位模型 import save_element
from UDSR.拟合 import fit_element


def extract_transient_clips(
    audio: AudioData,
    detection_report: dict[str, Any],
    before_seconds: float = 0.03,
    after_seconds: float = 0.4,
) -> list[dict[str, Any]]:
    """根据检测事件提取片段；不写文件、不修改原始 AudioData。"""
    if not isinstance(audio, AudioData) or audio.channels != 1:
        raise AudioValidationError("瞬态片段提取当前只支持单声道 AudioData")
    if not np.isfinite(before_seconds) or before_seconds < 0:
        raise AudioValidationError("before_seconds 必须是非负有限数值")
    if not np.isfinite(after_seconds) or after_seconds <= 0:
        raise AudioValidationError("after_seconds 必须是正有限数值")
    events = detection_report.get("events")
    if not isinstance(events, list):
        raise AudioValidationError("detection_report.events 必须是数组")

    rate = audio.sample_rate_hz
    frames = audio.frames
    previous_time = None
    clips = []
    for number, event in enumerate(events, 1):
        try:
            onset = float(event["time_seconds"])
            strength = float(event["strength"])
            spectral_flux = float(event["spectral_flux"])
        except (KeyError, TypeError, ValueError) as exc:
            raise AudioValidationError(f"第 {number} 个瞬态事件缺少有效字段") from exc
        if not np.isfinite([onset, strength, spectral_flux]).all() or onset < 0:
            raise AudioValidationError(f"第 {number} 个瞬态事件包含非法数值")
        center = int(round(onset * rate))
        start = max(0, center - int(round(before_seconds * rate)))
        end = min(frames, center + int(round(after_seconds * rate)))
        if start >= frames or end <= start:
            raise AudioValidationError(f"第 {number} 个瞬态事件超出音频范围")
        samples = audio.samples[start:end, :]
        clip = AudioData(
            samples, rate, sample_format=str(samples.dtype), encoding=audio.encoding,
            source_format=audio.source_format,
            metadata={
                "transient_candidate": number,
                "source_start_frame": start,
                "source_end_frame": end,
                "source_start_seconds": start / rate,
                "source_end_seconds": end / rate,
            },
        )
        clips.append({
            "number": number,
            "time_seconds": onset,
            "strength": strength,
            "spectral_flux": spectral_flux,
            "interval_from_previous_seconds": (
                None if previous_time is None else onset - previous_time
            ),
            "start_frame": start,
            "end_frame": end,
            "start_seconds": start / rate,
            "end_seconds": end / rate,
            "audio": clip,
        })
        previous_time = onset
    return clips


def export_transient_clips(
    audio: AudioData,
    detection_report: dict[str, Any],
    output_dir: str | Path,
    *,
    before_seconds: float = 0.03,
    after_seconds: float = 0.4,
    fit_models: bool = False,
    periodic_preview: bool = False,
    encoding: str = "FLOAT",
    overwrite: bool = False,
    source_name: str | None = None,
) -> dict[str, Any]:
    """写出候选片段与索引；拟合失败只记录错误，不丢弃 WAV。"""
    directory = Path(output_dir)
    if directory.exists() and any(directory.iterdir()) and not overwrite:
        raise FileExistsError(f"输出目录已有内容：{directory}；如需覆盖请显式指定 overwrite")
    directory.mkdir(parents=True, exist_ok=True)
    clips = extract_transient_clips(
        audio, detection_report, before_seconds, after_seconds
    )
    records = []
    for clip_record in clips:
        number = clip_record["number"]
        stem = f"瞬态{number:03d}"
        wav_path = directory / f"{stem}.wav"
        written = write_audio(
            wav_path, clip_record["audio"], encoding=encoding, overwrite=overwrite
        )
        record = {
            key: value for key, value in clip_record.items() if key != "audio"
        }
        record.update({
            "clip_id": stem,
            "wav_file": wav_path.name,
            "wav_encoding": written["encoding"],
            "wav_sample_rate_hz": written["sample_rate_hz"],
            "wav_channels": written["channels"],
            "wav_frames": written["frames"],
        })
        if fit_models:
            unit_path = directory / f"{stem}.单位.json"
            try:
                element, candidates = fit_element(
                    clip_record["audio"], element_id=stem,
                    source={
                        "source_file": source_name,
                        "event_time_seconds": clip_record["time_seconds"],
                        "source_interval_seconds": [
                            clip_record["start_seconds"], clip_record["end_seconds"]
                        ],
                        "role": "transient_candidate",
                    },
                )
                save_element(unit_path, element, overwrite=overwrite)
                record.update({
                    "unit_model_file": unit_path.name,
                    "fit_model": element.model_type,
                    "fit_metrics": element.metrics,
                    "candidate_metrics": candidates,
                })
            except Exception as exc:  # 保留 WAV；单个模型失败不终止整批提取
                record["fit_error"] = f"{type(exc).__name__}: {exc}"
        records.append(record)

    preview = None
    period_candidates = detection_report.get("period_candidates") or []
    if periodic_preview and records and period_candidates:
        interval = float(period_candidates[0]["interval_seconds"])
        if not np.isfinite(interval) or interval <= 0:
            raise AudioValidationError("周期候选 interval_seconds 必须是正有限数值")
        chosen = max(clips, key=lambda item: item["strength"])
        total_frames = int(round(4.0 * audio.sample_rate_hz))
        mixed = np.zeros(total_frames, dtype=np.float64)
        step = max(1, int(round(interval * audio.sample_rate_hz)))
        source_clip = chosen["audio"].samples[:, 0]
        for start in range(0, total_frames, step):
            count = min(len(source_clip), total_frames - start)
            mixed[start:start+count] += source_clip[:count]
        peak = float(np.max(np.abs(mixed))) if len(mixed) else 0.0
        gain = min(1.0, 0.9 / peak) if peak > 0 else 1.0
        mixed *= gain
        preview_audio = AudioData(
            mixed, audio.sample_rate_hz, sample_format="float64", encoding="FLOAT",
            source_format="synthetic-periodic-preview",
            metadata={"derived_from_transient_candidate": chosen["number"]},
        )
        preview_path = directory / "周期候选试听.wav"
        preview_write = write_audio(
            preview_path, preview_audio, encoding="FLOAT", overwrite=overwrite
        )
        preview = {
            "file": preview_path.name,
            "chosen_clip_id": f"瞬态{chosen['number']:03d}",
            "interval_seconds": interval,
            "candidate_bpm": 60.0 / interval,
            "duration_seconds": 4.0,
            "peak_before_gain": peak,
            "applied_gain": gain,
            "warning": "这是按估计周期重复候选片段的试听实验，不代表真实节拍已被确认。",
            "wav_encoding": preview_write["encoding"],
        }

    index = {
        "source_file": source_name,
        "sample_rate_hz": audio.sample_rate_hz,
        "source_channels": audio.channels,
        "before_seconds": before_seconds,
        "after_seconds": after_seconds,
        "encoding": encoding,
        "detector": detection_report.get("method"),
        "candidate_count": len(records),
        "clips": records,
        "periodic_preview": preview,
        "reuse_boundary": "WAV 是输入片段；单位 JSON 是有损参数近似；周期试听只是候选间隔试验。",
    }
    index_path = directory / "索引.json"
    save_json(index_path, index, overwrite=overwrite)
    return {"output_dir": str(directory), "index_file": index_path.name,
            "candidate_count": len(records), "periodic_preview": preview}
