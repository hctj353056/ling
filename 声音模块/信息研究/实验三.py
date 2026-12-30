# -*- coding: utf-8 -*-
"""实验三：Independent/C0/C1 多信号族可复现合成扫描。"""
from __future__ import annotations

import platform
import tempfile
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import scipy

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError
from 信息研究.切比雪夫 import fit_piecewise_chebyshev, save_chebyshev_model


SIGNAL_FAMILIES = (
    "harmonic", "sweep", "amplitude_modulated",
    "piecewise_change", "pulse_train", "random_noise",
)


def generate_synthetic_signal(
    family: str, sample_rate: int = 8000, duration: float = 0.5, seed: int = 2026
) -> tuple[np.ndarray, dict[str, Any]]:
    if family not in SIGNAL_FAMILIES:
        raise AudioValidationError(f"未知合成信号族：{family}")
    if isinstance(sample_rate, bool) or int(sample_rate) != sample_rate or sample_rate < 4000:
        raise AudioValidationError("sample_rate 必须是至少 4000 Hz 的整数")
    if not np.isfinite(duration) or duration <= 0.1:
        raise AudioValidationError("duration 必须大于 0.1 秒")
    rate = int(sample_rate)
    count = int(round(rate * duration))
    t = np.arange(count, dtype=np.float64) / rate
    rng = np.random.default_rng(int(seed))

    if family == "harmonic":
        samples = (
            0.42*np.cos(2*np.pi*220*t)
            + 0.23*np.cos(2*np.pi*440*t+0.3)
            + 0.12*np.sin(2*np.pi*880*t+0.7)
        )
        parameters = {"frequencies_hz": [220, 440, 880], "kind": "stationary harmonic"}
    elif family == "sweep":
        end = min(1500.0, rate*0.42)
        start = 120.0
        phase = 2*np.pi*(start*t+0.5*(end-start)/duration*t*t)
        samples = 0.5*np.cos(phase)
        parameters = {"start_frequency_hz": start, "end_frequency_hz": end, "kind": "linear chirp"}
    elif family == "amplitude_modulated":
        envelope = 0.55 + 0.4*np.sin(2*np.pi*3*t)
        samples = envelope*np.cos(2*np.pi*440*t)
        parameters = {"carrier_hz": 440, "modulator_hz": 3, "kind": "amplitude modulation"}
    elif family == "piecewise_change":
        split = count//2
        samples = np.empty(count, dtype=np.float64)
        samples[:split] = 0.45*np.sin(2*np.pi*260*t[:split])
        samples[split:] = 0.3 + 0.4*np.sin(2*np.pi*620*t[split:]+0.8)
        parameters = {"change_time_seconds": split/rate, "kind": "piecewise frequency and offset change"}
    elif family == "pulse_train":
        samples = np.zeros(count, dtype=np.float64)
        pulse_times = np.arange(0.08, duration-0.02, 0.1)
        for onset in pulse_times:
            center = int(round(onset*rate))
            radius = max(2, int(round(0.0015*rate)))
            axis = np.arange(-radius, radius+1)
            pulse = np.exp(-0.5*(axis/max(radius/3,1))**2)
            left, right = center-radius, center+radius+1
            if left >= 0 and right <= count:
                samples[left:right] += 0.85*pulse
        parameters = {"pulse_times_seconds": pulse_times.tolist(), "kind": "gaussian pulse train"}
    else:
        samples = rng.normal(0.0, 0.2, count)
        parameters = {"distribution": "normal", "mean": 0.0, "standard_deviation": 0.2, "seed": int(seed)}
    return samples.astype(np.float64), parameters


def _positive_values(values: Iterable[float], name: str) -> tuple[float, ...]:
    result = tuple(float(value) for value in values)
    if not result or any(not np.isfinite(value) or value <= 0 for value in result):
        raise AudioValidationError(f"{name} 必须是非空正有限数值序列")
    return result


