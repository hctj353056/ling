# -*- coding: utf-8 -*-
"""通过 FFprobe JSON 读取媒体流元数据并保留精确时间基。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
from pathlib import Path

from .外部工具 import (
    ExternalToolError, ExternalToolNotFoundError,
    ExternalToolProcessError, ExternalToolTimeoutError,
    require_executable, run_command,
)


class MediaProbeError(RuntimeError):
    """媒体元数据探测失败。"""


class MediaProbeNotFoundError(MediaProbeError):
    """找不到 ffprobe。"""


class MediaProbeTimeoutError(MediaProbeError):
    """ffprobe 探测超时。"""


class MediaProbeOutputError(MediaProbeError):
    """ffprobe 输出无法解析或结构不符合预期。"""


@dataclass(frozen=True, slots=True)
class MediaStreamInfo:
    index: int
    codec_type: str
    codec_name: str | None
    time_base: Fraction | None
    duration: Fraction | None
    width: int | None
    height: int | None
    sample_rate_hz: int | None
    channels: int | None
    average_frame_rate: Fraction | None
    nominal_frame_rate: Fraction | None
    channel_layout: str | None = None
    frame_count: int | None = None
    start_pts: int | None = None
    start_time: Fraction | None = None
    duration_ts: int | None = None


@dataclass(frozen=True, slots=True)
class MediaInfo:
    path: Path
    format_name: str | None
    duration: Fraction | None
    streams: tuple[MediaStreamInfo, ...]

    def first_stream(self, codec_type: str) -> MediaStreamInfo | None:
        return next(
            (stream for stream in self.streams if stream.codec_type == codec_type),
            None,
        )

    def duration_for(self, codec_type: str) -> Fraction | None:
        stream = self.first_stream(codec_type)
        if stream is not None and stream.duration is not None:
            return stream.duration
        return self.duration


def _optional_fraction(value, label: str) -> Fraction | None:
    if value in (None, "", "N/A", "0/0"):
        return None
    try:
        result = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise MediaProbeOutputError(f"FFprobe {label} 格式非法：{value!r}") from exc
    if result <= 0:
        return None
    return result


def _optional_timestamp(value, label: str) -> Fraction | None:
    """解析可为零或负数的流起始时间戳。"""
    if value in (None, "", "N/A"):
        return None
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise MediaProbeOutputError(f"FFprobe {label} 格式非法：{value!r}") from exc


def _optional_decimal_fraction(value, label: str) -> Fraction | None:
    if value in (None, "", "N/A"):
        return None
    try:
        decimal_value = Decimal(str(value))
    except InvalidOperation as exc:
        raise MediaProbeOutputError(f"FFprobe {label} 格式非法：{value!r}") from exc
    if not decimal_value.is_finite() or decimal_value < 0:
        raise MediaProbeOutputError(f"FFprobe {label} 必须是有限非负数")
    return Fraction(decimal_value)


def _optional_int(value, label: str, *, positive: bool = False) -> int | None:
    if value in (None, "", "N/A"):
        return None
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise MediaProbeOutputError(f"FFprobe {label} 格式非法：{value!r}") from exc
    if result < (1 if positive else 0):
        raise MediaProbeOutputError(f"FFprobe {label} 数值非法：{value!r}")
    return result


def _stream_duration(raw_stream: dict, time_base: Fraction | None) -> Fraction | None:
    duration_ts = raw_stream.get("duration_ts")
    if duration_ts not in (None, "", "N/A") and time_base is not None:
        ticks = _optional_int(duration_ts, "duration_ts")
        if ticks is not None:
            return ticks * time_base
    return _optional_decimal_fraction(raw_stream.get("duration"), "stream duration")


def _parse_stream(raw_stream: dict, fallback_index: int) -> MediaStreamInfo:
    if not isinstance(raw_stream, dict):
        raise MediaProbeOutputError("FFprobe streams 中包含非对象项目")
    codec_type = raw_stream.get("codec_type")
    if not isinstance(codec_type, str) or not codec_type:
        raise MediaProbeOutputError("FFprobe stream 缺少 codec_type")
    index = _optional_int(raw_stream.get("index", fallback_index), "stream index")
    time_base = _optional_fraction(raw_stream.get("time_base"), "time_base")
    return MediaStreamInfo(
        index=index if index is not None else fallback_index,
        codec_type=codec_type,
        codec_name=raw_stream.get("codec_name"),
        time_base=time_base,
        duration=_stream_duration(raw_stream, time_base),
        width=_optional_int(raw_stream.get("width"), "width", positive=True),
        height=_optional_int(raw_stream.get("height"), "height", positive=True),
        sample_rate_hz=_optional_int(
            raw_stream.get("sample_rate"), "sample_rate", positive=True
        ),
        channels=_optional_int(raw_stream.get("channels"), "channels", positive=True),
        average_frame_rate=_optional_fraction(
            raw_stream.get("avg_frame_rate"), "avg_frame_rate"
        ),
        nominal_frame_rate=_optional_fraction(
            raw_stream.get("r_frame_rate"), "r_frame_rate"
        ),
        channel_layout=(
            raw_stream.get("channel_layout")
            if isinstance(raw_stream.get("channel_layout"), str) else None
        ),
        frame_count=_optional_int(
            (raw_stream.get("nb_read_frames")
             if raw_stream.get("nb_read_frames") not in (None, "", "N/A")
             else raw_stream.get("nb_frames")),
            "frame count",
        ),
        start_pts=_optional_int(raw_stream.get("start_pts"), "start_pts"),
        start_time=_optional_timestamp(raw_stream.get("start_time"), "start_time"),
        duration_ts=_optional_int(raw_stream.get("duration_ts"), "duration_ts"),
    )


def probe_media(
    path: str | Path,
    *,
    ffprobe_binary: str | Path | None = None,
    timeout: float | None = 30,
    count_frames: bool = False,
) -> MediaInfo:
    """执行 ffprobe 元数据探测；count_frames=True 时实际解码计数帧数。"""
    if not isinstance(count_frames, bool):
        raise TypeError("count_frames 必须是 bool")
    try:
        source = Path(path).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise MediaProbeError(f"媒体资源路径不可用：{path}") from exc
    if not source.is_file():
        raise MediaProbeError(f"媒体资源不是普通文件：{source}")
    try:
        executable = (
            str(ffprobe_binary) if ffprobe_binary is not None
            else require_executable("ffprobe")
        )
        command = [executable, "-v", "error"]
        if count_frames:
            command.append("-count_frames")
        command.extend(["-show_streams", "-show_format", "-of", "json", source])
        result = run_command(command, timeout=timeout)
    except ExternalToolNotFoundError as exc:
        raise MediaProbeNotFoundError("未找到 ffprobe") from exc
    except ExternalToolTimeoutError as exc:
        raise MediaProbeTimeoutError(str(exc)) from exc
    except (ExternalToolProcessError, ExternalToolError) as exc:
        raise MediaProbeError(f"ffprobe 执行失败：{exc}") from exc

    try:
        payload = json.loads(result.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MediaProbeOutputError("FFprobe 未返回有效 UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise MediaProbeOutputError("FFprobe JSON 根节点必须是对象")
    raw_streams = payload.get("streams", [])
    if not isinstance(raw_streams, list):
        raise MediaProbeOutputError("FFprobe streams 必须是数组")
    streams = tuple(_parse_stream(item, index) for index, item in enumerate(raw_streams))
    raw_format = payload.get("format") or {}
    if not isinstance(raw_format, dict):
        raise MediaProbeOutputError("FFprobe format 必须是对象")
    return MediaInfo(
        path=source,
        format_name=raw_format.get("format_name"),
        duration=_optional_decimal_fraction(raw_format.get("duration"), "format duration"),
        streams=streams,
    )
