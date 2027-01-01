# -*- coding: utf-8 -*-
"""FSGVideo 输出编码配置；与内容描述文件分离。"""
from __future__ import annotations

from dataclasses import dataclass

from 共同构架 import FFmpegCapabilities


_PRESETS = frozenset({
    "ultrafast", "superfast", "veryfast", "faster", "fast",
    "medium", "slow", "slower", "veryslow",
})
_BASE_VIDEO_FILTERS = ("color", "fps", "format")
_VISUAL_EVENT_FILTERS = ("scale", "pad", "overlay", "trim", "setpts")
_AUDIO_FILTERS = (
    "atrim", "asetpts", "aresample", "volume",
    "apad", "adelay",
)


@dataclass(frozen=True, slots=True)
class RenderOptions:
    """第一版输出配置：MP4 / H.264 / AAC，质量参数可调。"""
    container: str = "mp4"
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    pixel_format: str = "yuv420p"
    crf: int = 23
    preset: str = "medium"
    audio_bitrate_kbps: int = 192
    faststart: bool = True

    def __post_init__(self):
        if self.container != "mp4":
            raise ValueError("FSGVideo 0.1 首版只支持 MP4 容器")
        if self.video_codec != "libx264":
            raise ValueError("FSGVideo 0.1 首版只支持 libx264 视频编码器")
        if self.audio_codec != "aac":
            raise ValueError("FSGVideo 0.1 首版只支持 AAC 音频编码器")
        if self.pixel_format != "yuv420p":
            raise ValueError("FSGVideo 0.1 首版只支持 yuv420p 像素格式")
        if isinstance(self.crf, bool) or not isinstance(self.crf, int) or not 0 <= self.crf <= 51:
            raise ValueError("CRF 必须是 0 到 51 的整数")
        if self.preset not in _PRESETS:
            raise ValueError(f"不支持的 x264 preset：{self.preset!r}")
        if (
            isinstance(self.audio_bitrate_kbps, bool)
            or not isinstance(self.audio_bitrate_kbps, int)
            or not 64 <= self.audio_bitrate_kbps <= 512
        ):
            raise ValueError("AAC 音频码率必须是 64 到 512 kbps 的整数")
        if not isinstance(self.faststart, bool):
            raise TypeError("faststart 必须是 bool")

    def validate_capabilities(
        self,
        capabilities: FFmpegCapabilities,
        *,
        has_audio: bool,
        audio_event_count: int | None = None,
        visual_event_count: int | None = None,
    ) -> None:
        if not isinstance(capabilities, FFmpegCapabilities):
            raise TypeError("capabilities 必须是 FFmpegCapabilities")
        if not isinstance(has_audio, bool):
            raise TypeError("has_audio 必须是 bool")
        if audio_event_count is None:
            audio_event_count = 1 if has_audio else 0
        if (
            isinstance(audio_event_count, bool)
            or not isinstance(audio_event_count, int)
            or audio_event_count < 0
        ):
            raise ValueError("audio_event_count 必须是非负整数")
        if has_audio != (audio_event_count > 0):
            raise ValueError("has_audio 与 audio_event_count 不一致")
        if visual_event_count is None:
            visual_event_count = 1
        if (
            isinstance(visual_event_count, bool)
            or not isinstance(visual_event_count, int)
            or visual_event_count < 0
        ):
            raise ValueError("visual_event_count 必须是非负整数")
        capabilities.require_muxer("mp4")
        capabilities.require_encoder(self.video_codec)
        for filter_name in _BASE_VIDEO_FILTERS:
            capabilities.require_filter(filter_name)
        if visual_event_count:
            for filter_name in _VISUAL_EVENT_FILTERS:
                capabilities.require_filter(filter_name)
        if has_audio:
            capabilities.require_encoder(self.audio_codec)
            for filter_name in _AUDIO_FILTERS:
                capabilities.require_filter(filter_name)
            capabilities.require_filter("anull" if audio_event_count == 1 else "amix")

    def output_arguments(self, *, has_audio: bool) -> tuple[str, ...]:
        if not isinstance(has_audio, bool):
            raise TypeError("has_audio 必须是 bool")
        arguments = [
            "-c:v", self.video_codec,
            "-preset", self.preset,
            "-crf", str(self.crf),
            "-pix_fmt", self.pixel_format,
        ]
        if has_audio:
            arguments.extend([
                "-c:a", self.audio_codec,
                "-b:a", f"{self.audio_bitrate_kbps}k",
            ])
        if self.faststart:
            arguments.extend(["-movflags", "+faststart"])
        return tuple(arguments)
