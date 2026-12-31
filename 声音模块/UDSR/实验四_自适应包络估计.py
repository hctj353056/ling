# -*- coding: utf-8 -*-
"""UDSR 实验四：固定包络采样与自适应节点估计对照。

仅使用程序生成的合成信号，不读取或保存个人音频。
依赖：NumPy、SciPy。
"""
from __future__ import annotations

import json
import numpy as np
from scipy.ndimage import gaussian_filter1d


def signal_case(kind: str, sample_rate: int = 16000, duration: float = 3.0):
    frames = int(sample_rate * duration)
    t = np.arange(frames, dtype=np.float64) / sample_rate
    if kind in ("am_sine", "am_sweep"):
        envelope = (
            0.65
            + 0.25 * np.sin(2 * np.pi * 0.7 * t)
            + 0.08 * np.sin(2 * np.pi * 3.2 * t)
        )
    elif kind == "transient":
        envelope = (
            0.15
            + 0.70 * np.exp(-((t - 1.15) / 0.09) ** 2)
            + 0.45 * np.exp(-((t - 2.20) / 0.20) ** 2)
        )
    else:
        raise ValueError(f"unknown signal kind: {kind}")

    if kind == "am_sine":
        phase = 2 * np.pi * 440.0 * t
    elif kind == "am_sweep":
        phase = 2 * np.pi * (
            300.0 * t + 0.5 * (1800.0 - 300.0) / duration * t * t
        )
    else:
        phase = 2 * np.pi * 650.0 * t

    carrier = np.cos(phase)
    return t, envelope, carrier, envelope * carrier


def local_rms_ratio(x, reference, sample_rate, positions, window_ms):
    half = max(1, int(round(window_ms * sample_rate / 2000.0)))
    values = []
    for u in positions:
        center = int(round(u * (len(x) - 1)))
        start = max(0, center - half)
        end = min(len(x), center + half + 1)
        signal_rms = np.sqrt(np.mean(x[start:end] ** 2))
        reference_rms = np.sqrt(np.mean(reference[start:end] ** 2))
        values.append(signal_rms / (reference_rms + 1e-12))
    return np.asarray(values, dtype=np.float64)


def fixed_envelope(x, reference, sample_rate, points=17):
    positions = np.linspace(0.0, 1.0, points)
    # 对应当前 UDSR _envelope(points=17) 的近似窗口宽度。
    window_ms = 1000.0 * (len(x) / sample_rate) / (points - 1)
    values = local_rms_ratio(x, reference, sample_rate, positions, window_ms)
    values = gaussian_filter1d(values, sigma=0.45)
    return positions, values


def adaptive_envelope(
    x, reference, sample_rate, *, hop_ms=5.0,
    window_ms=50.0, max_points=64, tolerance=0.005,
):
    hop = max(1, int(round(hop_ms * sample_rate / 1000.0)))
    positions = np.arange(0, len(x), hop, dtype=np.int64) / (len(x) - 1)
    positions = np.unique(np.r_[positions, 1.0])
    values = local_rms_ratio(
        x, reference, sample_rate, positions, window_ms
    )
    values = gaussian_filter1d(values, sigma=1.0)

    selected = [0, len(positions) - 1]
    while len(selected) < max_points:
        selected.sort()
        prediction = np.interp(
            positions, positions[selected], values[selected]
        )
        errors = np.abs(values - prediction)
        errors[selected] = 0.0
        index = int(np.argmax(errors))
        if errors[index] <= tolerance:
            break
        selected.append(index)

    selected.sort()
    return positions[selected], values[selected]


def run():
    sample_rate = 16000
    duration = 3.0
    noise_std = 0.02
    results = []
    rng = np.random.default_rng(20270101)

    for kind in ("am_sine", "am_sweep", "transient"):
        t, true_envelope, carrier, clean = signal_case(
            kind, sample_rate, duration
        )
        for noise in (False, True):
            signal = clean.copy()
            if noise:
                signal += rng.normal(0.0, noise_std, len(signal))

            fixed_u, fixed_values = fixed_envelope(
                signal, carrier, sample_rate
            )
            adaptive_u, adaptive_values = adaptive_envelope(
                signal, carrier, sample_rate
            )
            fixed_prediction = np.interp(t / duration, fixed_u, fixed_values)
            adaptive_prediction = np.interp(
                t / duration, adaptive_u, adaptive_values
            )

            fixed_rmse = float(np.sqrt(np.mean(
                (fixed_prediction - true_envelope) ** 2
            )))
            adaptive_rmse = float(np.sqrt(np.mean(
                (adaptive_prediction - true_envelope) ** 2
            )))
            results.append({
                "signal": kind,
                "noise": noise,
                "noise_std": noise_std if noise else 0.0,
                "fixed_points": int(len(fixed_u)),
                "adaptive_points": int(len(adaptive_u)),
                "adaptive_max_points": 64,
                "adaptive_tolerance": 0.005,
                "fixed_rmse": fixed_rmse,
                "adaptive_rmse": adaptive_rmse,
                "improvement_ratio": fixed_rmse / adaptive_rmse,
                "fixed_window_ms": 1000.0 * duration / 16,
                "adaptive_window_ms": 50.0,
                "adaptive_hop_ms": 5.0,
            })

    return {
        "experiment": "UDSR-envelope-adaptive-v1",
        "sample_rate_hz": sample_rate,
        "duration_seconds": duration,
        "seed": 20270101,
        "cases": results,
        "limitations": [
            "仅测试已知载波与已知真实包络的合成信号。",
            "当前对照未包含载波拟合误差、真实录音噪声和混合声源。",
            "自适应算法增加了包络节点数，尚未比较模型总字节数与计算成本。",
            "结果不能直接推导为真实音频上的普遍提升。",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
