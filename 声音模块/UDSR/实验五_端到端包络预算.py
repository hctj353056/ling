# -*- coding: utf-8 -*-
"""UDSR 实验五：未知载波下的端到端包络节点预算对照。

复用生产拟合器的主频检测逻辑，比较固定均匀节点与自适应节点预算。
只生成合成测试信号，不读取个人音频。
运行：从声音模块目录执行 python UDSR/实验五_端到端包络预算.py
"""
from __future__ import annotations

import json
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d

from UDSR.拟合 import _dominant_frequencies


采样率 = 16000
时长 = 3.0
节点预算 = (17, 25, 33, 49, 64)


def 合成信号(kind: str):
    t = np.arange(int(采样率 * 时长), dtype=np.float64) / 采样率
    if kind == "harmonic_am":
        envelope = (
            0.65 + 0.22 * np.sin(2*np.pi*0.8*t)
            + 0.10 * np.sin(2*np.pi*2.4*t)
        )
        frequencies, amplitudes, phases = (
            [220.0, 440.0, 660.0], [1.0, 0.48, 0.22], [0.2, -0.4, 0.7]
        )
    elif kind == "two_tone":
        envelope = (
            0.58 + 0.20 * np.sin(2*np.pi*0.55*t)
            + 0.12 * np.sin(2*np.pi*1.7*t)
        )
        frequencies, amplitudes, phases = (
            [310.0, 523.0], [1.0, 0.65], [0.1, 0.8]
        )
    elif kind == "transient":
        envelope = (
            0.12 + 0.78*np.exp(-((t-1.05)/0.075)**2)
            + 0.50*np.exp(-((t-2.25)/0.16)**2)
        )
        frequencies, amplitudes, phases = (
            [180.0, 360.0, 540.0], [1.0, 0.42, 0.18], [0.3, -0.2, 0.5]
        )
    else:
        raise ValueError(f"未知信号类型：{kind}")

    carrier = sum(
        amplitude * np.cos(2*np.pi*frequency*t + phase)
        for frequency, amplitude, phase
        in zip(frequencies, amplitudes, phases)
    )
    return t, envelope, carrier, envelope * carrier


def 生产基频拟合(samples: np.ndarray):
    frequencies = _dominant_frequencies(samples, 采样率, 6)
    t = np.arange(len(samples), dtype=np.float64) / 采样率
    columns = [np.ones(len(samples), dtype=np.float64)]
    for frequency in frequencies:
        columns.extend([
            np.cos(2*np.pi*frequency*t),
            np.sin(2*np.pi*frequency*t),
        ])
    design = np.column_stack(columns)
    coefficients, *_ = np.linalg.lstsq(design, samples, rcond=None)
    return design @ coefficients, frequencies


def 包络候选(samples, reference, *, hop_ms=5.0, window_ms=50.0):
    hop = max(1, int(round(hop_ms * 采样率 / 1000.0)))
    positions = np.unique(np.r_[
        np.arange(0, len(samples), hop) / (len(samples)-1), 1.0
    ])
    half = max(1, int(round(window_ms * 采样率 / 2000.0)))
    values = []
    for u in positions:
        center = int(round(u * (len(samples)-1)))
        start, end = max(0, center-half), min(len(samples), center+half+1)
        signal_rms = float(np.sqrt(np.mean(samples[start:end]**2)))
        reference_rms = float(np.sqrt(np.mean(reference[start:end]**2)))
        values.append(signal_rms / (reference_rms + 1e-12))
    values = gaussian_filter1d(np.asarray(values), sigma=1.0)
    return positions, values


def 固定包络(samples, reference):
    positions = np.linspace(0.0, 1.0, 17)
    half = max(1, int(round((时长 / 16) * 采样率 / 2)))
    values = []
    for u in positions:
        center = int(round(u * (len(samples)-1)))
        start, end = max(0, center-half), min(len(samples), center+half+1)
        values.append(
            np.sqrt(np.mean(samples[start:end]**2))
            / (np.sqrt(np.mean(reference[start:end]**2)) + 1e-12)
        )
    return positions, gaussian_filter1d(np.asarray(values), sigma=0.45)


def 自适应包络(samples, reference, budget):
    positions, values = 包络候选(samples, reference)
    selected = [0, len(positions)-1]
    while len(selected) < budget:
        selected.sort()
        prediction = np.interp(
            positions, positions[selected], values[selected]
        )
        errors = np.abs(values - prediction)
        errors[selected] = 0.0
        index = int(np.argmax(errors))
        if errors[index] <= 0.005:
            break
        selected.append(index)
    selected.sort()
    return positions[selected], values[selected]


def 包络节点序列字节数(positions, values):
    """只统计 u/values 两个节点数组的紧凑 JSON UTF-8 字节数。"""
    payload = {"u": positions.tolist(), "values": values.tolist()}
    return len(json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8"))


def 重建指标(samples, base, positions, values):
    envelope = np.interp(
        np.linspace(0.0, 1.0, len(samples)), positions, values
    )
    rebuilt = base * envelope
    residual = samples - rebuilt
    return float(
        np.sqrt(np.mean(residual**2))
        / (np.sqrt(np.mean(samples**2)) + 1e-15)
    )


def run():
    results = []
    for kind in ("harmonic_am", "two_tone", "transient"):
        _, _, _, samples = 合成信号(kind)
        started = time.perf_counter()
        base, frequencies = 生产基频拟合(samples)
        fit_seconds = time.perf_counter() - started

        fixed_u, fixed_v = 固定包络(samples, base)
        results.append({
            "signal": kind,
            "method": "fixed_uniform",
            "node_budget": 17,
            "actual_nodes": len(fixed_u),
            "detected_frequency_count": len(frequencies),
            "detected_frequencies_hz": [float(v) for v in frequencies],
            "reconstruction_nrmse": 重建指标(
                samples, base, fixed_u, fixed_v
            ),
            "envelope_nodes_json_bytes": 包络节点序列字节数(fixed_u, fixed_v),
            "carrier_fit_seconds": fit_seconds,
        })

        for budget in 节点预算:
            started = time.perf_counter()
            positions, values = 自适应包络(samples, base, budget)
            elapsed = time.perf_counter() - started
            results.append({
                "signal": kind,
                "method": "adaptive",
                "node_budget": budget,
                "actual_nodes": len(positions),
                "detected_frequency_count": len(frequencies),
                "detected_frequencies_hz": [float(v) for v in frequencies],
                "reconstruction_nrmse": 重建指标(
                    samples, base, positions, values
                ),
                "envelope_nodes_json_bytes": 包络节点序列字节数(positions, values),
                "envelope_fit_seconds": elapsed,
            })

    return {
        "experiment": "UDSR-end-to-end-envelope-budget-v1",
        "sample_rate_hz": 采样率,
        "duration_seconds": 时长,
        "node_budgets": list(节点预算),
        "cases": results,
        "limitations": [
            "载波检测复用当前生产拟合器的主频检测函数，但包络重建在实验脚本中独立执行。",
            "合成信号的载波频率已知于生成端，但拟合端未知。",
            "未覆盖真实录音、混响、削波、非平稳噪声及多声源重叠。",
            "只统计 u/values 节点数组的 JSON 字节数，不代表完整模型体积。",
            "本实验不修改生产拟合器或 schema。",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
