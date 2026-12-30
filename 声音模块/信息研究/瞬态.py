# -*- coding: utf-8 -*-
"""基于 STFT 正谱通量的瞬态候选检测与周期估计。"""
from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import fftconvolve, find_peaks, stft

from 核心.异常 import AudioValidationError
from 核心.数据模型 import AudioData


def detect_transients(
    audio: AudioData, count: int = 16, min_spacing_seconds: float = 0.12
) -> dict[str, Any]:
    if not isinstance(audio, AudioData) or audio.channels != 1:
        raise AudioValidationError("瞬态检测需要单声道 AudioData")
    x = audio.samples[:,0].astype(np.float64,copy=False)
    rate = audio.sample_rate_hz
    if len(x) < 2048:
        raise AudioValidationError("瞬态检测至少需要 2048 帧")
    if isinstance(count,bool) or int(count)!=count or not 1<=count<=128:
        raise AudioValidationError("count 必须是 1–128 的整数")
    if not np.isfinite(min_spacing_seconds) or min_spacing_seconds<=0:
        raise AudioValidationError("min_spacing_seconds 必须是正有限数值")

    nperseg=min(1024,len(x))
    noverlap=(nperseg*3)//4
    hop=nperseg-noverlap
    frequencies,times,spectrum=stft(
        x,fs=rate,window="hann",nperseg=nperseg,noverlap=noverlap,
        nfft=max(2048,nperseg*2),boundary=None,padded=False,
    )
    magnitude=np.abs(spectrum)
    flux=np.sqrt(np.sum(np.maximum(np.diff(magnitude,axis=1),0.0)**2,axis=0))
    onset_times=times[1:]
    if len(flux)<3:
        raise AudioValidationError("STFT 帧数不足，无法检测瞬态")
    width=min(101,len(flux) if len(flux)%2 else len(flux)-1)
    width=max(3,width)
    if width%2==0:
        width-=1
    baseline=median_filter(flux,size=width,mode="reflect")
    mad=median_filter(np.abs(flux-baseline),size=width,mode="reflect")
    robust=(flux-baseline)/(1.4826*mad+1e-12)
    frame_rate=rate/hop
    peaks,_=find_peaks(
        robust,height=4.0,prominence=2.0,
        distance=max(1,int(round(min_spacing_seconds*frame_rate))),
    )
    if len(peaks)>128:
        peaks=peaks[np.argsort(robust[peaks])[-128:]]
    peaks=np.sort(peaks)
    strongest=peaks[np.argsort(robust[peaks])[-min(int(count),len(peaks)):]] if len(peaks) else []
    strongest=np.sort(strongest)

    period_candidates=[]
    if len(peaks)>=3:
        train=np.zeros(len(flux),dtype=np.float64)
        train[peaks]=np.maximum(robust[peaks],0.0)
        centered=train-np.mean(train)
        ac=fftconvolve(centered,centered[::-1],mode="full")[len(centered)-1:]
        if ac[0]>0:
            ac=ac/ac[0]
        min_lag=max(1,int(round(0.20*frame_rate)))
        max_lag=min(len(ac)-1,int(round(2.0*frame_rate)))
        if max_lag>min_lag:
            region=ac[min_lag:max_lag+1]
            candidates,_=find_peaks(region)
            if len(candidates):
                candidates=candidates[np.argsort(region[candidates])[::-1][:3]]
                for candidate in candidates:
                    lag=int(candidate+min_lag)
                    interval=lag/frame_rate
                    period_candidates.append({
                        "interval_seconds":interval,
                        "candidate_bpm":60.0/interval,
                        "autocorrelation_strength":float(ac[lag]),
                    })

    items=[{
        "time_seconds":float(onset_times[index]),
        "strength":float(robust[index]),
        "spectral_flux":float(flux[index]),
    } for index in strongest]
    return {
        "method":"STFT positive spectral flux + local median/MAD peak detection",
        "sample_rate_hz":int(rate),
        "frame_rate_hz":float(frame_rate),
        "hop_samples":int(hop),
        "candidate_count":int(len(peaks)),
        "period_candidates":period_candidates,
        "events":items,
        "classification_boundary":"瞬态候选不是已确认鼓点、撞击或节拍；需要试听/人工复核。",
    }
