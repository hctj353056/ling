# -*- coding: utf-8 -*-
"""分段切比雪夫多项式拟合与参数模型存取。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from 核心.异常 import AudioIntegrityError, AudioValidationError
from 核心.数据模型 import AudioData

MODEL_VERSION = "chebyshev-audio/0.0.2"


def _mono(audio: AudioData) -> np.ndarray:
    if not isinstance(audio, AudioData):
        raise AudioValidationError("输入必须是 AudioData")
    if audio.channels != 1:
        raise AudioValidationError("分段切比雪夫拟合当前只支持单声道；请显式下混")
    return audio.samples[:, 0].astype(np.float64, copy=False)


def error_metrics(original: np.ndarray, reconstructed: np.ndarray) -> dict[str, float]:
    x = np.asarray(original, dtype=np.float64)
    y = np.asarray(reconstructed, dtype=np.float64)
    if x.shape != y.shape or x.ndim != 1 or not len(x):
        raise AudioValidationError("误差计算要求一维、非空、等长数组")
    error = y - x
    source_rms = float(np.sqrt(np.mean(x * x)))
    residual_rms = float(np.sqrt(np.mean(error * error)))
    return {
        "rmse": residual_rms,
        "relative_rmse": residual_rms / (source_rms + 1e-15),
        "max_abs_error": float(np.max(np.abs(error))),
        "snr_db": float(20 * np.log10((source_rms + 1e-15) / (residual_rms + 1e-15))),
        "source_rms": source_rms,
        "residual_rms": residual_rms,
    }


def fit_piecewise_chebyshev(
    audio: AudioData, segment_seconds: float = 0.001, degree: int = 11
) -> tuple[AudioData, dict[str, Any], dict[str, float]]:
    """按固定时长切段独立拟合；尾段使用自身实际长度和阶数。"""
    x = _mono(audio)
    rate = audio.sample_rate_hz
    if not np.isfinite(segment_seconds) or segment_seconds <= 0:
        raise AudioValidationError("segment_seconds 必须是正有限数值")
    if isinstance(degree, bool) or int(degree) != degree or degree < 0:
        raise AudioValidationError("degree 必须是非负整数")
    segment_frames = int(round(segment_seconds * rate))
    if segment_frames < 1:
        raise AudioValidationError("分段长度不足一个采样帧")

    coefficients: list[float] = []
    sample_offsets = [0]
    coefficient_offsets = [0]
    segment_lengths: list[int] = []
    degrees: list[int] = []
    rebuilt = np.empty_like(x, dtype=np.float64)

    for start in range(0, len(x), segment_frames):
        end = min(len(x), start + segment_frames)
        block = x[start:end]
        local_degree = min(int(degree), len(block) - 1)
        local_x = np.linspace(-1.0, 1.0, len(block), dtype=np.float64)
        basis = np.polynomial.chebyshev.chebvander(local_x, local_degree)
        coeff, *_ = np.linalg.lstsq(basis, block, rcond=None)
        rebuilt[start:end] = basis @ coeff
        coefficients.extend(coeff.tolist())
        segment_lengths.append(len(block))
        degrees.append(local_degree)
        sample_offsets.append(end)
        coefficient_offsets.append(len(coefficients))

    model = {
        "schema_version": MODEL_VERSION,
        "coefficients": np.asarray(coefficients, dtype=np.float64),
        "sample_offsets": np.asarray(sample_offsets, dtype=np.int64),
        "coefficient_offsets": np.asarray(coefficient_offsets, dtype=np.int64),
        "segment_lengths": np.asarray(segment_lengths, dtype=np.int64),
        "degrees": np.asarray(degrees, dtype=np.int64),
        "sample_rate_hz": int(rate),
        "sample_count": int(len(x)),
        "segment_seconds": float(segment_seconds),
        "requested_degree": int(degree),
        "representation": "piecewise_chebyshev_approximation",
        "exact_equivalence": False,
    }
    result = AudioData(
        rebuilt, rate, sample_format="float64", encoding="FLOAT",
        source_format="UDSR-Chebyshev",
        metadata={"model_version": MODEL_VERSION, "segments": len(segment_lengths)},
    )
    return result, model, error_metrics(x, rebuilt)


def reconstruct_piecewise_chebyshev(model: dict[str, Any]) -> np.ndarray:
    if not isinstance(model, dict) or model.get("schema_version") != MODEL_VERSION:
        raise AudioValidationError("不支持的切比雪夫模型版本")
    required = ("coefficients", "sample_offsets", "coefficient_offsets",
                "segment_lengths", "degrees", "sample_count")
    if any(key not in model for key in required):
        raise AudioValidationError("切比雪夫模型缺少必要字段")
    coeffs = np.asarray(model["coefficients"], dtype=np.float64)
    sample_offsets = np.asarray(model["sample_offsets"], dtype=np.int64)
    coeff_offsets = np.asarray(model["coefficient_offsets"], dtype=np.int64)
    lengths = np.asarray(model["segment_lengths"], dtype=np.int64)
    degrees = np.asarray(model["degrees"], dtype=np.int64)
    count = int(model["sample_count"])
    segments = len(lengths)
    if (count <= 0 or segments <= 0 or len(sample_offsets) != segments + 1
            or len(coeff_offsets) != segments + 1 or len(degrees) != segments
            or sample_offsets[0] != 0 or sample_offsets[-1] != count
            or coeff_offsets[0] != 0 or coeff_offsets[-1] != len(coeffs)
            or np.any(np.diff(sample_offsets) <= 0)
            or not np.array_equal(np.diff(sample_offsets), lengths)
            or np.any(degrees < 0)):
        raise AudioIntegrityError("切比雪夫模型的分段索引或长度不一致")
    output = np.empty(count, dtype=np.float64)
    for i in range(segments):
        left, right = int(sample_offsets[i]), int(sample_offsets[i + 1])
        c0, c1 = int(coeff_offsets[i]), int(coeff_offsets[i + 1])
        degree = int(degrees[i])
        if c1 - c0 != degree + 1:
            raise AudioIntegrityError(f"第 {i} 段系数数量与阶数不一致")
        local_x = np.linspace(-1.0, 1.0, right-left, dtype=np.float64)
        output[left:right] = np.polynomial.chebyshev.chebval(local_x, coeffs[c0:c1])
    return output


def save_chebyshev_model(path: str | Path, model: dict[str, Any],
                         source: dict[str, Any] | None = None,
                         overwrite: bool = False) -> dict[str, Any]:
    output = Path(path)
    if output.suffix.lower() != ".npz":
        raise AudioValidationError("切比雪夫参数模型必须使用 .npz")
    if output.exists() and not overwrite:
        raise FileExistsError(f"输出已存在：{output}")
    reconstruct_piecewise_chebyshev(model)  # 写入前先校验内部结构
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        output,
        schema_version=np.asarray(MODEL_VERSION),
        coefficients=model["coefficients"],
        sample_offsets=model["sample_offsets"],
        coefficient_offsets=model["coefficient_offsets"],
        segment_lengths=model["segment_lengths"],
        degrees=model["degrees"],
        sample_rate_hz=np.asarray(model["sample_rate_hz"], dtype=np.int64),
        sample_count=np.asarray(model["sample_count"], dtype=np.int64),
        segment_seconds=np.asarray(model["segment_seconds"], dtype=np.float64),
        requested_degree=np.asarray(model["requested_degree"], dtype=np.int64),
        source_json=np.asarray(json.dumps(source or {}, ensure_ascii=False)),
    )
    return {"path": str(output), "bytes": output.stat().st_size, "schema_version": MODEL_VERSION}


def load_chebyshev_model(path: str | Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        with np.load(Path(path), allow_pickle=False) as data:
            model = {
                "schema_version": str(data["schema_version"].item()),
                "coefficients": data["coefficients"].copy(),
                "sample_offsets": data["sample_offsets"].copy(),
                "coefficient_offsets": data["coefficient_offsets"].copy(),
                "segment_lengths": data["segment_lengths"].copy(),
                "degrees": data["degrees"].copy(),
                "sample_rate_hz": int(data["sample_rate_hz"].item()),
                "sample_count": int(data["sample_count"].item()),
                "segment_seconds": float(data["segment_seconds"].item()),
                "requested_degree": int(data["requested_degree"].item()),
                "representation": "piecewise_chebyshev_approximation",
                "exact_equivalence": False,
            }
            source = json.loads(str(data["source_json"].item()))
        reconstruct_piecewise_chebyshev(model)
        return model, source
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise AudioIntegrityError(f"切比雪夫模型读取或校验失败：{exc}") from exc
