# -*- coding: utf-8 -*-
"""跨媒体统一有理数时间基与采样/帧网格换算。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import math
import re


_TIME_RE = re.compile(r"((?:\d+(?:\.\d*)?|\.\d+))(ms|s)?\Z", re.IGNORECASE)
_RATE_RE = re.compile(
    r"(?:(\d+)(?:/(\d+))?|((?:\d+(?:\.\d*)?|\.\d+)))fps\Z",
    re.IGNORECASE,
)


def _positive_fraction(value, label: str) -> Fraction:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{label} 必须使用 int、Decimal 或 Fraction，不能使用 float")
    if isinstance(value, Fraction):
        result = value
    elif isinstance(value, Decimal):
        result = Fraction(value)
    elif isinstance(value, int):
        result = Fraction(value, 1)
    else:
        raise TypeError(f"{label} 类型不受支持")
    if result <= 0:
        raise ValueError(f"{label} 必须大于 0")
    return result


def _nonnegative_fraction(value, label: str) -> Fraction:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{label} 必须使用 int、Decimal 或 Fraction，不能使用 float")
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


def parse_media_time(value: str) -> Fraction:
    """解析 2s、500ms、0 等时间文本，返回精确秒数。"""
    if not isinstance(value, str):
        raise TypeError("时间必须是文本")
    match = _TIME_RE.fullmatch(value.strip())
    if not match:
        raise ValueError(f"非法时间：{value!r}；请使用 2s、500ms 或 0")
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation as exc:
        raise ValueError(f"非法时间：{value!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("时间必须是有限的非负数")
    unit = (match.group(2) or "").lower()
    if not unit and amount != 0:
        raise ValueError("非零时间必须带 s 或 ms 单位")
    if unit == "ms":
        amount /= Decimal(1000)
    return Fraction(amount)


def parse_frame_rate(value: str) -> Fraction:
    """解析 30fps、29.97fps 或 30000/1001fps，返回精确帧/秒。"""
    if not isinstance(value, str):
        raise TypeError("帧率必须是文本")
    match = _RATE_RE.fullmatch(value.strip())
    if not match:
        raise ValueError("帧率格式非法；请使用 30fps 或 30000/1001fps")
    numerator, denominator, decimal_rate = match.groups()
    if decimal_rate is not None:
        try:
            result = Fraction(Decimal(decimal_rate))
        except InvalidOperation as exc:
            raise ValueError(f"帧率格式非法：{value!r}") from exc
    else:
        numerator_value = int(numerator)
        denominator_value = int(denominator or "1")
        if denominator_value == 0:
            raise ValueError("帧率分母不能为 0")
        result = Fraction(numerator_value, denominator_value)
    if result <= 0:
        raise ValueError("帧率必须大于 0")
    return result


def ceil_fraction(value: Fraction) -> int:
    """对 Fraction 做精确向上取整，不经过 float。"""
    if not isinstance(value, Fraction):
        raise TypeError("value 必须是 Fraction")
    return -(-value.numerator // value.denominator)


def fraction_gcd(left: Fraction, right: Fraction) -> Fraction:
    """两个正有理数的最大公约数。"""
    a = _positive_fraction(left, "left")
    b = _positive_fraction(right, "right")
    common_denominator = math.lcm(a.denominator, b.denominator)
    a_numerator = a.numerator * (common_denominator // a.denominator)
    b_numerator = b.numerator * (common_denominator // b.denominator)
    return Fraction(math.gcd(a_numerator, b_numerator), common_denominator)


@dataclass(frozen=True, slots=True)
class MediaTimeGrid:
    """音频采样网格与视频帧网格共享的精确时间基。"""
    frame_rate: Fraction
    sample_rate_hz: int
    time_base: Fraction
    frame_ticks: int
    sample_ticks: int

    @property
    def ffmpeg_time_base(self) -> str:
        return f"{self.time_base.numerator}/{self.time_base.denominator}"


def build_media_time_grid(
    frame_rate: Fraction | int,
    sample_rate_hz: int,
) -> MediaTimeGrid:
    """计算可同时精确表示每帧和每个音频样本的公共时间基。"""
    rate = _positive_fraction(frame_rate, "frame_rate")
    if (isinstance(sample_rate_hz, bool) or not isinstance(sample_rate_hz, int)
            or sample_rate_hz <= 0):
        raise ValueError("sample_rate_hz 必须是正整数")
    frame_period = 1 / rate
    sample_period = Fraction(1, sample_rate_hz)
    time_base = fraction_gcd(frame_period, sample_period)
    frame_ticks = frame_period / time_base
    sample_ticks = sample_period / time_base
    if frame_ticks.denominator != 1 or sample_ticks.denominator != 1:
        raise ArithmeticError("公共时间基未能整除帧周期和采样周期")
    return MediaTimeGrid(
        frame_rate=rate,
        sample_rate_hz=sample_rate_hz,
        time_base=time_base,
        frame_ticks=frame_ticks.numerator,
        sample_ticks=sample_ticks.numerator,
    )


def frame_index_at_or_after(time_seconds: Fraction, frame_rate: Fraction | int) -> int:
    """返回时间点之后第一个不早于该时间的帧索引。"""
    time_value = _nonnegative_fraction(time_seconds, "time_seconds")
    rate = _positive_fraction(frame_rate, "frame_rate")
    return ceil_fraction(time_value * rate)


def sample_index_at_or_after(time_seconds: Fraction, sample_rate_hz: int) -> int:
    """返回时间点之后第一个不早于该时间的样本索引。"""
    time_value = _nonnegative_fraction(time_seconds, "time_seconds")
    if (isinstance(sample_rate_hz, bool) or not isinstance(sample_rate_hz, int)
            or sample_rate_hz <= 0):
        raise ValueError("sample_rate_hz 必须是正整数")
    return ceil_fraction(time_value * sample_rate_hz)


def duration_to_frame_count(duration_seconds: Fraction, frame_rate: Fraction | int) -> int:
    """按左闭右开时间区间计算覆盖时长所需帧数。"""
    return frame_index_at_or_after(duration_seconds, frame_rate)


def duration_to_sample_count(duration_seconds: Fraction, sample_rate_hz: int) -> int:
    """按左闭右开时间区间计算覆盖时长所需样本数。"""
    return sample_index_at_or_after(duration_seconds, sample_rate_hz)


def frame_pts(frame_index: int, grid: MediaTimeGrid) -> int:
    if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
        raise ValueError("frame_index 必须是非负整数")
    return frame_index * grid.frame_ticks


def sample_pts(sample_index: int, grid: MediaTimeGrid) -> int:
    if isinstance(sample_index, bool) or not isinstance(sample_index, int) or sample_index < 0:
        raise ValueError("sample_index 必须是非负整数")
    return sample_index * grid.sample_ticks
