# -*- coding: utf-8 -*-
"""分段切比雪夫拟合、连续性约束、模型存取与误差分析。"""
from __future__ import annotations

import json
import os
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import bmat, block_diag, lil_matrix
from scipy.sparse.linalg import MatrixRankWarning, spsolve

from 核心.异常 import AudioIntegrityError, AudioValidationError
from 核心.数据模型 import AudioData

MODEL_VERSION = "chebyshev-audio/0.0.3"
SUPPORTED_MODEL_VERSIONS = {"chebyshev-audio/0.0.2", MODEL_VERSION}
CONTINUITY_TYPES = {"independent", "C0", "C1"}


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


def _coordinate_grid(length: int, mapping: str) -> np.ndarray:
    if mapping == "cell-centered":
        return 2.0 * (np.arange(length, dtype=np.float64) + 0.5) / length - 1.0
    if mapping == "endpoint-inclusive":
        return np.linspace(-1.0, 1.0, length, dtype=np.float64)
    raise AudioValidationError(f"未知切比雪夫坐标映射：{mapping}")


def _segment_duration(length: int, sample_rate: int, mapping: str) -> float:
    if mapping == "cell-centered":
        return length / sample_rate
    if mapping == "endpoint-inclusive":
        return max(length - 1, 1) / sample_rate
    raise AudioValidationError(f"未知切比雪夫坐标映射：{mapping}")


def _solve_constrained(
    designs: list[np.ndarray],
    blocks: list[np.ndarray],
    lengths: list[int],
    sample_rate: int,
    continuity: str,
) -> tuple[list[np.ndarray], int, float]:
    """稀疏 KKT 约束最小二乘；所有分段系数在同一系统中联合求解。"""
    degrees = [design.shape[1] - 1 for design in designs]
    variable_offsets = np.cumsum([0] + [degree + 1 for degree in degrees])
    variable_count = int(variable_offsets[-1])
    gram_blocks = [design.T @ design for design in designs]
    rhs = np.concatenate([
        design.T @ block for design, block in zip(designs, blocks)
    ])
    gram = block_diag(gram_blocks, format="csc")

    constraints_per_boundary = 1 if continuity == "C0" else 2
    constraint_count = max(0, len(designs) - 1) * constraints_per_boundary
    if constraint_count == 0:
        coeffs = np.linalg.lstsq(designs[0], blocks[0], rcond=None)[0]
        return [coeffs], 0, 0.0

    constraint = lil_matrix((constraint_count, variable_count), dtype=np.float64)
    row = 0
    durations = [length / sample_rate for length in lengths]
    for index in range(len(designs) - 1):
        left_start = int(variable_offsets[index])
        right_start = int(variable_offsets[index + 1])
        left_degree = degrees[index]
        right_degree = degrees[index + 1]

        # C0: P_i(1) - P_(i+1)(-1) = 0.
        for k in range(left_degree + 1):
            constraint[row, left_start + k] = 1.0  # T_k(1)
        for k in range(right_degree + 1):
            constraint[row, right_start + k] = -((-1.0) ** k)  # -T_k(-1)
        row += 1

        if continuity == "C1":
            # C1: P_i'(1)/h_i - P_(i+1)'(-1)/h_(i+1) = 0.
            for k in range(1, left_degree + 1):
                constraint[row, left_start + k] = (k * k) / durations[index]
            for k in range(1, right_degree + 1):
                endpoint_derivative = ((-1.0) ** (k - 1)) * (k * k)
                constraint[row, right_start + k] = -endpoint_derivative / durations[index + 1]
            row += 1

    constraint = constraint.tocsc()
    kkt = bmat(
        [[gram, constraint.T],
         [constraint, None]],
        format="csc",
    )
    target = np.concatenate([rhs, np.zeros(constraint_count, dtype=np.float64)])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", MatrixRankWarning)
            solution = spsolve(kkt, target)
    except (MatrixRankWarning, RuntimeError, ValueError) as exc:
        raise AudioValidationError(f"{continuity} 稀疏约束求解失败：{exc}") from exc
    if not np.isfinite(solution).all():
        raise AudioValidationError(f"{continuity} 稀疏约束求解产生非有限系数")
    coefficients = solution[:variable_count]
    constraint_residual = constraint @ coefficients
    max_constraint_residual = float(
        np.max(np.abs(constraint_residual)) if len(constraint_residual) else 0.0
    )
    result = [
        coefficients[variable_offsets[i]:variable_offsets[i+1]]
        for i in range(len(designs))
    ]
    return result, constraint_count, max_constraint_residual