def run_synthetic_continuity_experiment(
    sample_rate: int = 8000,
    duration: float = 0.5,
    segment_seconds: Iterable[float] = (0.005, 0.01, 0.02),
    degrees: Iterable[int] = (3, 5, 9),
    seed: int = 2026,
) -> dict[str, Any]:
    """在六类可控信号上执行相同配置的 Independent/C0/C1 对照。"""
    segments = _positive_values(segment_seconds, "segment_seconds")
    degree_values = tuple(int(value) for value in degrees)
    if not degree_values or any(value < 0 for value in degree_values):
        raise AudioValidationError("degrees 必须是非空非负整数序列")
    if isinstance(sample_rate, bool) or int(sample_rate) != sample_rate or sample_rate < 4000:
        raise AudioValidationError("sample_rate 必须是至少 4000 Hz 的整数")
    if not np.isfinite(duration) or duration <= 0.1:
        raise AudioValidationError("duration 必须大于 0.1 秒")

    cases = []
    aggregate: dict[str, dict[str, list[float]]] = {
        mode: {"relative_rmse": [], "max_abs_value_jump": [],
               "max_abs_derivative_jump_per_second": [], "fit_seconds": [],
               "reconstruction_seconds": [], "model_bytes": []}
        for mode in ("independent", "C0", "C1")
    }
    by_family: dict[str, dict[str, Any]] = {}
    for family_index, family in enumerate(SIGNAL_FAMILIES):
        family_seed = int(seed) + family_index
        samples, signal_parameters = generate_synthetic_signal(
            family, int(sample_rate), float(duration), family_seed
        )
        audio = AudioData(
            samples, int(sample_rate), sample_format="float64",
            encoding="FLOAT", source_format="synthetic",
            metadata={"signal_family": family, "seed": family_seed},
        )
        family_cases = []
        for segment in segments:
            for degree in degree_values:
                config_results = {}
                for mode in ("independent", "C0", "C1"):
                    try:
                        _, model, metrics = fit_piecewise_chebyshev(
                            audio, segment, degree, continuity=mode
                        )
                        with tempfile.TemporaryDirectory() as temp_dir:
                            saved = save_chebyshev_model(
                                Path(temp_dir)/"model.npz", model,
                                source={"signal_family": family, "seed": family_seed,
                                        "segment_seconds": segment, "degree": degree},
                            )
                        metrics = {**metrics, "model_bytes": int(saved["bytes"])}
                        config_results[mode] = {"status": "success", **metrics}
                        for key in aggregate[mode]:
                            aggregate[mode][key].append(float(metrics[key]))
                    except Exception as exc:
                        config_results[mode] = {
                            "status": "failed",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                case = {
                    "signal_family": family,
                    "seed": family_seed,
                    "signal_parameters": signal_parameters,
                    "sample_rate_hz": int(sample_rate),
                    "sample_count": len(samples),
                    "duration_seconds": len(samples)/int(sample_rate),
                    "segment_seconds": segment,
                    "degree": degree,
                    "modes": config_results,
                }
                cases.append(case)
                family_cases.append(case)

        by_family[family] = {}
        for mode in ("independent", "C0", "C1"):
            values = [
                case["modes"][mode]["relative_rmse"]
                for case in family_cases
                if case["modes"][mode]["status"] == "success"
            ]
            jumps = [
                case["modes"][mode]["max_abs_value_jump"]
                for case in family_cases
                if case["modes"][mode]["status"] == "success"
            ]
            by_family[family][mode] = {
                "successful_cases": len(values),
                "median_relative_rmse": float(np.median(values)) if values else None,
                "median_max_abs_value_jump": float(np.median(jumps)) if jumps else None,
            }

        paired = [
            case for case in family_cases
            if all(case["modes"][mode]["status"] == "success"
                   for mode in ("independent", "C0", "C1"))
        ]
        relative_comparisons = {}
        for mode in ("C0", "C1"):
            deltas = {
                "relative_rmse": [], "max_abs_value_jump": [],
                "max_abs_derivative_jump_per_second": [],
                "fit_seconds": [], "model_bytes": [],
            }
            ratios = {
                "relative_rmse": [], "fit_seconds": [], "model_bytes": [],
            }
            for case in paired:
                baseline = case["modes"]["independent"]
                candidate = case["modes"][mode]
                for key in deltas:
                    deltas[key].append(candidate[key] - baseline[key])
                for key in ratios:
                    ratios[key].append(candidate[key] / max(abs(baseline[key]), 1e-15))
            relative_comparisons[mode] = {
                "paired_cases": len(paired),
                "median_deltas": {
                    key: float(np.median(values)) if values else None
                    for key, values in deltas.items()
                },
                "median_ratios": {
                    key: float(np.median(values)) if values else None
                    for key, values in ratios.items()
                },
            }
        by_family[family]["relative_to_independent"] = relative_comparisons

    summary = {}
    for mode, values in aggregate.items():
        summary[mode] = {
            "successful_cases": len(values["relative_rmse"]),
            **{
                f"median_{key}": float(np.median(items)) if items else None
                for key, items in values.items()
            },
        }
    return {
        "experiment": "UDSR experiment 3: Independent vs C0 vs C1",
        "schema_version": "udsr-continuity-experiment/0.0.1",
        "software": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
        },
        "sample_rate_hz": int(sample_rate),
        "duration_seconds": float(duration),
        "segment_seconds": list(segments),
        "degrees": list(degree_values),
        "base_seed": int(seed),
        "signal_families": list(SIGNAL_FAMILIES),
        "comparison_rule": "same generated samples, sample rate, segmentation, degree and metric for all modes",
        "summary_by_mode": summary,
        "summary_by_signal_family": by_family,
        "case_count": len(cases),
        "failure_count": sum(
            1 for case in cases for mode in case["modes"].values()
            if mode["status"] != "success"
        ),
        "cases": cases,
        "interpretation_boundary": "该实验只比较数值拟合、边界连续性、模型大小和计算成本；不直接推断听觉质量，也不代表真实录音分布。",
    }
