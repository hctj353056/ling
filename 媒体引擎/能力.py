# -*- coding: utf-8 -*-
"""系统 FFmpeg 版本、许可证、编码器、封装器和滤镜能力探测。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .外部工具 import (
    ExternalToolError, ExternalToolNotFoundError,
    require_executable, run_command,
)


class FFmpegError(RuntimeError):
    """FFmpeg 能力探测或调用错误。"""


class FFmpegNotFoundError(FFmpegError):
    """系统中找不到 ffmpeg。"""


class FFmpegCapabilityError(FFmpegError):
    """当前 FFmpeg 构建不支持请求的能力。"""


_ENCODER_LINE = re.compile(r"^([A-Z.]{6})\s+([A-Za-z0-9_]+)\s+")
_MUXER_LINE = re.compile(r"^([.DEd]{1,3})\s+([A-Za-z0-9_,]+)\s+")
_FILTER_LINE = re.compile(r"^([A-Z.]{1,6})\s+([A-Za-z0-9_]+)\s+")


@dataclass(frozen=True, slots=True)
class FFmpegCapabilities:
    executable: str
    version: str
    configuration: str
    license_text: str
    license_kind: str
    encoders: frozenset[str]
    muxers: frozenset[str]
    filters: frozenset[str]

    def require_encoder(self, name: str) -> None:
        if name not in self.encoders:
            raise FFmpegCapabilityError(f"当前 FFmpeg 不支持编码器：{name}")

    def require_muxer(self, name: str) -> None:
        if name not in self.muxers:
            raise FFmpegCapabilityError(f"当前 FFmpeg 不支持封装器：{name}")

    def require_filter(self, name: str) -> None:
        if name not in self.filters:
            raise FFmpegCapabilityError(f"当前 FFmpeg 不支持滤镜：{name}")


def _parse_named_capabilities(output: str, pattern: re.Pattern) -> frozenset[str]:
    names = set()
    for line in output.splitlines():
        match = pattern.match(line.strip())
        if match:
            names.add(match.group(2))
    return frozenset(names)


def parse_encoder_list(output: str) -> frozenset[str]:
    return _parse_named_capabilities(output, _ENCODER_LINE)


def parse_muxer_list(output: str) -> frozenset[str]:
    return _parse_named_capabilities(output, _MUXER_LINE)


def parse_filter_list(output: str) -> frozenset[str]:
    return _parse_named_capabilities(output, _FILTER_LINE)


def _license_kind(license_text: str) -> str:
    if "GNU Lesser General Public License" in license_text:
        return "LGPL"
    if "GNU General Public License" in license_text:
        return "GPL"
    if "nonfree" in license_text.lower():
        return "nonfree"
    return "unknown"


def query_ffmpeg_capabilities(
    *,
    ffmpeg_binary: str | Path | None = None,
    timeout: float = 30,
) -> FFmpegCapabilities:
    """读取当前系统 FFmpeg 构建能力；不下载或安装任何程序。"""
    try:
        executable = (
            str(ffmpeg_binary) if ffmpeg_binary is not None
            else require_executable("ffmpeg")
        )
    except ExternalToolNotFoundError as exc:
        raise FFmpegNotFoundError("未找到 ffmpeg") from exc

    try:
        version_result = run_command([executable, "-version"], timeout=timeout)
        license_result = run_command([executable, "-L"], timeout=timeout)
        encoder_result = run_command(
            [executable, "-hide_banner", "-encoders"], timeout=timeout
        )
        muxer_result = run_command(
            [executable, "-hide_banner", "-muxers"], timeout=timeout
        )
        filter_result = run_command(
            [executable, "-hide_banner", "-filters"], timeout=timeout
        )
    except ExternalToolError as exc:
        raise FFmpegError(f"读取 FFmpeg 能力失败：{exc}") from exc

    def output_text(result):
        stdout = result.stdout.decode("utf-8", errors="replace")
        stderr = result.stderr.decode("utf-8", errors="replace")
        return stdout + "\n" + stderr

    version_text = output_text(version_result)
    license_text = output_text(license_result)
    encoder_text = output_text(encoder_result)
    muxer_text = output_text(muxer_result)
    filter_text = output_text(filter_result)
    version_line = next(
        (line for line in version_text.splitlines()
         if line.startswith("ffmpeg version ")),
        None,
    )
    if version_line is None:
        raise FFmpegError("FFmpeg -version 输出格式无法识别")
    configuration = next(
        (line.partition(":")[2].strip()
         for line in version_text.splitlines() if line.startswith("configuration:")),
        "",
    )
    encoders = parse_encoder_list(encoder_text)
    muxers = parse_muxer_list(muxer_text)
    filters = parse_filter_list(filter_text)
    if not encoders or not muxers or not filters:
        raise FFmpegError(
            "FFmpeg 能力列表为空或无法解析："
            f"encoders={len(encoders)}, muxers={len(muxers)}, filters={len(filters)}"
        )
    return FFmpegCapabilities(
        executable=executable,
        version=version_line,
        configuration=configuration,
        license_text=license_text,
        license_kind=_license_kind(license_text),
        encoders=encoders,
        muxers=muxers,
        filters=filters,
    )
