# -*- coding: utf-8 -*-
"""跨媒体共享的外部工具执行层。"""

from .探测 import (
    MediaInfo, MediaProbeError, MediaProbeNotFoundError,
    MediaProbeOutputError, MediaProbeTimeoutError, MediaStreamInfo,
    probe_media,
)
from .时间轴 import (
    AudioEvent, ImageEvent, MediaEvent, MediaTimeline,
    SvgEvent, TimeInterval, TimelineTrack, VideoEvent,
)
from .时间基 import (
    MediaTimeGrid, build_media_time_grid, ceil_fraction,
    duration_to_frame_count, duration_to_sample_count,
    fraction_gcd, frame_index_at_or_after, frame_pts,
    parse_frame_rate, parse_media_time, sample_index_at_or_after,
    sample_pts,
)
from .外部工具 import (
    ExternalToolError, ExternalToolNotFoundError,
    ExternalToolProcessError, ExternalToolTimeoutError,
    find_executable, require_executable, run_command,
)

__all__ = [
    "ExternalToolError", "ExternalToolNotFoundError",
    "ExternalToolProcessError", "ExternalToolTimeoutError",
    "find_executable", "require_executable", "run_command",
    "MediaTimeGrid", "build_media_time_grid", "ceil_fraction",
    "duration_to_frame_count", "duration_to_sample_count", "fraction_gcd",
    "frame_index_at_or_after", "frame_pts", "parse_frame_rate",
    "parse_media_time", "sample_index_at_or_after", "sample_pts",
    "AudioEvent", "ImageEvent", "MediaEvent", "MediaTimeline",
    "MediaInfo", "MediaProbeError", "MediaProbeNotFoundError",
    "MediaProbeOutputError", "MediaProbeTimeoutError", "MediaStreamInfo",
    "probe_media",
    "SvgEvent", "TimeInterval", "TimelineTrack", "VideoEvent",
]
