# -*- coding: utf-8 -*-
"""单位声音参数模型渲染。"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from ..核心.异常 import AudioValidationError
from ..核心.数据模型 import AudioData
from .单位模型 import SoundElement


def _envelope(parameters: dict, u: np.ndarray) -> np.ndarray:
    env = parameters["envelope"]
    return np.interp(
        u,
        np.asarray(env["u"], dtype=np.float64),
        np.asarray(env["values"], dtype=np.float64),
    )


def _filtered_noise(length: int, sample_rate: int, parameters: dict) -> np.ndarray:
    rng = np.random.default_rng(int(parameters["noise_seed"]))
    noise = rng.standard_normal(length)
    low = float(parameters["low_cutoff_hz"])
    high = float(parameters["high_cutoff_hz"])
    nyquist = sample_rate / 2
    if low > 0 and high < nyquist * 0.999:
        sos = butter(2, [low, high], btype="bandpass", fs=sample_rate, output="sos")
    elif high < nyquist * 0.999:
        sos = butter(2, high, btype="lowpass", fs=sample_rate, output="sos")
    elif low > 0:
        sos = butter(2, low, btype="highpass", fs=sample_rate, output="sos")
    else:
        return noise
    return sosfilt(sos, noise)


def render_element(
    element: SoundElement,
    duration_s: float | None = None,
    sample_rate: int | None = None,
    gain: float = 1.0,
    pitch_semitones: float = 0.0,
) -> AudioData:
    """渲染为单声道 float64 AudioData；时长/音高调整属于模型变换。"""
    duration = element.duration_s if duration_s is None else float(duration_s)
    rate = element.sample_rate if sample_rate is None else int(sample_rate)
    gain = float(gain)
    pitch = float(pitch_semitones)
    if not np.isfinite([duration, gain, pitch]).all() or duration <= 0 or rate <= 0:
        raise AudioValidationError("duration、sample_rate、gain、pitch 必须是有效数值")
    frames = int(round(duration * rate))
    if frames <= 0:
        raise AudioValidationError("目标时长不足一个采样帧")
    t = np.arange(frames, dtype=np.float64) / rate
    u = t / duration
    p = element.parameters
    ratio = 2.0 ** (pitch / 12.0)

    if element.model_type == "sinusoidal":
        base = np.full(frames, float(p.get("dc_offset", 0.0)), dtype=np.float64)
        for partial in p["partials"]:
            frequency = float(partial["frequency_hz"]) * ratio
            if frequency >= rate / 2:
                raise AudioValidationError("音高变换后谐波超过 Nyquist 频率")
            phase = 2 * np.pi * frequency * t + float(partial.get("phase_rad", 0.0))
            base += float(partial["amplitude"]) * np.cos(phase)
    elif element.model_type == "sweep":
        start = float(p["start_frequency_hz"]) * ratio
        end = float(p["end_frequency_hz"]) * ratio
        if max(start, end) >= rate / 2:
            raise AudioValidationError("音高变换后扫频超过 Nyquist 频率")
        phase = 2 * np.pi * duration * (start * u + 0.5 * (end - start) * u * u)
        phase += float(p.get("phase_rad", 0.0))
        base = float(p["amplitude"]) * np.cos(phase) + float(p.get("dc_offset", 0.0))
    elif element.model_type == "noise":
        low = float(p["low_cutoff_hz"]) * ratio
        high = float(p["high_cutoff_hz"]) * ratio
        if low >= high or high >= rate / 2:
            raise AudioValidationError("音高变换后噪声频带超出 Nyquist 范围")
        noise_parameters = dict(p, low_cutoff_hz=low, high_cutoff_hz=high)
        base = _filtered_noise(frames, rate, noise_parameters)
        rms = float(np.sqrt(np.mean(base * base)))
        if rms > 1e-15:
            base = base / rms
    else:
        raise AudioValidationError(f"不支持的模型类型: {element.model_type}")

    samples = (base * _envelope(p, u) * gain).astype(np.float64)
    return AudioData(
        samples=samples,
        sample_rate_hz=rate,
        sample_format="float64",
        encoding="FLOAT",
        source_format="UDSR",
        metadata={"element_id": element.element_id, "model_type": element.model_type,
                  "representation": "parametric_approximation", "exact_equivalence": False},
    )
