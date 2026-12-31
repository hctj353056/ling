# -*- coding: utf-8 -*-
"""FSGVideo FFmpeg 执行、成品校验与原子发布。"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import ctypes
import errno
import os
from pathlib import Path
import tempfile

from 媒体引擎 import (
    ExternalToolError, FFmpegCapabilities, MediaProbeError,
    probe_media, run_command,
)

from .异常 import FSGVideoRenderError
from .探测 import SourceProbe
from .渲染计划 import RenderInput, build_ffmpeg_render_plan
from .渲染选项 import RenderOptions
from .资源准备 import PreparedFSGVideo


def _atomic_rename_no_replace(source: Path, target: Path) -> str:
    """原子发布且不覆盖目标；优先使用 renameat2(RENAME_NOREPLACE)。"""
    if os.name == "nt":
        os.rename(source, target)
        return "rename"

    renameat2 = None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
    except OSError:
        pass

    if renameat2 is not None:
        renameat2.argtypes = [
            ctypes.c_int, ctypes.c_char_p,
            ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
        ]
        renameat2.restype = ctypes.c_int
        result = renameat2(
            -100, os.fsencode(source), -100, os.fsencode(target), 1
        )
        if result == 0:
            return "renameat2_noreplace"
        error_number = ctypes.get_errno()
        if error_number == errno.EEXIST:
            raise FileExistsError(error_number, os.strerror(error_number), str(target))
        unsupported = {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP}
        if hasattr(errno, "ENOTSUP"):
            unsupported.add(errno.ENOTSUP)
        if error_number not in unsupported:
            raise OSError(error_number, os.strerror(error_number), str(target))

    # macOS/旧 Linux 等没有 renameat2 时，尝试同文件系统硬链接。
    # Android 普通应用受 SELinux 禁止硬链接，失败时由调用方明确报告。
    os.link(source, target)
    return "hardlink_noreplace"

@dataclass(frozen=True, slots=True)
class RenderResult:
    """已验证并发布的 MP4 成品摘要。"""
    output_path: Path
    duration: Fraction
    frame_count: int
    audio_sample_count: int
    file_size_bytes: int
    audio_channel_layout: str | None
    ffmpeg_version: str
    ffmpeg_license_kind: str
    ffmpeg_configuration: str
    width: int
    height: int
    frame_rate: Fraction
    sample_rate_hz: int
    render_options: RenderOptions
    inputs: tuple[RenderInput, ...]
    publication_method: str

    def to_dict(self) -> dict:
        """返回可 JSON 序列化的构建报告；不自动写入文件。"""
        options = self.render_options
        return {
            "schema_version": "fsgvideo-render-report/0.1",
            "output": {
                "path": str(self.output_path),
                "duration": {
                    "numerator": self.duration.numerator,
                    "denominator": self.duration.denominator,
                },
                "frame_count": self.frame_count,
                "audio_sample_count": self.audio_sample_count,
                    "file_size_bytes": self.file_size_bytes,
                "publication_method": self.publication_method,
            },
            "video": {
                "width": self.width,
                "height": self.height,
                "frame_rate": f"{self.frame_rate.numerator}/{self.frame_rate.denominator}",
            },
            "audio": {
                "sample_rate_hz": self.sample_rate_hz,
                "sample_count": self.audio_sample_count,
                "channel_layout": self.audio_channel_layout,
            },
            "encoding": {
                "container": options.container,
                "video_codec": options.video_codec,
                "audio_codec": options.audio_codec,
                "pixel_format": options.pixel_format,
                "crf": options.crf,
                "preset": options.preset,
                "audio_bitrate_kbps": options.audio_bitrate_kbps,
                "faststart": options.faststart,
            },
            "ffmpeg": {
                "version": self.ffmpeg_version,
                "configuration": self.ffmpeg_configuration,
                "license_kind": self.ffmpeg_license_kind,
            },
            "inputs": [
                {
                    "resource_id": item.resource_id,
                    "kind": item.kind,
                    "path": str(item.path),
                    "input_index": item.input_index,
                }
                for item in self.inputs
            ],
        }


def _validate_rendered_file(
    path: Path, plan, prepared: PreparedFSGVideo, timeout: float | None,
):
    try:
        info = probe_media(path, count_frames=True, timeout=timeout)
    except MediaProbeError as exc:
        raise FSGVideoRenderError(f"无法探测渲染成品：{exc}") from exc

    if not info.format_name or "mp4" not in info.format_name.lower():
        raise FSGVideoRenderError("渲染结果不是可识别的 MP4 容器")
    video = info.first_stream("video")
    if video is None:
        raise FSGVideoRenderError("渲染结果缺少视频流")
    document = prepared.compiled.document
    if (video.width, video.height) != (document.width, document.height):
        raise FSGVideoRenderError(
            f"成品分辨率错误：{video.width}x{video.height}，"
            f"预期 {document.width}x{document.height}"
        )
    if video.frame_count is None:
        raise FSGVideoRenderError("FFprobe 未能统计成品视频帧数")
    if video.frame_count != plan.frame_count:
        raise FSGVideoRenderError(
            f"成品帧数错误：{video.frame_count}，预期 {plan.frame_count}"
        )
    actual_rate = video.average_frame_rate or video.nominal_frame_rate
    if actual_rate != document.frame_rate:
        raise FSGVideoRenderError(
            f"成品帧率错误：{actual_rate}，预期 {document.frame_rate}"
        )
    video_duration = video.duration or info.duration
    if video_duration is None:
        raise FSGVideoRenderError("成品视频时长未知")
    frame_tolerance = 1 / document.frame_rate
    if abs(video_duration - plan.output_duration) > frame_tolerance:
        raise FSGVideoRenderError(
            f"成品视频时长错误：{video_duration}s，"
            f"预期 {plan.output_duration}s"
        )

    audio = info.first_stream("audio")
    if plan.has_audio:
        if audio is None:
            raise FSGVideoRenderError("时间轴包含音频，但成品缺少音频流")
        expected_rate = document.audio_sample_rate_hz
        if audio.sample_rate_hz != expected_rate:
            raise FSGVideoRenderError(
                f"成品音频采样率错误：{audio.sample_rate_hz}，预期 {expected_rate}"
            )
        if (
            plan.audio_channel_layout is not None
            and audio.channel_layout != plan.audio_channel_layout
        ):
            raise FSGVideoRenderError(
                f"成品声道布局错误：{audio.channel_layout}，"
                f"预期 {plan.audio_channel_layout}"
            )
        if audio.duration is None:
            raise FSGVideoRenderError("成品音频时长未知")
        # AAC 以 1024 样本为一帧；允许最多两帧编码器延迟/填充。
        audio_tolerance = Fraction(2048, expected_rate)
        if abs(audio.duration - plan.output_duration) > audio_tolerance:
            raise FSGVideoRenderError(
                f"成品音频时长偏差过大：{audio.duration}s，"
                f"预期 {plan.output_duration}s"
            )
    elif audio is not None:
        raise FSGVideoRenderError("时间轴没有音频事件，但成品意外包含音频流")

    return info


def render_fsgvideo(
    prepared: PreparedFSGVideo,
    source_probes: tuple[SourceProbe, ...],
    capabilities: FFmpegCapabilities,
    output_path: str | Path,
    options: RenderOptions | None = None,
    *,
    overwrite: bool = False,
    timeout: float | None = 600,
) -> RenderResult:
    """执行 FFmpeg 渲染；验证临时 MP4 后再原子发布到目标路径。

    默认不覆盖现有文件。优先使用 renameat2(RENAME_NOREPLACE) 原子发布；
    不支持时尝试硬链接 no-clobber，所有原子方式均不可用时明确失败。
    """
    if not isinstance(overwrite, bool):
        raise TypeError("overwrite 必须是 bool")
    if not isinstance(capabilities, FFmpegCapabilities):
        raise TypeError("capabilities 必须是 FFmpegCapabilities")
    requested_path = Path(output_path).expanduser()
    if requested_path.suffix.lower() != ".mp4":
        raise ValueError("第一版输出路径必须使用 .mp4 扩展名")
    try:
        parent = requested_path.parent.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise FSGVideoRenderError("输出目录不存在或不可访问") from exc
    if not parent.is_dir():
        raise FSGVideoRenderError("输出路径的父级不是目录")
    target = parent / requested_path.name
    if target.exists() or target.is_symlink():
        if not overwrite:
            raise FileExistsError(f"输出文件已存在，不会覆盖：{target}")

    effective_options = RenderOptions() if options is None else options
    plan = build_ffmpeg_render_plan(
        prepared, source_probes, capabilities, effective_options
    )
    try:
        with tempfile.TemporaryDirectory(
            prefix=".fsgvideo-render-", dir=parent
        ) as work_directory:
            work = Path(work_directory)
            filter_script = work / "filters.txt"
            temporary_output = work / "render.mp4"
            filter_script.write_text(plan.filter_graph, encoding="utf-8")
            command = plan.command_arguments(
                capabilities.executable, filter_script, temporary_output
            )
            try:
                run_command(command, timeout=timeout)
            except ExternalToolError as exc:
                raise FSGVideoRenderError(f"FFmpeg 渲染失败：{exc}") from exc

            if not temporary_output.is_file() or temporary_output.stat().st_size <= 0:
                raise FSGVideoRenderError("FFmpeg 未生成有效的临时 MP4 文件")
            verified_info = _validate_rendered_file(
                temporary_output, plan, prepared, timeout
            )
            verified_audio = verified_info.first_stream("audio")
            actual_audio_layout = (
                verified_audio.channel_layout if verified_audio is not None else None
            )
            size_bytes = temporary_output.stat().st_size

            try:
                if overwrite:
                    os.replace(temporary_output, target)
                    publication_method = "replace"
                else:
                    publication_method = _atomic_rename_no_replace(
                        temporary_output, target
                    )
            except FileExistsError:
                raise FileExistsError(f"输出文件已存在，不会覆盖：{target}") from None
            except OSError as exc:
                raise FSGVideoRenderError(
                    f"无法原子发布 MP4；renameat2(RENAME_NOREPLACE) 执行失败，"
                    f"硬链接回退也未成功。未降级为非原子复制；请检查目标目录/文件系统。"
                    f"Android 11+ 通常提供 Bionic renameat2；详情：{exc}"
                ) from exc

    except (FSGVideoRenderError, FileExistsError):
        raise
    except (OSError, RuntimeError) as exc:
        raise FSGVideoRenderError(f"渲染工作目录或文件操作失败：{exc}") from exc

    return RenderResult(
        output_path=target,
        duration=plan.output_duration,
        frame_count=plan.frame_count,
        audio_sample_count=plan.sample_count if plan.has_audio else 0,
        file_size_bytes=size_bytes,
        audio_channel_layout=actual_audio_layout,
        ffmpeg_version=capabilities.version,
        ffmpeg_license_kind=capabilities.license_kind,
        ffmpeg_configuration=capabilities.configuration,
        width=prepared.compiled.document.width,
        height=prepared.compiled.document.height,
        frame_rate=prepared.compiled.document.frame_rate,
        sample_rate_hz=prepared.compiled.document.audio_sample_rate_hz,
        render_options=effective_options,
        inputs=plan.inputs,
        publication_method=publication_method,
    )
