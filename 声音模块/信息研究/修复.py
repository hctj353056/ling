# -*- coding: utf-8 -*-
"""孤立残差异常点候选检测与局部三次拉格朗日替换建议。"""
from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import median_filter

from 核心.异常 import AudioValidationError


def lagrange_interpolate(xs: np.ndarray, ys: np.ndarray, target: float) -> float:
    x = np.asarray(xs, dtype=np.float64)
    y = np.asarray(ys, dtype=np.float64)
    if x.ndim != 1 or y.ndim != 1 or len(x) != len(y) or len(x) < 2:
        raise AudioValidationError("插值节点必须是一维等长数组，且至少有两个点")
    if not np.isfinite(x).all() or not np.isfinite(y).all() or not np.isfinite(target):
        raise AudioValidationError("插值输入必须全部有限")
    if len(np.unique(x)) != len(x):
        raise AudioValidationError("拉格朗日插值节点不能重复")
    value = 0.0
    for j in range(len(x)):
        basis = 1.0
        for k in range(len(x)):
            if j != k:
                basis *= (target - x[k]) / (x[j] - x[k])
        value += y[j] * basis
    return float(value)


def propose_isolated_repairs(
    original: np.ndarray,
    baseline_reconstruction: np.ndarray,
    threshold: float = 8.0,
    max_fraction: float = 0.00005,
) -> tuple[np.ndarray, dict[str, Any]]:
    """提出孤立点替换候选，不修改传入数组，也不自动决定是否采用。"""
    x = np.asarray(original, dtype=np.float64)
    rebuilt = np.asarray(baseline_reconstruction, dtype=np.float64)
    if x.ndim != 1 or x.shape != rebuilt.shape or len(x) < 17:
        raise AudioValidationError("原音频与重建必须是一维等长数组，且至少 17 帧")
    if not np.isfinite(x).all() or not np.isfinite(rebuilt).all():
        raise AudioValidationError("修复输入不能包含 NaN 或无穷值")
    if not np.isfinite(threshold) or threshold <= 0:
        raise AudioValidationError("threshold 必须是正有限数值")
    if not np.isfinite(max_fraction) or not 0 <= max_fraction <= 1:
        raise AudioValidationError("max_fraction 必须位于 [0,1]")

    residual = x - rebuilt
    local_median = median_filter(residual, size=17, mode="reflect")
    local_mad = median_filter(np.abs(residual-local_median), size=17, mode="reflect")
    robust_sigma = 1.4826*local_mad + 1e-12
    score = np.abs(residual-local_median)/robust_sigma
    residual_rms = float(np.sqrt(np.mean(residual*residual)))
    floor = max(6.0*residual_rms, 1e-7)
    candidates = np.flatnonzero(
        (score > threshold) & (np.abs(residual-local_median) > floor)
    )
    groups = np.split(candidates, np.flatnonzero(np.diff(candidates)>1)+1)
    isolated = [int(group[0]) for group in groups if len(group)==1]
    cap = int(len(x)*max_fraction)
    if cap == 0 and isolated and max_fraction > 0:
        cap = 1
    isolated = sorted(isolated, key=lambda i: score[i], reverse=True)[:cap]
    isolated.sort()

    candidate_set = set(candidates.tolist())
    cleaned = x.copy()
    indices, originals, replacements, scores = [], [], [], []
    skipped = 0
    for index in isolated:
        if index < 2 or index+2 >= len(x):
            continue
        neighbors = [index-2,index-1,index+1,index+2]
        if any(neighbor in candidate_set for neighbor in neighbors):
            skipped += 1
            continue
        replacement = lagrange_interpolate(
            np.array([-2.0,-1.0,1.0,2.0]),
            x[np.asarray(neighbors,dtype=np.int64)],
            0.0,
        )
        cleaned[index] = replacement
        indices.append(index)
        originals.append(float(x[index]))
        replacements.append(replacement)
        scores.append(float(score[index]))

    record = {
        "method": "residual local median/MAD + isolated four-neighbor cubic Lagrange",
        "threshold": float(threshold),
        "max_fraction": float(max_fraction),
        "candidate_count": int(len(candidates)),
        "isolated_candidate_count": int(len(isolated)),
        "repair_count": len(indices),
        "skipped_neighbor_count": skipped,
        "residual_rms": residual_rms,
        "indices": np.asarray(indices,dtype=np.int64),
        "original_values": np.asarray(originals,dtype=np.float64),
        "replacement_values": np.asarray(replacements,dtype=np.float64),
        "scores": np.asarray(scores,dtype=np.float64),
        "adoption_policy": "仅作为候选；须重新拟合并比较对原始音频的误差后再决定是否采用",
    }
    return cleaned, record
