# -*- coding: utf-8 -*-
"""声音模块统一音频数据模型。

约定：samples 的形状统一为 (frames, channels)；构造时保留输入数值类型，
不隐式重采样、不隐式归一化，也不把容器编码信息推断成样本精度。
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping
import numpy as np
from .异常 import AudioValidationError

@dataclass(frozen=True, slots=True)
class AudioData:
    """已解码的离散音频数据。"""
    samples: np.ndarray
    sample_rate_hz: int
    sample_format: str | None = None
    encoding: str = "unknown"
    source_format: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.sample_rate_hz, bool) or not isinstance(self.sample_rate_hz, (int, np.integer)) or self.sample_rate_hz <= 0:
            raise AudioValidationError("sample_rate_hz 必须是正整数")
        array = np.asarray(self.samples)
        if array.ndim == 1:
            array = array.reshape(-1, 1)
        elif array.ndim != 2:
            raise AudioValidationError("samples 必须是一维单声道或二维 (frames, channels) 数组")
        if array.shape[0] == 0 or array.shape[1] == 0:
            raise AudioValidationError("音频样本不能为空")
        if array.dtype.kind not in ("i", "u", "f"):
            raise AudioValidationError("samples 只支持整数或浮点数值类型")
        if array.dtype.kind == "f" and not np.isfinite(array).all():
            raise AudioValidationError("浮点音频不能包含 NaN 或无穷值")
        frozen_samples = np.array(array, copy=True, order="C")
        frozen_samples.setflags(write=False)
        object.__setattr__(self, "samples", frozen_samples)
        if self.sample_format is None:
            object.__setattr__(self, "sample_format", str(frozen_samples.dtype))
        if not isinstance(self.encoding, str) or not self.encoding:
            raise AudioValidationError("encoding 必须是非空字符串")
        if self.source_format is not None and not isinstance(self.source_format, str):
            raise AudioValidationError("source_format 必须是字符串或 None")
        if not isinstance(self.metadata, Mapping):
            raise AudioValidationError("metadata 必须是映射类型")
        object.__setattr__(self, "metadata", MappingProxyType(deepcopy(dict(self.metadata))))

    @property
    def frames(self) -> int:
        return int(self.samples.shape[0])

    @property
    def channels(self) -> int:
        return int(self.samples.shape[1])

    @property
    def duration_seconds(self) -> float:
        return self.frames / int(self.sample_rate_hz)

    @property
    def dtype(self) -> np.dtype:
        return self.samples.dtype

    @property
    def is_floating_point(self) -> bool:
        return self.samples.dtype.kind == "f"

    def as_float64(self) -> np.ndarray:
        """返回 float64 数值副本；只转换数值类型，不执行整数 PCM 归一化。"""
        return self.samples.astype(np.float64, copy=True)