def continuity_errors(model: dict[str, Any]) -> dict[str, Any]:
    """计算每个分段连接点的函数值与实际时间导数跳变。"""
    if not isinstance(model, dict):
        raise AudioValidationError("model 必须是对象")
    coefficients = np.asarray(model["coefficients"], dtype=np.float64)
    coefficient_offsets = np.asarray(model["coefficient_offsets"], dtype=np.int64)
    lengths = np.asarray(model["segment_lengths"], dtype=np.int64)
    rate = int(model["sample_rate_hz"])
    mapping = model.get(
        "coordinate_mapping",
        "endpoint-inclusive" if model.get("schema_version") == "chebyshev-audio/0.0.2"
        else "cell-centered",
    )
    values, derivatives = [], []
    for index in range(len(lengths) - 1):
        left = coefficients[coefficient_offsets[index]:coefficient_offsets[index+1]]
        right = coefficients[coefficient_offsets[index+1]:coefficient_offsets[index+2]]
        left_value = float(np.polynomial.chebyshev.chebval(1.0, left))
        right_value = float(np.polynomial.chebyshev.chebval(-1.0, right))
        h_left = _segment_duration(int(lengths[index]), rate, mapping)
        h_right = _segment_duration(int(lengths[index+1]), rate, mapping)
        left_derivative = np.polynomial.chebyshev.chebder(left)
        right_derivative = np.polynomial.chebyshev.chebder(right)
        left_slope = float(np.polynomial.chebyshev.chebval(1.0, left_derivative)) * 2.0 / h_left
        right_slope = float(np.polynomial.chebyshev.chebval(-1.0, right_derivative)) * 2.0 / h_right
        values.append(left_value - right_value)
        derivatives.append(left_slope - right_slope)
    return {
        "value_jumps": values,
        "derivative_jumps_per_second": derivatives,
        "max_abs_value_jump": max((abs(v) for v in values), default=0.0),
        "max_abs_derivative_jump_per_second": max((abs(v) for v in derivatives), default=0.0),
    }


