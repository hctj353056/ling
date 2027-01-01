# -*- coding: utf-8 -*-
"""UDSR 实验七：完整 SoundElement 的 JSON / 混合二进制容器对照。

从声音模块目录运行：
PYTHONPATH=.:.. python UDSR/实验七_完整模型容器对照.py
"""
from __future__ import annotations

import json
import struct
import zlib

import numpy as np

from UDSR.单位模型 import SoundElement

MAGIC = b"UDSM"
VERSION = 1
HEADER = struct.Struct("<4sBBHIIffff")
RECORD = struct.Struct("<HH")


def _quantize(values):
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1 or len(array) < 2 or not np.isfinite(array).all():
        raise ValueError("编码数组必须是至少两个有限数值组成的一维数组")
    low, high = float(np.min(array)), float(np.max(array))
    span = high - low
    if span == 0:
        quantized = np.zeros(len(array), dtype=np.uint16)
    else:
        quantized = np.rint((array - low) / span * 65535).astype(np.uint16)
    return low, high, quantized


def encode_hybrid(element: SoundElement) -> bytes:
    """将包络节点编码为 u16，其他字段保留 UTF-8 JSON。"""
    data = element.to_dict()
    envelope = data["parameters"].pop("envelope")
    u_low, u_high, q_u = _quantize(envelope["u"])
    v_low, v_high, q_v = _quantize(envelope["values"])
    metadata = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    if len(q_u) > 65535:
        raise ValueError("包络节点数超过容器上限")
    records = b"".join(
        RECORD.pack(int(a), int(b)) for a, b in zip(q_u, q_v)
    )
    checksum = zlib.crc32(metadata + records)
    header = HEADER.pack(
        MAGIC, VERSION, 0, len(q_u), len(metadata), checksum,
        u_low, u_high, v_low, v_high,
    )
    return header + metadata + records


