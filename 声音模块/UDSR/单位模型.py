# -*- coding: utf-8 -*-
"""unit-sound/0.0.3 参数模型及 JSON 读写。

该模型描述可生成的近似声音，不等同于原始逐样本数据。
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..核心.异常 import AudioValidationError


支持的版本 = {"unit-sound/0.0.2", "unit-sound/0.0.3"}
支持的模型 = {"sinusoidal", "sweep", "noise"}


def _有限数值(value: Any, name: str, *, minimum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AudioValidationError(f"{name} 必须是数值") from exc
    if not math.isfinite(number):
        raise AudioValidationError(f"{name} 必须是有限数值")
    if minimum is not None and number < minimum:
        raise AudioValidationError(f"{name} 不能小于 {minimum}")
    return number


@dataclass
class SoundElement:
    """一个按归一化时间 u=t/T 描述的参数化声音元素。"""
    element_id: str
    model_type: str
    sample_rate: int
    duration_s: float
    parameters: dict[str, Any]
    source: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    schema_version: str = "unit-sound/0.0.3"

    def __post_init__(self) -> None:
        if self.schema_version not in 支持的版本:
            raise AudioValidationError(f"不支持的单位声音 schema: {self.schema_version}")
        if not isinstance(self.element_id, str) or not self.element_id.strip():
            raise AudioValidationError("element_id 不能为空")
        if self.model_type not in 支持的模型:
            raise AudioValidationError(f"不支持的模型类型: {self.model_type}")
        if isinstance(self.sample_rate, bool) or int(self.sample_rate) != self.sample_rate or self.sample_rate <= 0:
            raise AudioValidationError("sample_rate 必须是正整数")
        self.sample_rate = int(self.sample_rate)
        self.duration_s = _有限数值(self.duration_s, "duration_s", minimum=np.finfo(float).tiny)
        frames = int(round(self.sample_rate * self.duration_s))
        if frames < 1:
            raise AudioValidationError("duration_s 与 sample_rate 对应的采样帧数必须至少为 1")
        if not isinstance(self.parameters, dict):
            raise AudioValidationError("parameters 必须是对象")
        if not isinstance(self.source, dict) or not isinstance(self.metrics, dict):
            raise AudioValidationError("source 与 metrics 必须是对象")
        self._validate_parameters()
        # 旧版字段兼容读取，当前统一写出 0.0.3。
        self.schema_version = "unit-sound/0.0.3"

    def _validate_parameters(self) -> None:
        p = self.parameters
        if "envelope" not in p or not isinstance(p["envelope"], dict):
            raise AudioValidationError("parameters.envelope 缺失或格式错误")
        env = p["envelope"]
        u = np.asarray(env.get("u", []), dtype=np.float64)
        values = np.asarray(env.get("values", []), dtype=np.float64)
        if u.ndim != 1 or values.ndim != 1 or len(u) < 2 or len(u) != len(values):
            raise AudioValidationError("包络 u/values 必须是长度相同且至少含两个点的一维数组")
        if not np.isfinite(u).all() or not np.isfinite(values).all():
            raise AudioValidationError("包络不能包含 NaN 或无穷值")
        if np.any(np.diff(u) <= 0) or u[0] > 0 or u[-1] < 1:
            raise AudioValidationError("包络 u 必须严格递增并覆盖 [0, 1]")
        if np.any(values < 0):
            raise AudioValidationError("包络值不能为负数")
        env["u"], env["values"] = u.tolist(), values.tolist()

        nyquist = self.sample_rate / 2
        if self.model_type == "sinusoidal":
            partials = p.get("partials")
            if not isinstance(partials, list) or not partials:
                raise AudioValidationError("sinusoidal 模型必须包含非空 partials")
            for index, partial in enumerate(partials):
                if not isinstance(partial, dict):
                    raise AudioValidationError(f"partials[{index}] 必须是对象")
                f = _有限数值(partial.get("frequency_hz"), f"partials[{index}].frequency_hz", minimum=0)
                if f >= nyquist:
                    raise AudioValidationError(f"partials[{index}] 频率必须低于 Nyquist 频率")
                _有限数值(partial.get("amplitude"), f"partials[{index}].amplitude", minimum=0)
                _有限数值(partial.get("phase_rad", 0), f"partials[{index}].phase_rad")
            _有限数值(p.get("dc_offset", 0), "dc_offset")
        elif self.model_type == "sweep":
            for key in ("start_frequency_hz", "end_frequency_hz"):
                f = _有限数值(p.get(key), key, minimum=0)
                if f >= nyquist:
                    raise AudioValidationError(f"{key} 必须低于 Nyquist 频率")
            _有限数值(p.get("amplitude"), "amplitude", minimum=0)
            _有限数值(p.get("phase_rad", 0), "phase_rad")
            _有限数值(p.get("dc_offset", 0), "dc_offset")
        elif self.model_type == "noise":
            low = _有限数值(p.get("low_cutoff_hz"), "low_cutoff_hz", minimum=0)
            high = _有限数值(p.get("high_cutoff_hz"), "high_cutoff_hz", minimum=0)
            if low >= high or high >= nyquist:
                raise AudioValidationError("noise 频带必须满足 0 <= low < high < Nyquist")
            seed = p.get("noise_seed")
            if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)):
                raise AudioValidationError("noise_seed 必须是整数")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SoundElement":
        if not isinstance(data, dict):
            raise AudioValidationError("单位声音 JSON 根节点必须是对象")
        required = {"element_id", "model_type", "sample_rate", "duration_s", "parameters"}
        missing = required - set(data)
        if missing:
            raise AudioValidationError(f"单位声音文件缺少字段: {sorted(missing)}")
        return cls(
            schema_version=data.get("schema_version", "unit-sound/0.0.3"),
            element_id=data["element_id"],
            model_type=data["model_type"],
            sample_rate=data["sample_rate"],
            duration_s=data["duration_s"],
            parameters=data["parameters"],
            source=data.get("source", {}),
            metrics=data.get("metrics", {}),
        )


def load_element(path: str | Path) -> SoundElement:
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AudioValidationError(f"无法读取单位声音 JSON {source}: {exc}") from exc
    return SoundElement.from_dict(data)


def save_element(path: str | Path, element: SoundElement, *, overwrite: bool = False) -> dict[str, Any]:
    output = Path(path)
    if output.suffix.lower() != ".json" or not output.name.endswith(".单位.json"):
        raise AudioValidationError("单位声音模型文件名必须以 .单位.json 结尾")
    if output.exists() and not overwrite:
        raise FileExistsError(f"输出已存在：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(element.to_dict(), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    fd, temporary_name = tempfile.mkstemp(prefix=output.name + ".", suffix=".tmp", dir=str(output.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if output.exists() and not overwrite:
            raise FileExistsError(f"输出已存在：{output}")
        os.replace(temporary_name, output)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return {"path": str(output), "schema_version": element.schema_version, "bytes": output.stat().st_size}