def fit_piecewise_chebyshev(
    audio: AudioData,
    segment_seconds: float = 0.001,
    degree: int = 11,
    continuity: str = "independent",
) -> tuple[AudioData, dict[str, Any], dict[str, Any]]:
    """Independent/C0/C1 三种分段切比雪夫拟合。

    新版使用 cell-centered 坐标，使各段时间域在半采样边界相接；
    旧版 0.0.2 模型仍使用 endpoint-inclusive 坐标重建。
    """
    started = time.perf_counter()
    x = _mono(audio)
    rate = audio.sample_rate_hz
    if not np.isfinite(segment_seconds) or segment_seconds <= 0:
        raise AudioValidationError("segment_seconds 必须是正有限数值")
    if isinstance(degree, bool) or int(degree) != degree or degree < 0:
        raise AudioValidationError("degree 必须是非负整数")
    if continuity not in CONTINUITY_TYPES:
        raise AudioValidationError(f"continuity 必须是 {sorted(CONTINUITY_TYPES)}")
    segment_frames = int(round(segment_seconds * rate))
    if segment_frames < 1:
        raise AudioValidationError("分段长度不足一个采样帧")
    if continuity == "C1" and degree < 1 and len(x) > segment_frames:
        raise AudioValidationError("多分段 C1 模式要求多项式阶数至少为 1")

    blocks, designs, lengths = [], [], []
    for start in range(0, len(x), segment_frames):
        end = min(len(x), start + segment_frames)
        block = x[start:end]
        local_degree = min(int(degree), len(block) - 1)
        if continuity == "C1" and len(block) < 2:
            raise AudioValidationError("C1 模式的每段至少需要两个样本")
        grid = _coordinate_grid(len(block), "cell-centered")
        designs.append(np.polynomial.chebyshev.chebvander(grid, local_degree))
        blocks.append(block)
        lengths.append(len(block))

    if continuity == "independent":
        coefficients_by_segment = [
            np.linalg.lstsq(design, block, rcond=None)[0]
            for design, block in zip(designs, blocks)
        ]
        constraint_count = 0
        max_constraint_residual = 0.0
    else:
        coefficients_by_segment, constraint_count, max_constraint_residual = _solve_constrained(
            designs, blocks, lengths, rate, continuity
        )

    coefficients: list[float] = []
    sample_offsets = [0]
    coefficient_offsets = [0]
    degrees: list[int] = []
    rebuilt = np.empty_like(x, dtype=np.float64)
    sample_cursor = 0
    for block, design, coeff in zip(blocks, designs, coefficients_by_segment):
        end = sample_cursor + len(block)
        rebuilt[sample_cursor:end] = design @ coeff
        coefficients.extend(coeff.tolist())
        degrees.append(len(coeff) - 1)
        sample_offsets.append(end)
        coefficient_offsets.append(len(coefficients))
        sample_cursor = end

    model = {
        "schema_version": MODEL_VERSION,
        "coordinate_mapping": "cell-centered",
        "continuity": continuity,
        "coefficients": np.asarray(coefficients, dtype=np.float64),
        "sample_offsets": np.asarray(sample_offsets, dtype=np.int64),
        "coefficient_offsets": np.asarray(coefficient_offsets, dtype=np.int64),
        "segment_lengths": np.asarray(lengths, dtype=np.int64),
        "degrees": np.asarray(degrees, dtype=np.int64),
        "sample_rate_hz": int(rate),
        "sample_count": int(len(x)),
        "segment_seconds": float(segment_seconds),
        "requested_degree": int(degree),
        "constraint_count": int(constraint_count),
        "constraint_rank": int(constraint_count),
        "max_constraint_residual": float(max_constraint_residual),
        "coefficient_count": int(len(coefficients)),
        "effective_parameter_count": int(len(coefficients) - constraint_count),
        "fit_seconds": float(time.perf_counter() - started),
        "representation": "piecewise_chebyshev_approximation",
        "exact_equivalence": False,
    }
    jumps = continuity_errors(model)
    reconstruction_started = time.perf_counter()
    reconstructed_check = reconstruct_piecewise_chebyshev(model)
    reconstruction_seconds = time.perf_counter() - reconstruction_started
    if not np.allclose(reconstructed_check, rebuilt, rtol=1e-10, atol=1e-10):
        raise AudioIntegrityError("模型回读重建与拟合输出不一致")
    metrics = {
        **error_metrics(x, rebuilt),
        "continuity": continuity,
        "max_abs_value_jump": jumps["max_abs_value_jump"],
        "max_abs_derivative_jump_per_second": jumps["max_abs_derivative_jump_per_second"],
        "coefficient_count": len(coefficients),
        "constraint_count": constraint_count,
        "constraint_rank": constraint_count,
        "max_constraint_residual": max_constraint_residual,
        "effective_parameter_count": len(coefficients) - constraint_count,
        "fit_seconds": model["fit_seconds"],
        "reconstruction_seconds": reconstruction_seconds,
    }
    result = AudioData(
        rebuilt, rate, sample_format="float64", encoding="FLOAT",
        source_format="UDSR-Chebyshev",
        metadata={"model_version": MODEL_VERSION, "segments": len(lengths),
                  "continuity": continuity},
    )
    return result, model, metrics