def decode_hybrid(payload: bytes) -> SoundElement:
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("容器输入必须是 bytes-like")
    payload = bytes(payload)
    if len(payload) < HEADER.size:
        raise ValueError("容器包头不完整")
    (magic, version, flags, count, metadata_size, checksum,
     u_low, u_high, v_low, v_high) = HEADER.unpack_from(payload)
    if magic != MAGIC or version != VERSION or flags != 0:
        raise ValueError("不支持的容器标识、版本或 flags")
    expected = HEADER.size + metadata_size + count * RECORD.size
    if len(payload) != expected:
        raise ValueError("容器长度与包头声明不一致")
    metadata_bytes = payload[HEADER.size:HEADER.size + metadata_size]
    records = payload[HEADER.size + metadata_size:]
    if zlib.crc32(metadata_bytes + records) != checksum:
        raise ValueError("容器内容 CRC32 校验失败")
    try:
        data = json.loads(metadata_bytes.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("元数据 JSON 无法解析") from exc
     q = np.frombuffer(records, dtype="<u2").reshape(count, 2).astype(np.float64)
    if count < 2:
        raise ValueError("包络节点数不足")
    u = u_low + q[:, 0] / 65535.0 * (u_high - u_low)
    values = v_low + q[:, 1] / 65535.0 * (v_high - v_low)
    if np.any(np.diff(u) <= 0):
        raise ValueError("解码后的包络时间坐标不严格递增")
    data.setdefault("parameters", {})["envelope"] = {
        "u": u.tolist(), "values": values.tolist()
    }
    return SoundElement.from_dict(data)


def make_cases():
    cases = []
    envs = [
        ("flat", [0.0, 0.25, 0.5, 0.75, 1.0], [1, 1, 1, 1, 1]),
        ("smooth", np.linspace(0, 1, 33).tolist(),
         (0.15 + 0.85 * np.sin(np.linspace(0, np.pi, 33))**2).tolist()),
        ("transient", np.linspace(0, 1, 65).tolist(),
         (0.05 + 0.95 * np.exp(-((np.linspace(0, 1, 65)-0.35)/0.08)**2)).tolist()),
    ]
    for name, u, values in envs:
        cases.append(SoundElement(
            element_id=f"experiment-{name}",
            model_type="sinusoidal",
            sample_rate=48000,
            duration_s=1.0,
            parameters={
                "partials": [
                    {"frequency_hz": 220.0, "amplitude": 0.4, "phase_rad": 0.0},
                    {"frequency_hz": 440.0, "amplitude": 0.15, "phase_rad": 0.3},
                ],
                "dc_offset": 0.01,
                "envelope": {"u": u, "values": values},
            },
            source={"kind": "synthetic", "case": name, "note": "metadata round-trip"},
            metrics={"fit_nrmse": 0.0123456789, "iterations": 12},
        ))
    return cases


def run():
    rows = []
    for element in make_cases():
        pretty_json = (json.dumps(
            element.to_dict(), ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n").encode("utf-8")
        compact_json = json.dumps(
            element.to_dict(), ensure_ascii=False, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        packed = encode_hybrid(element)
        restored = decode_hybrid(packed)
        original = element.to_dict()
        decoded = restored.to_dict()
        original_env = original["parameters"]["envelope"]
        decoded_env = decoded["parameters"]["envelope"]
        non_envelope_equal = (
            {**original, "parameters": {k: v for k, v in original["parameters"].items()
             if k != "envelope"}}
            == {**decoded, "parameters": {k: v for k, v in decoded["parameters"].items()
             if k != "envelope"}}
        )
        rows.append({
            "case": element.source["case"],
            "nodes": len(original_env["u"]),
            "pretty_json_bytes": len(pretty_json),
            "compact_json_bytes": len(compact_json),
            "hybrid_binary_bytes": len(packed),
            "hybrid_vs_compact_saving_percent": round(
                (1 - len(packed) / len(compact_json)) * 100, 3
            ),
            "non_envelope_fields_exact": non_envelope_equal,
            "max_abs_u_error": float(np.max(np.abs(
                np.asarray(original_env["u"]) - decoded_env["u"]
            ))),
            "max_abs_value_error": float(np.max(np.abs(
                np.asarray(original_env["values"]) - decoded_env["values"]
            ))),
            "decoded_schema_version": restored.schema_version,
        })
    return {
        "experiment": "UDSR-full-SoundElement-container-v1",
        "format": {
            "magic": MAGIC.decode("ascii"),
            "version": VERSION,
            "header_bytes": HEADER.size,
            "node_record_bytes": RECORD.size,
            "metadata": "UTF-8 compact JSON without parameters.envelope",
            "envelope": "two little-endian uint16 values per node",
            "integrity": "CRC32 over metadata and envelope records",
        },
        "cases": rows,
        "limitations": [
            "仅用三种人工构造的 SoundElement，不代表真实拟合模型的普遍体积。",
            "包络坐标和值均采用各自 min/max 的线性 uint16 量化，属于有损编码。",
            "CRC32 只检测元数据意外损坏，不提供密码学真实性或完整安全保证。",
            "此为独立实验容器，不改变生产 JSON schema 或默认读写路径。",
            "本轮未与 MessagePack/CBOR 做基准；项目当前依赖中未发现相关库。",
        ],
    }


def self_test():
    element = make_cases()[1]
    payload = encode_hybrid(element)
    restored = decode_hybrid(payload)
    assert restored.element_id == element.element_id
    assert restored.parameters["partials"] == element.parameters["partials"]
    assert len(restored.parameters["envelope"]["u"]) == len(
        element.parameters["envelope"]["u"]
    )
    for damaged in (payload[:-1], payload + b"\x00", b"BAD!" + payload[4:]):
        try:
            decode_hybrid(damaged)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError("损坏容器未被拒绝")
    flipped = bytearray(payload)
    flipped[HEADER.size + 1] ^= 0x01
    try:
        decode_hybrid(flipped)
    except ValueError:
        pass
    else:
        raise AssertionError("元数据损坏未被 CRC32 检出")
    return {"round_trip": "pass", "truncation": "pass",
            "trailing_bytes": "pass", "bad_magic": "pass",
            "container_crc": "pass"}


if __name__ == "__main__":
    result = run()
    result["self_test"] = self_test()
    print(json.dumps(result, ensure_ascii=False, indent=2))
