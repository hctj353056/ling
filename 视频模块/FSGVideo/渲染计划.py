# -*- coding: utf-8 -*-
"""将 FSGVideo 时间轴编译为 FFmpeg 输入参数与 filter graph。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

from 共同构架 import (
    FFmpegCapabilities, ceil_fraction, duration_to_frame_count,
    duration_to_sample_count,
)

from .异常 import FSGVideoError, FSGVideoResourceError
from .探测 import SourceProbe
from .渲染选项 import RenderOptions
from .资源准备 import PreparedFSGVideo


@dataclass(frozen=True, slots=True)
class RenderInput:
    """一个去重后的 FFmpeg 输入。"""
    resource_id: int
    kind: str
    path: Path
    input_index: int


@dataclass(frozen=True, slots=True)
class FFmpegRenderPlan:
    """不可变的 FFmpeg 渲染计划；构建本对象不会启动外部进程。"""
    input_arguments: tuple[str, ...]
    filter_graph: str
    output_arguments: tuple[str, ...]
    output_duration: Fraction
    frame_count: int
    sample_count: int
    has_audio: bool
    audio_channel_layout: str | None
    inputs: tuple[RenderInput, ...]

    def command_arguments(
        self,
        ffmpeg_binary: str | Path,
        filter_script_path: str | Path,
        output_path: str | Path,
    ) -> tuple[str, ...]:
        """生成不经 shell 的完整 argv；滤镜图与资源路径分离。"""
        binary = str(ffmpeg_binary)
        script = str(filter_script_path)
        output = str(output_path)
        if not binary or not script or not output:
            raise ValueError("FFmpeg、滤镜脚本和输出路径不能为空")
        arguments = [
            binary, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            *self.input_arguments,
            "-filter_complex_script", script,
            "-map", "[vout]",
        ]
        if self.has_audio:
            arguments.extend(["-map", "[aout]"])
        arguments.extend([
            *self.output_arguments,
            "-t", _seconds(self.output_duration),
            "-map_metadata", "-1",
            "-map_chapters", "-1",
            "-f", "mp4",
            output,
        ])
        return tuple(arguments)


def _fraction_expression(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"({value.numerator}/{value.denominator})"


def _seconds(value: Fraction) -> str:
    """将有理秒数转换为 24 位有效小数；误差远低于音频采样周期。"""
    with localcontext() as context:
        context.prec = 24
        decimal_value = Decimal(value.numerator) / Decimal(value.denominator)
    result = format(decimal_value, "f")
    if "." in result:
        result = result.rstrip("0").rstrip(".")
    return result or "0"


def _gain(value: Decimal) -> str:
    return format(value, "f")


def _resource_kind(event) -> str:
    return {
        "audio": "audio",
        "video": "video",
        "image": "image",
        "svg": "image",
    }[event.kind]


def _effective_channel_layout(stream) -> str | None:
    layout = stream.channel_layout
    if isinstance(layout, str) and layout.strip().lower() not in {"", "unknown", "unspecified"}:
        return layout.strip().lower()
    # FFmpeg 对单声道/双声道流的默认布局分别是 mono/stereo。
    return {1: "mono", 2: "stereo"}.get(stream.channels)


def _validate_audio_layout(probes: dict[int, SourceProbe], resource_ids: set[int]):
    if not resource_ids:
        return None
    streams = [probes[resource_id].stream for resource_id in sorted(resource_ids)]
    layouts = [_effective_channel_layout(stream) for stream in streams]
    if len(resource_ids) == 1:
        return layouts[0]
    channels = {stream.channels for stream in streams}
    if None in channels or len(channels) != 1:
        raise FSGVideoError("多音频源的声道数未知或不一致；第一版不自动下混")
    if None in layouts or len(set(layouts)) != 1:
        raise FSGVideoError("多音频源的声道布局未知或不一致；第一版拒绝猜测混音映射")
    return layouts[0]


def build_ffmpeg_render_plan(
    prepared: PreparedFSGVideo,
    source_probes: tuple[SourceProbe, ...],
    capabilities: FFmpegCapabilities,
    options: RenderOptions | None = None,
) -> FFmpegRenderPlan:
    """构建可复核的 FFmpeg 渲染计划，不执行 FFmpeg。"""
    if not isinstance(prepared, PreparedFSGVideo):
        raise TypeError("prepared 必须是 PreparedFSGVideo")
    if not isinstance(source_probes, tuple) or any(
        not isinstance(item, SourceProbe) for item in source_probes
    ):
        raise TypeError("source_probes 必须是 SourceProbe 元组")
    if not isinstance(capabilities, FFmpegCapabilities):
        raise TypeError("capabilities 必须是 FFmpegCapabilities")
    if options is None:
        options = RenderOptions()
    if not isinstance(options, RenderOptions):
        raise TypeError("options 必须是 RenderOptions")

    document = prepared.compiled.document
    timeline = document.timeline
    frame_rate = timeline.frame_rate
    sample_rate = timeline.audio_sample_rate_hz
    if frame_rate is None or sample_rate is None:
        raise FSGVideoError("时间轴缺少帧率或音频采样率")

    events = timeline.ordered_events
    visual_events = [event for event in events if event.kind in {"video", "image", "svg"}]
    audio_events = [event for event in events if event.kind == "audio"]
    has_audio = bool(audio_events)
    options.validate_capabilities(
        capabilities, has_audio=has_audio, audio_event_count=len(audio_events),
        visual_event_count=len(visual_events)
    )

    if document.width % 2 or document.height % 2:
        raise FSGVideoError(
            "MP4 yuv420p 输出要求画布宽高均为偶数；当前版本不自动改变画布尺寸"
        )

    frame_count = duration_to_frame_count(timeline.duration, frame_rate)
    output_duration = Fraction(frame_count, 1) / frame_rate
    sample_count = duration_to_sample_count(output_duration, sample_rate)

    probes = {}
    for probe in source_probes:
        if probe.resource_id in probes:
            raise FSGVideoResourceError(f"资源 {probe.resource_id} 的源探测结果重复")
        probes[probe.resource_id] = probe

    active_events = [*visual_events, *audio_events]
    active_kinds = {}
    for event in active_events:
        expected = event.kind
        previous = active_kinds.setdefault(event.resource_id, expected)
        if previous != expected:
            raise FSGVideoResourceError(
                f"资源 {event.resource_id} 被用于不同媒体类型"
            )

    required_probe_ids = {
        event.resource_id for event in active_events
        if event.kind in {"audio", "video"}
    }
    missing_probes = required_probe_ids - set(probes)
    if missing_probes:
        raise FSGVideoResourceError(
            f"缺少音视频源探测结果：{sorted(missing_probes)}"
        )
    for resource_id in required_probe_ids:
        probe = probes[resource_id]
        expected_kind = active_kinds[resource_id]
        if probe.media_kind != expected_kind or probe.stream.codec_type != expected_kind:
            raise FSGVideoResourceError(
                f"资源 {resource_id} 的探测流类型与事件类型不匹配"
            )

    audio_resource_ids = {event.resource_id for event in audio_events}
    audio_layout = _validate_audio_layout(probes, audio_resource_ids)
    for resource_id in audio_resource_ids:
        stream = probes[resource_id].stream
        if stream.sample_rate_hz is None or stream.sample_rate_hz <= 0:
            raise FSGVideoResourceError(
                f"音频资源 {resource_id} 缺少有效源采样率"
            )

    unique_ids = sorted(active_kinds)
    inputs = []
    input_arguments = [
        "-f", "lavfi", "-i",
        (
            f"color=c=0x{document.background[1:]}:"
            f"s={document.width}x{document.height}:"
            f"r={frame_rate.numerator}/{frame_rate.denominator}:"
            f"d={_seconds(output_duration)}"
        ),
    ]
    input_index = 1
    input_by_id = {}
    for resource_id in unique_ids:
        kind = active_kinds[resource_id]
        try:
            path = prepared.resource_for(resource_id).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise FSGVideoResourceError(
                f"资源 {resource_id} 在渲染准备后不可用"
            ) from exc
        if not path.is_file():
            raise FSGVideoResourceError(f"资源 {resource_id} 不是普通文件")
        if kind in {"image", "svg"}:
            input_arguments.extend([
                "-loop", "1",
                "-framerate", f"{frame_rate.numerator}/{frame_rate.denominator}",
                "-i", str(path),
            ])
            input_kind = "image"
        else:
            input_arguments.extend(["-i", str(path)])
            input_kind = kind
        item = RenderInput(resource_id, input_kind, path, input_index)
        inputs.append(item)
        input_by_id[resource_id] = item
        input_index += 1

    graph = []
    graph.append("[0:v]format=rgba[base0]")
    current_base = "base0"
    for number, event in enumerate(visual_events):
        source = input_by_id[event.resource_id]
        output_label = f"v{number}"
        if event.kind == "video":
            interval = event.source_interval
            chain = (
                f"[{source.input_index}:v:0]"
                f"trim=start={_seconds(interval.start)}:end={_seconds(interval.end)},"
                "setpts=PTS-STARTPTS,format=rgba,"
                f"scale={document.width}:{document.height}:"
                "force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={document.width}:{document.height}:(ow-iw)/2:(oh-ih)/2:"
                "color=black@0,"
                f"setpts=PTS-STARTPTS+{_fraction_expression(event.timeline_interval.start)}/TB"
                f"[{output_label}]"
            )
        else:
            chain = (
                f"[{source.input_index}:v:0]"
                f"trim=duration={_seconds(event.timeline_interval.duration)},"
                "setpts=PTS-STARTPTS,format=rgba,"
                f"scale={document.width}:{document.height}:"
                "force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={document.width}:{document.height}:(ow-iw)/2:(oh-ih)/2:"
                "color=black@0,"
                f"setpts=PTS-STARTPTS+{_fraction_expression(event.timeline_interval.start)}/TB"
                f"[{output_label}]"
            )
        graph.append(chain)
        next_base = f"base{number + 1}"
        interval = event.timeline_interval
        graph.append(
            f"[{current_base}][{output_label}]"
            "overlay=x=0:y=0:eof_action=pass:repeatlast=0:"
            f"enable='between(t,{_fraction_expression(interval.start)},"
            f"{_fraction_expression(interval.end)})'"
            f"[{next_base}]"
        )
        current_base = next_base

    graph.append(
        f"[{current_base}]fps=fps={frame_rate.numerator}/{frame_rate.denominator},"
        f"format={options.pixel_format}[vout]"
    )

    audio_labels = []
    for number, event in enumerate(audio_events):
        source = input_by_id[event.resource_id]
        stream = probes[event.resource_id].stream
        source_start = ceil_fraction(event.source_interval.start * stream.sample_rate_hz)
        source_end = ceil_fraction(event.source_interval.end * stream.sample_rate_hz)
        if source_end <= source_start:
            raise FSGVideoError(
                f"音频资源 {event.resource_id} 的源区间量化后没有样本"
            )
        delay_samples = ceil_fraction(event.timeline_interval.start * sample_rate)
        label = f"a{number}"
        graph.append(
            f"[{source.input_index}:a:0]"
            f"atrim=start_sample={source_start}:end_sample={source_end},"
            "asetpts=PTS-STARTPTS,"
            f"aresample={sample_rate},"
            f"volume={_gain(event.gain)},"
            f"adelay={delay_samples}S:all=1,"
            f"apad=whole_len={sample_count},"
            f"atrim=end_sample={sample_count}"
            f"[{label}]"
        )
        audio_labels.append(f"[{label}]")

    if len(audio_labels) == 1:
        graph.append(f"{audio_labels[0]}anull[aout]")
    elif len(audio_labels) > 1:
        graph.append(
            "".join(audio_labels)
            + f"amix=inputs={len(audio_labels)}:duration=longest:"
            "dropout_transition=0:normalize=0,"
            f"atrim=end_sample={sample_count},asetpts=PTS-STARTPTS[aout]"
        )

    return FFmpegRenderPlan(
        input_arguments=tuple(input_arguments),
        filter_graph=";\n".join(graph),
        output_arguments=(
            *options.output_arguments(has_audio=has_audio),
            *(("-ar", str(sample_rate)) if has_audio else ()),
        ),
        output_duration=output_duration,
        frame_count=frame_count,
        sample_count=sample_count,
        has_audio=has_audio,
        audio_channel_layout=audio_layout,
        inputs=tuple(inputs),
    )
