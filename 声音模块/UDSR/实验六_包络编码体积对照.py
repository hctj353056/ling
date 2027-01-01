# -*- coding: utf-8 -*-
"""UDSR 实验六：包络节点编码精度与存储体积对照。

从声音模块目录运行：
PYTHONPATH=.:.. python UDSR/实验六_包络编码体积对照.py
"""
from __future__ import annotations

import json

import numpy as np

from UDSR.实验五_端到端包络预算 import (
    采样率, 时长, 合成信号, 生产基频拟合, 自适应包络, 重建指标,
)


def 固定包络(samples, reference, budget):
    positions = np.linspace(0.0, 1.0, budget)
    half = max(1, int(round(时长 / (budget - 1) * 采样率 / 2)))
    values = []
    for u in positions:
        center = int(round(u * (len(samples) - 1)))
        start, end = max(0, center-half), min(len(samples), center+half+1)
        signal_rms = float(np.sqrt(np.mean(samples[start:end]**2)))
        reference_rms = float(np.sqrt(np.mean(reference[start:end]**2)))
        values.append(signal_rms / (reference_rms + 1e-12))
    from scipy.ndimage import gaussian_filter1d
    return positions, gaussian_filter1d(np.asarray(values), sigma=0.45)


def varint_bytes(value):
    value = int(value)
    count = 1
    while value >= 128:
        value >>= 7
        count += 1
    return count


def 编码对照(positions, values):
    raw = json.dumps(
        {"u": positions.tolist(), "values": values.tolist()},
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    result = {
        "float_json_bytes": len(raw),
        "float_json_nrmse": None,
    }

    for digits in (3, 4, 5, 6):
        payload = (
            '{"u":[' + ",".join(f"{v:.{digits}f}" for v in positions)
            + '],"values":['
            + ",".join(f"{v:.{digits}f}" for v in values) + ']}'
        )
        decoded_u = np.asarray([float(f"{v:.{digits}f}") for v in positions])
        decoded_v = np.asarray([float(f"{v:.{digits}f}") for v in values])
        result[f"fixed_{digits}_decimal_json_bytes"] = len(payload.encode("utf-8"))
        result[f"fixed_{digits}_decimal_u"] = decoded_u.tolist()
        result[f"fixed_{digits}_decimal_values"] = decoded_v.tolist()

    q_u = np.rint(np.clip(positions, 0.0, 1.0) * 65535).astype(np.uint16)
    value_min, value_max = float(np.min(values)), float(np.max(values))
    span = max(value_max - value_min, 1e-15)
    q_v = np.rint(np.clip((values-value_min)/span, 0.0, 1.0)*65535).astype(np.uint16)
    decoded_u = q_u.astype(np.float64) / 65535.0
    decoded_v = value_min + q_v.astype(np.float64) / 65535.0 * span

    # 二进制：每个节点 16-bit 时间 + 16-bit 包络值；16 字节元数据估算。
    result["uint16_binary_bytes"] = int(4*len(q_u) + 16)
    result["uint16_binary_u"] = decoded_u.tolist()
    result["uint16_binary_values"] = decoded_v.tolist()

    # JSON 整数数组便于文本交换，但字节数通常高于紧凑二进制。
    quantized_json = json.dumps(
        {"u16": q_u.tolist(), "v16": q_v.tolist(),
         "vmin": value_min, "vmax": value_max},
        separators=(",", ":"),
    ).encode("utf-8")
    result["uint16_integer_json_bytes"] = len(quantized_json)

    deltas = np.diff(np.r_[0, q_u.astype(np.int64)])
    result["delta_varint_binary_bytes"] = (
        sum(varint_bytes(v) for v in deltas) + 2*len(q_v) + 16
    )
    return result


def run():
    cases = []
    for kind in ("harmonic_am", "two_tone", "transient"):
        _, _, _, samples = 合成信号(kind)
        base, frequencies = 生产基频拟合(samples)
        for budget in (17, 25, 33, 49, 64):
            for method in ("uniform", "adaptive"):
                if method == "uniform":
                    positions, values = 固定包络(samples, base, budget)
                else:
                    positions, values = 自适应包络(samples, base, budget)
                encoded = 编码对照(positions, values)
                row = {
                    "signal": kind,
                    "method": method,
                    "node_budget": budget,
                    "actual_nodes": len(positions),
                    "detected_frequencies_hz": [float(v) for v in frequencies],
                    "float_json_nrmse": 重建指标(
                        samples, base, positions, values
                    ),
                }
                for digits in (3, 4, 5, 6):
                    u = np.asarray(encoded[f"fixed_{digits}_decimal_u"])
                    v = np.asarray(encoded[f"fixed_{digits}_decimal_values"])
                    row[f"fixed_{digits}_decimal_json_bytes"] = encoded[
                        f"fixed_{digits}_decimal_json_bytes"
                    ]
                    row[f"fixed_{digits}_decimal_nrmse"] = 重建指标(
                        samples, base, u, v
                    )
                row["uint16_binary_bytes"] = encoded["uint16_binary_bytes"]
                row["uint16_binary_nrmse"] = 重建指标(
                    samples, base,
                    np.asarray(encoded["uint16_binary_u"]),
                    np.asarray(encoded["uint16_binary_values"]),
                )
                row["uint16_integer_json_bytes"] = encoded[
                    "uint16_integer_json_bytes"
                ]
                row["delta_varint_binary_bytes"] = encoded[
                    "delta_varint_binary_bytes"
                ]
                cases.append(row)

    return {
        "experiment": "UDSR-envelope-encoding-size-v1",
        "sample_rate_hz": 采样率,
        "duration_seconds": 时长,
        "budgets": [17, 25, 33, 49, 64],
        "binary_size_note": (
            "uint16 binary includes 16 bytes estimated metadata; "
            "does not include the rest of the UDSR model or container overhead."
        ),
        "cases": cases,
        "limitations": [
            "仅使用三类合成信号；不代表真实录音表现。",
            "uint16 binary 是编码成本实验，不是当前 UDSR JSON schema。",
            "16 字节元数据为估算值，完整模型大小仍需实际序列化测量。",
            "时间坐标量化为 16-bit，包络值按各序列 min/max 线性量化为 16-bit。",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
