# -*- coding: utf-8 -*-
"""FSGVideo 0.1 安全解析与统一 Timeline IR 构建。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from 媒体引擎 import (
    AudioEvent, ImageEvent, MediaTimeline, SvgEvent, TimeInterval,
    TimelineTrack, VideoEvent, parse_frame_rate, parse_media_time,
)

from .异常 import FSGVideoError, FSGVideoSecurityError


MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_TRACKS = 256
MAX_EVENTS = 100_000
MAX_WIDTH = 8192
MAX_HEIGHT = 8192
MAX_PIXELS = 40_000_000

_INTEGER_RE = re.compile(r"(?:0|[1-9][0-9]*)\\Z")
_POSITIVE_INTEGER_RE = re.compile(r"[1-9][0-9]*\\Z")
_TRACK_ID_RE = re.compile(r"[^\\s\\x00-\\x1f]{1,128}\\Z")
_BACKGROUND_RE = re.compile(r"#[0-9A-Fa-f]{6}\\Z")
_SAMPLE_RATE_RE = re.compile(r"([1-9][0-9]*)Hz\\Z")

_ROOT_ATTRS = {
    "版本", "索引表", "宽", "高", "帧率", "音频采样率", "时长", "背景",
}
_TRACK_ATTRS = {"编号", "类型", "顺序"}
_EVENT_ATTRS = {
    "音频": {"素材号", "源开始", "源结束", "开始", "响度", "顺序"},
    "视频": {"素材号", "源开始", "源结束", "开始", "顺序"},
    "图像": {"素材号", "开始", "结束", "顺序"},
    "矢量场景": {"素材号", "开始", "结束", "顺序"},
}


@dataclass(frozen=True)
class FSGVideoDocument:
    """通过结构验证的 FSGVideo 文档及其时间轴 IR。"""
    index_address: str
    width: int
    height: int
    frame_rate: Fraction
    audio_sample_rate_hz: int
    duration: Fraction
    background: str
    timeline: MediaTimeline
    resource_ids: tuple[int, ...]
    resource_types: tuple[tuple[int, str], ...]


def _parse_integer(value: str, label: str, *, positive: bool = False) -> int:
    pattern = _POSITIVE_INTEGER_RE if positive else _INTEGER_RE
    if not pattern.fullmatch(value):
        raise FSGVideoError(f"{label} 必须是规范十进制整数：{value!r}")
    return int(value)


def _parse_sample_rate(value: str) -> int:
    match = _SAMPLE_RATE_RE.fullmatch(value)
    if not match:
        raise FSGVideoError("音频采样率必须写作 48000Hz 这样的正整数 Hz")
    return int(match.group(1))


def _parse_gain(value: str | None) -> Decimal:
    if value is None:
        return Decimal("1")
    try:
        gain = Decimal(value)
    except InvalidOperation as exc:
        raise FSGVideoError(f"响度格式非法：{value!r}") from exc
    if not gain.is_finite() or gain < 0:
        raise FSGVideoError("响度必须是有限的非负数")
    return gain


def _event_time(element, name: str) -> Fraction:
    try:
        return parse_media_time(element.attrib[name])
    except (KeyError, TypeError, ValueError) as exc:
        raise FSGVideoError(f"事件缺少或包含非法时间属性 {name}") from exc


def _parse_event(element, track_id: str, duration: Fraction):
    kind = element.tag
    if kind not in _EVENT_ATTRS:
        raise FSGVideoSecurityError(f"不支持的轨道事件：{kind!r}")
    unknown = set(element.attrib) - _EVENT_ATTRS[kind]
    required = _EVENT_ATTRS[kind] - ({"响度"} if kind == "音频" else set())
    missing = required - set(element.attrib)
    if unknown:
        raise FSGVideoSecurityError(f"{kind} 存在未知属性：{sorted(unknown)}")
    if missing:
        raise FSGVideoError(f"{kind} 缺少必需属性：{sorted(missing)}")
    if len(element):
        raise FSGVideoSecurityError(f"{kind} 不允许包含子元素")
    if element.text and element.text.strip():
        raise FSGVideoSecurityError(f"{kind} 不允许包含文本")

    resource_id = _parse_integer(element.attrib["素材号"], "素材号")
    order = _parse_integer(element.attrib["顺序"], "事件顺序")
    timeline_start = _event_time(element, "开始")

    if kind in {"音频", "视频"}:
        source_start = _event_time(element, "源开始")
        source_end = _event_time(element, "源结束")
        if source_end <= source_start:
            raise FSGVideoError("源结束必须大于源开始")
        event_duration = source_end - source_start
        target_end = timeline_start + event_duration
        if timeline_start >= duration:
            return None, resource_id
        clipped_end = min(target_end, duration)
        clipped_source_end = source_start + (clipped_end - timeline_start)
        timeline_interval = TimeInterval(timeline_start, clipped_end)
        source_interval = TimeInterval(source_start, clipped_source_end)
        if kind == "音频":
            event = AudioEvent(
                resource_id, timeline_interval, track_id, order,
                source_interval, _parse_gain(element.attrib.get("响度")),
            )
        else:
            event = VideoEvent(
                resource_id, timeline_interval, track_id, order, source_interval
            )
        return event, resource_id

    target_end = _event_time(element, "结束")
    if target_end <= timeline_start:
        raise FSGVideoError("结束必须大于开始")
    if timeline_start >= duration:
        return None, resource_id
    timeline_interval = TimeInterval(timeline_start, min(target_end, duration))
    if kind == "图像":
        return ImageEvent(resource_id, timeline_interval, track_id, order), resource_id
    return SvgEvent(resource_id, timeline_interval, track_id, order), resource_id


def parse_fsgvideo(xml_text: str) -> FSGVideoDocument:
    """安全解析 FSGVideo 0.1 并生成跨媒体 Timeline IR。"""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise FSGVideoError("FSGVideo 输入不能为空")
    if len(xml_text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise FSGVideoSecurityError(f"FSGVideo 输入超过 {MAX_SOURCE_BYTES} bytes")
    try:
        root = ET.fromstring(xml_text)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise FSGVideoSecurityError(f"FSGVideo XML 解析失败或包含不安全结构：{exc}") from exc
    if root.tag != "fsgvideo":
        raise FSGVideoError("根节点必须是无命名空间的 <fsgvideo>")
    if set(root.attrib) != _ROOT_ATTRS:
        raise FSGVideoError(
            f"fsgvideo 根属性必须恰好为：{sorted(_ROOT_ATTRS)}"
        )
    if root.attrib["版本"] != "0.1":
        raise FSGVideoError(f"不支持的 FSGVideo 版本：{root.attrib['版本']!r}")
    index_address = root.attrib["索引表"]
    if not index_address.startswith("本地:"):
        raise FSGVideoSecurityError("第一版只允许本地:相对路径索引表")

    width = _parse_integer(root.attrib["宽"], "宽", positive=True)
    height = _parse_integer(root.attrib["高"], "高", positive=True)
    if width > MAX_WIDTH or height > MAX_HEIGHT or width * height > MAX_PIXELS:
        raise FSGVideoSecurityError("画布尺寸或总像素数超过上限")
    frame_rate = parse_frame_rate(root.attrib["帧率"])
    sample_rate = _parse_sample_rate(root.attrib["音频采样率"])
    duration = parse_media_time(root.attrib["时长"])
    if duration <= 0:
        raise FSGVideoError("成品时长必须大于 0")
    background = root.attrib["背景"]
    if not _BACKGROUND_RE.fullmatch(background):
        raise FSGVideoError("背景必须是 #RRGGBB 不透明颜色")

    if root.text and root.text.strip():
        raise FSGVideoSecurityError("fsgvideo 根节点不允许混入文本")
    if len(root) > MAX_TRACKS:
        raise FSGVideoSecurityError("轨道数量超过上限")

    tracks = []
    track_ids = set()
    track_orders = {"音频": set(), "视觉": set()}
    resource_ids = []
    resource_types = {}
    total_events = 0

    for track_element in root:
        if track_element.tag != "轨道":
            raise FSGVideoSecurityError(f"根节点不允许出现 {track_element.tag!r}")
        if set(track_element.attrib) != _TRACK_ATTRS:
            raise FSGVideoError("轨道属性必须恰好为 编号、类型、顺序")
        track_id = track_element.attrib["编号"]
        if not _TRACK_ID_RE.fullmatch(track_id):
            raise FSGVideoError(f"轨道编号格式非法：{track_id!r}")
        if track_id in track_ids:
            raise FSGVideoError(f"轨道编号重复：{track_id}")
        track_ids.add(track_id)
        track_kind = track_element.attrib["类型"]
        if track_kind not in {"音频", "视觉"}:
            raise FSGVideoError("轨道类型只允许 音频 或 视觉")
        track_order = _parse_integer(track_element.attrib["顺序"], "轨道顺序")
        if track_order in track_orders[track_kind]:
            raise FSGVideoError(f"{track_kind}轨道顺序重复：{track_order}")
        track_orders[track_kind].add(track_order)
        if track_element.text and track_element.text.strip():
            raise FSGVideoSecurityError("轨道节点不允许混入文本")

        events = []
        event_orders = set()
        for event_element in track_element:
            total_events += 1
            if total_events > MAX_EVENTS:
                raise FSGVideoSecurityError("事件总数超过上限")
            allowed = {"音频"} if track_kind == "音频" else {"视频", "图像", "矢量场景"}
            if event_element.tag not in allowed:
                raise FSGVideoSecurityError(
                    f"{track_kind}轨道不允许出现 {event_element.tag!r}"
                )
            event, resource_id = _parse_event(event_element, track_id, duration)
            resource_ids.append(resource_id)
            expected_type = {
                "音频": "audio", "视频": "video", "图像": "image",
                "矢量场景": "document",
            }[event_element.tag]
            previous_type = resource_types.setdefault(resource_id, expected_type)
            if previous_type != expected_type:
                raise FSGVideoError(
                    f"同一资源编号 {resource_id} 被用于不同媒体类型"
                )
            event_order = _parse_integer(event_element.attrib["顺序"], "事件顺序")
            if event_order in event_orders:
                raise FSGVideoError(f"轨道 {track_id} 的事件顺序重复：{event_order}")
            event_orders.add(event_order)
            if event is not None:
                events.append(event)
            if event_element.tail and event_element.tail.strip():
                raise FSGVideoSecurityError("事件节点之间不允许混入文本")

        tracks.append(TimelineTrack(
            track_id=track_id,
            kind="audio" if track_kind == "音频" else "visual",
            order=track_order,
            events=tuple(events),
        ))
        if track_element.tail and track_element.tail.strip():
            raise FSGVideoSecurityError("轨道节点之间不允许混入文本")

    timeline = MediaTimeline(
        duration=duration,
        tracks=tuple(tracks),
        frame_rate=frame_rate,
        audio_sample_rate_hz=sample_rate,
    )
    return FSGVideoDocument(
        index_address=index_address,
        width=width,
        height=height,
        frame_rate=frame_rate,
        audio_sample_rate_hz=sample_rate,
        duration=duration,
        background=background,
        timeline=timeline,
        resource_ids=tuple(dict.fromkeys(resource_ids)),
        resource_types=tuple(sorted(resource_types.items())),
    )
