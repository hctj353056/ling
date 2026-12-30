# -*- coding: utf-8 -*-
"""历史 unit-sound/0.0.3 候选模型拟合器。

拟合结果是参数近似。模型不存逐样本残差，因此不提供精确重建保证。
"""
from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks, stft

from 核心.异常 import AudioValidationError
from 核心.数据模型 import AudioData
from .单位模型 import SoundElement
from .合成 import render_element


def _validate_input(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim == 2 and x.shape[1] == 1:
        x = x[:, 0]
    if x.ndim != 1 or len(x) < 8 or not np.isfinite(x).all():
        raise AudioValidationError("拟合输入必须是一维、至少 8 帧且全部有限的音频")
    if isinstance(sample_rate, bool) or int(sample_rate) != sample_rate or sample_rate <= 0:
        raise AudioValidationError("sample_rate 必须是正整数")
    return x


def _envelope(x: np.ndarray, sample_rate: int, points: int,
              reference: np.ndarray | None = None) -> dict[str, Any]:
    if points < 2 or points > len(x):
        raise AudioValidationError("envelope_points 必须位于 [2, 输入帧数]")
    us = np.linspace(0.0, 1.0, points)
    half_window = max(1, int(round(len(x) / (points - 1) / 2)))
    values = []
    for u in us:
        center = int(round(u * (len(x) - 1)))
        start, end = max(0, center-half_window), min(len(x), center+half_window+1)
        segment = x[start:end]
        rms = float(np.sqrt(np.mean(segment * segment)))
        if reference is not None:
            ref = reference[start:end]
            ref_rms = float(np.sqrt(np.mean(ref * ref)))
            rms = float(np.clip(rms / (ref_rms + 1e-12), 0.0, 4.0))
        values.append(rms)
    smoothed = gaussian_filter1d(np.asarray(values, dtype=np.float64), sigma=0.45)
    return {
        "u": us.tolist(), "values": smoothed.tolist(),
        "kind": "relative_gain" if reference is not None else "rms",
        "interpolation": "linear", "time_normalization": "u=t/T",
        "analysis_window_s": len(x) / sample_rate / max(points-1, 1),
    }


def _metrics(original: np.ndarray, reconstructed: np.ndarray) -> dict[str, Any]:
    residual = original - reconstructed
    source_rms = float(np.sqrt(np.mean(original * original)))
    residual_rms = float(np.sqrt(np.mean(residual * residual)))
    correlation = 0.0
    if np.std(original) > 1e-15 and np.std(reconstructed) > 1e-15:
        correlation = float(np.corrcoef(original, reconstructed)[0, 1])
    return {
        "representation": "parametric_approximation",
        "exact_equivalence": False,
        "rmse": residual_rms,
        "nrmse": residual_rms / (source_rms + 1e-15),
        "snr_db": float(20*np.log10((source_rms+1e-15)/(residual_rms+1e-15))),
        "correlation": correlation,
        "source_rms": source_rms,
        "residual_rms": residual_rms,
        "residual_representation": "未建模残差；参数模型不保存逐样本残差",
    }


def _finalize(x: np.ndarray, rate: int, element_id: str, model_type: str,
              parameters: dict[str, Any], source: dict[str, Any] | None) -> SoundElement:
    element = SoundElement(
        element_id=element_id, model_type=model_type, sample_rate=rate,
        duration_s=len(x)/rate, parameters=parameters, source=source or {},
    )
    rebuilt = render_element(element).samples[:, 0]
    element.metrics = _metrics(x, rebuilt)
    return element


def _dominant_frequencies(x: np.ndarray, rate: int, count: int) -> list[float]:
    centered = x - np.mean(x)
    nfft = 1 << int(np.ceil(np.log2(max(4096, len(x)*4))))
    spectrum = np.abs(np.fft.rfft(centered*np.hanning(len(x)), n=nfft))
    frequencies = np.fft.rfftfreq(nfft, 1/rate)
    df = rate/nfft
    valid = (frequencies >= 20) & (frequencies < rate*0.45)
    peaks, _ = find_peaks(spectrum, distance=max(1, int(round(20/df))))
    peaks = peaks[valid[peaks]] if len(peaks) else np.flatnonzero(valid)
    if not len(peaks):
        return [min(440.0, rate*0.25)]
    ranked = peaks[np.argsort(spectrum[peaks])[::-1]]
    found: list[float] = []
    for index in ranked:
        if index == 0 or index >= len(spectrum)-1:
            continue
        left, center, right = np.log(spectrum[index-1:index+2]+1e-20)
        denom = left - 2*center + right
        delta = 0.5*(left-right)/denom if abs(denom)>1e-15 else 0.0
        frequency = float((index+np.clip(delta,-0.5,0.5))*df)
        if all(abs(frequency-old)>12 for old in found):
            found.append(frequency)
        if len(found) >= count:
            break
    return sorted(found or [min(440.0, rate*0.25)])


def fit_sinusoidal(x: np.ndarray, sample_rate: int, element_id: str,
                   max_partials: int = 6, envelope_points: int = 17,
                   source: dict[str, Any] | None = None) -> SoundElement:
    x = _validate_input(x, sample_rate)
    t = np.arange(len(x), dtype=np.float64)/sample_rate
    frequencies = _dominant_frequencies(x, sample_rate, max_partials)
    columns = [np.ones(len(x), dtype=np.float64)]
    for f in frequencies:
        columns.extend([np.cos(2*np.pi*f*t), np.sin(2*np.pi*f*t)])
    design = np.column_stack(columns)
    coefficients, *_ = np.linalg.lstsq(design, x, rcond=None)
    base = design @ coefficients
    partials = []
    for i, f in enumerate(frequencies):
        cosine, sine = float(coefficients[1+2*i]), float(coefficients[2+2*i])
        partials.append({"frequency_hz": f, "amplitude": float(np.hypot(cosine,sine)),
                         "phase_rad": float(np.arctan2(-sine,cosine))})
    params = {"partials": partials, "dc_offset": float(coefficients[0]),
              "envelope": _envelope(x, sample_rate, envelope_points, base)}
    return _finalize(x, sample_rate, element_id, "sinusoidal", params, source)


def fit_sweep(x: np.ndarray, sample_rate: int, element_id: str,
              envelope_points: int = 17,
              source: dict[str, Any] | None = None) -> SoundElement:
    x = _validate_input(x, sample_rate)
    duration = len(x)/sample_rate
    nperseg = min(1024, len(x))
    freqs, times, spectrum = stft(
        x, fs=sample_rate, window="hann", nperseg=nperseg,
        noverlap=max(0, int(nperseg*0.75)), nfft=max(2048,nperseg*4),
        boundary=None, padded=False,
    )
    valid = (freqs >= 20) & (freqs < sample_rate*0.45)
    if not np.any(valid) or spectrum.shape[1] < 2:
        raise AudioValidationError("输入不足以估计扫频轨迹")
    selected = freqs[valid]
    track = selected[np.argmax(np.abs(spectrum[valid]), axis=0)]
    if len(track) >= 3:
        width = min(5, len(track) if len(track)%2 else len(track)-1)
        track = median_filter(track, size=width, mode="nearest")
    slope, intercept = np.polyfit(times, track, 1)
    f0 = float(np.clip(intercept, 20, sample_rate*0.45))
    f1 = float(np.clip(intercept+slope*duration, 20, sample_rate*0.45))
    t = np.arange(len(x), dtype=np.float64)/sample_rate
    phase = 2*np.pi*(f0*t + 0.5*(f1-f0)/duration*t*t)
    design = np.column_stack([np.ones(len(x)), np.cos(phase), np.sin(phase)])
    coefficients, *_ = np.linalg.lstsq(design, x, rcond=None)
    cosine, sine = float(coefficients[1]), float(coefficients[2])
    base = design @ coefficients
    params = {
        "start_frequency_hz": f0, "end_frequency_hz": f1,
        "amplitude": float(np.hypot(cosine,sine)),
        "phase_rad": float(np.arctan2(-sine,cosine)),
        "dc_offset": float(coefficients[0]),
        "frequency_law": "f(u)=f_start+(f_end-f_start)*u",
        "envelope": _envelope(x, sample_rate, envelope_points, base),
    }
    return _finalize(x, sample_rate, element_id, "sweep", params, source)


def fit_noise(x: np.ndarray, sample_rate: int, element_id: str,
              envelope_points: int = 17, seed: int = 42,
              source: dict[str, Any] | None = None) -> SoundElement:
    x = _validate_input(x, sample_rate)
    nfft = 1 << int(np.ceil(np.log2(max(4096,len(x)*2))))
    magnitude = np.abs(np.fft.rfft(x*np.hanning(len(x)),n=nfft))
    frequencies = np.fft.rfftfreq(nfft,1/sample_rate)
    valid = frequencies >= 20
    frequencies, weights = frequencies[valid], magnitude[valid]+1e-20
    if not len(frequencies):
        raise AudioValidationError("输入频谱没有可用频带")
    cumulative = np.cumsum(weights)/np.sum(weights)
    low = float(np.interp(0.03,cumulative,frequencies))
    high = float(np.interp(0.97,cumulative,frequencies))
    high = min(high, sample_rate*0.49)
    low = min(low, high*0.5)
    centroid = float(np.sum(frequencies*weights)/np.sum(weights))
    params = {
        "noise_seed": int(seed), "low_cutoff_hz": low,
        "high_cutoff_hz": high, "spectral_centroid_hz": centroid,
        "distribution": "deterministic-seeded gaussian noise, Butterworth order=2",
        "envelope": _envelope(x,sample_rate,envelope_points),
    }
    return _finalize(x,sample_rate,element_id,"noise",params,source)


def fit_element(audio: AudioData | np.ndarray, sample_rate: int | None = None,
                element_id: str = "element", *,
                source: dict[str, Any] | None = None,
                models: tuple[str, ...] = ("sinusoidal","sweep","noise")) -> tuple[SoundElement, dict[str, Any]]:
    """拟合候选模型并按原采样网格 NRMSE 选择；返回选中模型及候选指标。"""
    if isinstance(audio, AudioData):
        x = audio.samples
        if x.shape[1] != 1:
            raise AudioValidationError("单位声音拟合当前只接受单声道；请显式下混")
        rate = audio.sample_rate_hz
        source = source or {"source_format": audio.source_format, **dict(audio.metadata)}
    else:
        if sample_rate is None:
            raise AudioValidationError("ndarray 输入必须提供 sample_rate")
        x, rate = audio, sample_rate
    x = _validate_input(x, rate)
    if not element_id or not isinstance(element_id,str):
        raise AudioValidationError("element_id 不能为空")
    seed = int.from_bytes(hashlib.sha256(element_id.encode("utf-8")).digest()[:4],"little")
    fitters = {
        "sinusoidal": lambda: fit_sinusoidal(x,rate,element_id,source=source),
        "sweep": lambda: fit_sweep(x,rate,element_id,source=source),
        "noise": lambda: fit_noise(x,rate,element_id,seed=seed,source=source),
    }
    if not models or any(name not in fitters for name in models):
        raise AudioValidationError("models 只能包含 sinusoidal、sweep、noise")
    elements, candidates = {}, {}
    for name in models:
        try:
            element = fitters[name]()
            elements[name] = element
            candidates[name] = element.metrics
        except (ValueError, np.linalg.LinAlgError, FloatingPointError) as exc:
            candidates[name] = {"error": f"{type(exc).__name__}: {exc}"}
    if not elements:
        raise AudioValidationError("所有候选模型均拟合失败")
    selected = min(elements, key=lambda key: elements[key].metrics["nrmse"])
    result = elements[selected]
    result.metrics["selection"] = {
        "selected_model": selected,
        "metric": "minimum_nrmse_on_original_sample_grid",
    }
    # 只嵌入候选指标快照，避免选中模型的 metrics 反向引用自身形成循环。
    result.metrics["candidates"] = {
        name: dict(metrics) for name, metrics in candidates.items()
    }
    return result, candidates
