# -*- coding: utf-8 -*-
"""跨媒体共享时间轴中间表示（IR）；只描述事件，不执行媒体处理。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal


def _time_value(value, label: str) -> Fraction:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{label} 必须使用 Fraction、Decimal 或 int，不能使用 float")
    if isinstance(value, Fraction):
        result = value
    elif isinstance(value, Decimal):
        result = Fraction(value)
    elif isinstance(value, int):
        result = Fraction(value, 1)
    else:
        raise TypeError(f"{label} 类型不受支持")
    if result < 0:
        raise ValueError(f"{label} 不能为负数")
    return result


@dataclass(frozen=True, slots=True)
class TimeInterval:
    """左闭右开时间区间 [start, end)，单位为秒。"""
    start: Fraction
    end: Fraction

    def __post_init__(self):
        start = _time_value(self.start, "start")
        end = _time_value(self.end, "end")
        if end <= start:
            raise ValueError("时间区间必须满足 end > start")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class MediaEvent:
    """所有媒体事件共有的身份、成品时间和轨道顺序。"""
    resource_id: int
    timeline_interval: TimeInterval
    track_id: str
    order: int

    def __post_init__(self):
        if (isinstance(self.resource_id, bool) or not isinstance(self.resource_id, int)
                or self.resource_id < 0):
            raise ValueError("resource_id 必须是非负整数")
        if not isinstance(self.timeline_interval, TimeInterval):
            raise TypeError("timeline_interval 必须是 TimeInterval")
        if not isinstance(self.track_id, str) or not self.track_id.strip():
            raise ValueError("track_id 必须是非空字符串")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError("事件 order 必须是非负整数")

    @property
    def kind(self) -> str:
        raise NotImplementedError("请使用具体媒体事件类型")


@dataclass(frozen=True, slots=True)
class AudioEvent(MediaEvent):
    """音频事件；第一版不支持变速，源区间时长等于成品区间时长。"""
    source_interval: TimeInterval
    gain: Decimal = Decimal("1")

    def __post_init__(self):
        MediaEvent.__post_init__(self)
        if not isinstance(self.source_interval, TimeInterval):
            raise TypeError("source_interval 必须是 TimeInterval")
        if self.source_interval.duration != self.timeline_interval.duration:
            raise ValueError("第一版不支持变速：音频源区间与成品区间时长必须相等")
        gain = self.gain if isinstance(self.gain, Decimal) else Decimal(str(self.gain))
        if not gain.is_finite() or gain < 0:
            raise ValueError("gain 必须是有限的非负数")
        object.__setattr__(self, "gain", gain)

    @property
    def kind(self) -> str:
        return "audio"


@dataclass(frozen=True, slots=True)
class VideoEvent(MediaEvent):
    """视频片段事件；第一版不支持变速。"""
    source_interval: TimeInterval

    def __post_init__(self):
        MediaEvent.__post_init__(self)
        if not isinstance(self.source_interval, TimeInterval):
            raise TypeError("source_interval 必须是 TimeInterval")
        if self.source_interval.duration != self.timeline_interval.duration:
            raise ValueError("第一版不支持变速：视频源区间与成品区间时长必须相等")

    @property
    def kind(self) -> str:
        return "video"


@dataclass(frozen=True, slots=True)
class ImageEvent(MediaEvent):
    """静态栅格图像事件；持续时间只由成品时间轴定义。"""

    @property
    def kind(self) -> str:
        return "image"


@dataclass(frozen=True, slots=True)
class SvgEvent(MediaEvent):
    """静态 FSGSVG 场景事件；动画语义留待后续扩展。"""

    @property
    def kind(self) -> str:
        return "svg"


@dataclass(frozen=True, slots=True)
class TimelineTrack:
    """音频或视觉轨道；order 独立于资源 ID。"""
    track_id: str
    kind: Literal["audio", "visual"]
    order: int
    events: tuple[MediaEvent, ...]

    def __post_init__(self):
        if not isinstance(self.track_id, str) or not self.track_id.strip():
            raise ValueError("track_id 必须是非空字符串")
        if self.kind not in {"audio", "visual"}:
            raise ValueError("轨道 kind 只允许 audio 或 visual")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError("轨道 order 必须是非负整数")
        if not isinstance(self.events, tuple):
            raise TypeError("events 必须是 tuple")
        for event in self.events:
            if not isinstance(event, MediaEvent):
                raise TypeError("轨道事件必须是 MediaEvent")
            if event.track_id != self.track_id:
                raise ValueError("事件 track_id 必须与所属轨道一致")
            if self.kind == "audio" and not isinstance(event, AudioEvent):
                raise ValueError("audio 轨道只能包含 AudioEvent")
            if self.kind == "visual" and not isinstance(
                event, (VideoEvent, ImageEvent, SvgEvent)
            ):
                raise ValueError("visual 轨道只能包含 VideoEvent/ImageEvent/SvgEvent")


@dataclass(frozen=True, slots=True)
class MediaTimeline:
    """已展开的跨媒体时间轴；不负责调度、混音、合成或编码。"""
    duration: Fraction
    tracks: tuple[TimelineTrack, ...]
    frame_rate: Fraction | None = None
    audio_sample_rate_hz: int | None = None

    def __post_init__(self):
        duration = _time_value(self.duration, "duration")
        if duration <= 0:
            raise ValueError("timeline duration 必须大于 0")
        object.__setattr__(self, "duration", duration)
        if not isinstance(self.tracks, tuple):
            raise TypeError("tracks 必须是 tuple")
        if any(not isinstance(track, TimelineTrack) for track in self.tracks):
            raise TypeError("tracks 中的每项必须是 TimelineTrack")
        track_ids = [track.track_id for track in self.tracks]
        if len(track_ids) != len(set(track_ids)):
            raise ValueError("track_id 必须唯一")
        if self.frame_rate is not None:
            frame_rate = _time_value(self.frame_rate, "frame_rate")
            if frame_rate <= 0:
                raise ValueError("frame_rate 必须大于 0")
            object.__setattr__(self, "frame_rate", frame_rate)
        if self.audio_sample_rate_hz is not None and (
            isinstance(self.audio_sample_rate_hz, bool)
            or not isinstance(self.audio_sample_rate_hz, int)
            or self.audio_sample_rate_hz <= 0
        ):
            raise ValueError("audio_sample_rate_hz 必须是正整数")
        for track in self.tracks:
            for event in track.events:
                if event.timeline_interval.end > duration:
                    raise ValueError("事件不能超出 MediaTimeline.duration")


    @property
    def ordered_events(self) -> tuple[MediaEvent, ...]:
        """按轨道层级和轨道内显式顺序返回事件；开始时间用于同序时稳定排序。"""
        result = []
        for track in sorted(self.tracks, key=lambda item: (item.order, item.track_id)):
            result.extend(sorted(
                track.events,
                key=lambda event: (
                    event.order,
                    event.timeline_interval.start,
                    event.resource_id,
                ),
            ))
        return tuple(result)
