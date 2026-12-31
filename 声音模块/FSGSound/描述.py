# -*- coding: utf-8 -*-
"""FSGSound 声音时间轴描述语言的解析、校验与事件展开。

本模块只生成时间轴计划，不擅自决定多轨混音、声道映射或重采样策略。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import re
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from typing import Mapping

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError


时间文本 = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(s|ms)?$", re.IGNORECASE)
根属性 = {"索引表", "时长"}
素材属性 = {"素材号", "声明", "取样开始", "取样结束", "开始", "响度"}
周期属性 = 素材属性 | {"结束", "间隔", "模式"}
周期模式 = {"播放结束后", "固定播放间隔"}
最大事件数 = 100_000


def parse_time(value: str) -> Decimal:
    """解析秒/毫秒；裸数只允许表示零，返回以秒为单位的 Decimal。"""
    if not isinstance(value, str):
        raise AudioValidationError("时间必须是文本")
    match = 时间文本.fullmatch(value.strip())
    if not match:
        raise AudioValidationError(f"非法时间：{value!r}；请使用 2s、500ms 或 0")
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation as exc:
        raise AudioValidationError(f"非法时间：{value!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise AudioValidationError("时间必须是有限的非负数")
    unit = (match.group(2) or "").lower()
    if not unit and amount != 0:
        raise AudioValidationError("非零时间必须带 s 或 ms 单位")
    if unit == "ms":
        amount /= Decimal(1000)
    return amount


def _decimal_attribute(element: ET.Element, name: str, default: str) -> Decimal:
    raw = element.attrib.get(name, default)
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise AudioValidationError(f"属性 {name} 必须是数字") from exc
    if not value.is_finite() or value < 0:
        raise AudioValidationError(f"属性 {name} 必须是有限的非负数")
    return value


@dataclass(frozen=True, slots=True)
class FSGItem:
    """一条素材声明及其播放/周期调度规则。"""
    kind: str
    asset_id: int
    declared_duration: Decimal
    trim_start: Decimal
    trim_end: Decimal
    start: Decimal
    gain: Decimal
    schedule_end: Decimal | None = None
    interval: Decimal | None = None
    interval_mode: str | None = None

    @property
    def requested_clip_duration(self) -> Decimal:
        return self.trim_end - self.trim_start


@dataclass(frozen=True, slots=True)
class FSGDescription:
    """解析后的 FSG 时间轴描述。"""
    index_address: str

    @property
    def asset_root(self) -> str:
        """兼容旧读取接口；该值现表示索引表地址，而非素材目录。"""
        return self.index_address
    duration: Decimal
    items: tuple[FSGItem, ...]


@dataclass(frozen=True, slots=True)
class TimelineEvent:
    """一个实际展开的播放事件。时间均以秒表示。"""
    asset_id: int
    event_index: int
    start: Decimal
    source_start_frame: int
    source_end_frame: int
    source_sample_rate_hz: int
    source_duration: Decimal
    audible_duration: Decimal
    end: Decimal
    gain: Decimal
    truncated: bool


@dataclass(frozen=True, slots=True)
class TimelinePlan:
    """时间轴计划；silence_intervals 是无事件覆盖的静音区间。"""
    duration: Decimal
    events: tuple[TimelineEvent, ...]
    silence_intervals: tuple[tuple[Decimal, Decimal], ...]


def parse_fsg(xml_text: str) -> FSGDescription:
    """解析 XML 风格 FSG 文本并执行结构、属性和取样区间校验。"""
    try:
        root = ET.fromstring(xml_text)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise AudioValidationError(f"FSG XML 解析失败或包含不安全 XML 结构：{exc}") from exc
    if root.tag != "fsg":
        raise AudioValidationError("根节点必须是 <fsg>")
    unknown_root = set(root.attrib) - 根属性
    if unknown_root:
        raise AudioValidationError(f"<fsg> 存在未知属性：{sorted(unknown_root)}")
    if "时长" not in root.attrib or "索引表" not in root.attrib:
        raise AudioValidationError("<fsg> 必须声明 索引表 和 时长")
    if not root.attrib["索引表"].strip():
        raise AudioValidationError("<fsg> 的索引表地址不能为空")
    if not root.attrib["索引表"].startswith("本地:"):
        raise AudioValidationError("第一版 FSGSound 只支持本地索引表地址（本地:相对路径）")
    duration = parse_time(root.attrib["时长"])
    if duration <= 0:
        raise AudioValidationError("FSG 总时长必须大于 0")

    items: list[FSGItem] = []
    for element in root:
        if element.tag not in {"素材", "周期"}:
            raise AudioValidationError(f"不支持的节点：<{element.tag}>")
        if len(element) or (element.text and element.text.strip()):
            raise AudioValidationError(f"<{element.tag}> 不允许嵌套节点或文本内容")
        allowed = 素材属性 if element.tag == "素材" else 周期属性
        unknown = set(element.attrib) - allowed
        if unknown:
            raise AudioValidationError(
                f"<{element.tag}> 存在未知属性：{sorted(unknown)}"
            )
        required = {"素材号", "声明"}
        if element.tag == "周期":
            required |= {"开始", "结束", "间隔", "模式"}
        missing = required - set(element.attrib)
        if missing:
            raise AudioValidationError(
                f"<{element.tag}> 缺少必要属性：{sorted(missing)}"
            )
        try:
            asset_id = int(element.attrib["素材号"])
        except ValueError as exc:
            raise AudioValidationError("素材号必须是非负整数") from exc
        if asset_id < 0:
            raise AudioValidationError("素材号必须是非负整数")

        declared = parse_time(element.attrib["声明"])
        if declared <= 0:
            raise AudioValidationError("素材声明时长必须大于 0")
        trim_start = parse_time(element.attrib.get("取样开始", "0"))
        trim_end = parse_time(element.attrib.get("取样结束", element.attrib["声明"]))
        if trim_start >= trim_end or trim_end > declared:
            raise AudioValidationError(
                "取样区间必须满足 0 <= 取样开始 < 取样结束 <= 声明时长"
            )
        start = parse_time(element.attrib.get("开始", "0"))
        gain = _decimal_attribute(element, "响度", "1")

        if element.tag == "素材":
            item = FSGItem(
                "素材", asset_id, declared, trim_start, trim_end, start, gain,
            )
        else:
            schedule_end = parse_time(element.attrib["结束"])
            interval = parse_time(element.attrib["间隔"])
            mode = element.attrib["模式"]
            if schedule_end <= start:
                raise AudioValidationError("周期结束时间必须晚于开始时间")
            if interval <= 0:
                raise AudioValidationError("周期间隔必须大于 0")
            if mode not in 周期模式:
                raise AudioValidationError(
                    f"未知周期模式 {mode!r}；支持：{sorted(周期模式)}"
                )
            item = FSGItem(
                "周期", asset_id, declared, trim_start, trim_end, start, gain,
                schedule_end, interval, mode,
            )
        items.append(item)

    return FSGDescription(root.attrib["索引表"], duration, tuple(items))


def _ceil_sample_index(seconds: Decimal, sample_rate_hz: int) -> int:
    return int((seconds * sample_rate_hz).to_integral_value(rounding=ROUND_CEILING))


def _asset_clip(item: FSGItem, audio: AudioData) -> tuple[int, int, Decimal]:
    actual_duration = Decimal(audio.frames) / Decimal(audio.sample_rate_hz)
    tolerance = Decimal(1) / Decimal(audio.sample_rate_hz)
    if abs(item.declared_duration - actual_duration) > tolerance:
        raise AudioValidationError(
            f"素材 {item.asset_id} 的声明时长 {item.declared_duration}s "
            f"与实际时长 {actual_duration}s 不符（容差一个采样周期）"
        )
    start_frame = _ceil_sample_index(item.trim_start, audio.sample_rate_hz)
    end_frame = _ceil_sample_index(item.trim_end, audio.sample_rate_hz)
    if end_frame > audio.frames and item.trim_end - actual_duration <= tolerance:
        end_frame = audio.frames
    if start_frame >= end_frame or end_frame > audio.frames:
        raise AudioValidationError(f"素材 {item.asset_id} 的取样区间映射后无效")
    clip_duration = Decimal(end_frame - start_frame) / Decimal(audio.sample_rate_hz)
    return start_frame, end_frame, clip_duration


def _silence_intervals(
    duration: Decimal, events: tuple[TimelineEvent, ...]
) -> tuple[tuple[Decimal, Decimal], ...]:
    intervals = sorted((event.start, event.end) for event in events if event.end > event.start)
    silence: list[tuple[Decimal, Decimal]] = []
    cursor = Decimal(0)
    for start, end in intervals:
        if start > cursor:
            silence.append((cursor, start))
        if end > cursor:
            cursor = end
    if cursor < duration:
        silence.append((cursor, duration))
    return tuple(silence)


def compile_timeline(
    description: FSGDescription,
    assets: Mapping[int, AudioData],
) -> TimelinePlan:
    """核对素材真实时长并展开事件；不执行混音或重采样。"""
    events: list[TimelineEvent] = []
    for item in description.items:
        if item.asset_id not in assets:
            raise AudioValidationError(f"缺少素材 {item.asset_id}")
        audio = assets[item.asset_id]
        source_start, source_end, clip_duration = _asset_clip(item, audio)

        def append_event(start: Decimal, event_index: int) -> None:
            if start >= description.duration:
                return
            end = start + clip_duration
            audible_end = min(end, description.duration)
            events.append(TimelineEvent(
                asset_id=item.asset_id,
                event_index=event_index,
                start=start,
                source_start_frame=source_start,
                source_end_frame=source_end,
                source_sample_rate_hz=audio.sample_rate_hz,
                source_duration=clip_duration,
                audible_duration=audible_end - start,
                end=audible_end,
                gain=item.gain,
                truncated=end > description.duration,
            ))

        if item.kind == "素材":
            append_event(item.start, 0)
            continue

        assert item.schedule_end is not None
        assert item.interval is not None
        assert item.interval_mode is not None
        cursor = item.start
        event_index = 0
        while cursor < item.schedule_end and cursor < description.duration:
            if len(events) >= 最大事件数:
                raise AudioValidationError(
                    f"周期展开超过安全上限 {最大事件数} 个事件"
                )
            append_event(cursor, event_index)
            event_index += 1
            if item.interval_mode == "播放结束后":
                cursor += clip_duration + item.interval
            else:
                cursor += item.interval

    ordered = tuple(sorted(events, key=lambda event: (event.start, event.asset_id, event.event_index)))
    return TimelinePlan(
        duration=description.duration,
        events=ordered,
        silence_intervals=_silence_intervals(description.duration, ordered),
    )