def reconstruct_piecewise_chebyshev(model: dict[str, Any]) -> np.ndarray:
    if not isinstance(model, dict) or model.get("schema_version") not in SUPPORTED_MODEL_VERSIONS:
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
    mapping = model.get(
        "coordinate_mapping",
        "endpoint-inclusive" if model.get("schema_version") == "chebyshev-audio/0.0.2"
        else "cell-centered",
    )
    if (count <= 0 or segments <= 0 or len(sample_offsets) != segments + 1
            or len(coeff_offsets) != segments + 1 or len(degrees) != segments
            or sample_offsets[0] != 0 or sample_offsets[-1] != count
            or coeff_offsets[0] != 0 or coeff_offsets[-1] != len(coeffs)
            or np.any(np.diff(sample_offsets) <= 0)
            or not np.array_equal(np.diff(sample_offsets), lengths)
            or np.any(degrees < 0) or not np.isfinite(coeffs).all()):
        raise AudioIntegrityError("切比雪夫模型的分段索引、系数或长度不一致")
    output = np.empty(count, dtype=np.float64)
    for i in range(segments):
        left, right = int(sample_offsets[i]), int(sample_offsets[i + 1])
        c0, c1 = int(coeff_offsets[i]), int(coeff_offsets[i + 1])
        degree_i = int(degrees[i])
        if c1 - c0 != degree_i + 1:
            raise AudioIntegrityError(f"第 {i} 段系数数量与阶数不一致")
        local_x = _coordinate_grid(right-left, mapping)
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
    reconstruct_piecewise_chebyshev(model)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_path = tempfile.mkstemp(prefix=output.name+".", suffix=".npz", dir=str(output.parent))
    os.close(fd)
    try:
        np.savez_compressed(
            temporary_path,
            schema_version=np.asarray(model["schema_version"]),
            coordinate_mapping=np.asarray(model.get("coordinate_mapping", "endpoint-inclusive")),
            continuity=np.asarray(model.get("continuity", "independent")),
            coefficients=model["coefficients"],
            sample_offsets=model["sample_offsets"],
            coefficient_offsets=model["coefficient_offsets"],
            segment_lengths=model["segment_lengths"],
            degrees=model["degrees"],
            sample_rate_hz=np.asarray(model["sample_rate_hz"], dtype=np.int64),
            sample_count=np.asarray(model["sample_count"], dtype=np.int64),
            segment_seconds=np.asarray(model["segment_seconds"], dtype=np.float64),
            requested_degree=np.asarray(model["requested_degree"], dtype=np.int64),
            constraint_count=np.asarray(model.get("constraint_count", 0), dtype=np.int64),
            constraint_rank=np.asarray(model.get("constraint_rank", model.get("constraint_count", 0)), dtype=np.int64),
            max_constraint_residual=np.asarray(model.get("max_constraint_residual", 0.0), dtype=np.float64),
            fit_seconds=np.asarray(model.get("fit_seconds", 0.0), dtype=np.float64),
            source_json=np.asarray(json.dumps(source or {}, ensure_ascii=False, allow_nan=False)),
        )
        if output.exists() and not overwrite:
            raise FileExistsError(f"输出已存在：{output}")
        os.replace(temporary_path, output)
    except Exception:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise
    return {
        "path": str(output), "bytes": output.stat().st_size,
        "schema_version": model["schema_version"],
    }


def load_chebyshev_model(path: str | Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        with np.load(Path(path), allow_pickle=False) as data:
            schema_version = str(data["schema_version"].item())
            model = {
                "schema_version": schema_version,
                "coordinate_mapping": (
                    str(data["coordinate_mapping"].item())
                    if "coordinate_mapping" in data.files
                    else "endpoint-inclusive"
                ),
                "continuity": (
                    str(data["continuity"].item())
                    if "continuity" in data.files else "independent"
                ),
                "coefficients": data["coefficients"].copy(),
                "sample_offsets": data["sample_offsets"].copy(),
                "coefficient_offsets": data["coefficient_offsets"].copy(),
                "segment_lengths": data["segment_lengths"].copy(),
                "degrees": data["degrees"].copy(),
                "sample_rate_hz": int(data["sample_rate_hz"].item()),
                "sample_count": int(data["sample_count"].item()),
                "segment_seconds": float(data["segment_seconds"].item()),
                "requested_degree": int(data["requested_degree"].item()),
                "constraint_count": int(data["constraint_count"].item()) if "constraint_count" in data.files else 0,
                "constraint_rank": int(data["constraint_rank"].item()) if "constraint_rank" in data.files else 0,
                "max_constraint_residual": float(data["max_constraint_residual"].item()) if "max_constraint_residual" in data.files else 0.0,
                "fit_seconds": float(data["fit_seconds"].item()) if "fit_seconds" in data.files else 0.0,
                "representation": "piecewise_chebyshev_approximation",
                "exact_equivalence": False,
            }
            source = json.loads(str(data["source_json"].item()))
        reconstruct_piecewise_chebyshev(model)
        model["coefficient_count"] = int(len(model["coefficients"]))
        model["effective_parameter_count"] = int(
            model["coefficient_count"] - model["constraint_count"]
        )
        return model, source
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise AudioIntegrityError(f"切比雪夫模型读取或校验失败：{exc}") from exc
