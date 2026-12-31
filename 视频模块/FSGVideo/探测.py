# -*- coding: utf-8 -*-
"""FSGVideo 音视频源区间的 FFprobe 验证。"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from 媒体引擎 import MediaInfo, MediaProbeError, MediaStreamInfo, probe_media

from .异常 import FSGVideoResourceError
from .编译 import CompiledFSGVideo


@dataclass(frozen=True)
class SourceProbe:
    """某个 FSGVideo 资源对应的已验证媒体流信息。"""
    resource_id: int
    media_kind: str
    info: MediaInfo
    stream: MediaStreamInfo
    duration: Fraction


def validate_fsgvideo_sources(
    compiled: CompiledFSGVideo,
    *,
    ffprobe_binary: str | Path | None = None,
    timeout: float = 30,
) -> tuple[SourceProbe, ...]:
    """探测活动音频/视频资源，并验证源区间不超出实际流时长。

    静态图像和 FSGSVG 文档不交给 FFprobe。相同资源 ID 只探测一次。
    """
    if not isinstance(compiled, CompiledFSGVideo):
        raise TypeError("compiled 必须是 CompiledFSGVideo")
    event_kinds = {}
    source_intervals = {}
    for event in compiled.document.timeline.ordered_events:
        if event.kind not in {"audio", "video"}:
            continue
        previous = event_kinds.setdefault(event.resource_id, event.kind)
        if previous != event.kind:
            raise FSGVideoResourceError(
                f"资源 {event.resource_id} 被用于不同音视频流类型"
            )
        source_intervals.setdefault(event.resource_id, []).append(
            event.source_interval
        )

    results = []
    for resource_id, media_kind in sorted(event_kinds.items()):
        binding = compiled.resource_for(resource_id)
        try:
            info = probe_media(
                binding.path,
                ffprobe_binary=ffprobe_binary,
                timeout=timeout,
            )
        except MediaProbeError as exc:
            raise FSGVideoResourceError(
                f"无法探测资源 {resource_id}：{exc}"
            ) from exc
        stream = info.first_stream(media_kind)
        if stream is None:
            raise FSGVideoResourceError(
                f"资源 {resource_id} 不包含所需的 {media_kind} 流"
            )
        duration = stream.duration if stream.duration is not None else info.duration
        if duration is None or duration <= 0:
            raise FSGVideoResourceError(
                f"资源 {resource_id} 的 {media_kind} 流时长未知或为零"
            )
        for interval in source_intervals[resource_id]:
            if interval.end > duration:
                raise FSGVideoResourceError(
                    f"资源 {resource_id} 的源区间结束于 {interval.end}s，"
                    f"超过 {media_kind} 流时长 {duration}s"
                )
        results.append(SourceProbe(
            resource_id=resource_id,
            media_kind=media_kind,
            info=info,
            stream=stream,
            duration=duration,
        ))
    return tuple(results)
