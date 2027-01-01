# -*- coding: utf-8 -*-
"""FSGVideo MP4 输出选项与 FFmpeg 能力预检测试。"""
import unittest

from 共同构架 import (
    FFmpegCapabilities, FFmpegCapabilityError, find_executable,
    query_ffmpeg_capabilities,
)
from FSGVideo import RenderOptions


VIDEO_FILTERS = {
    "color", "scale", "pad", "overlay", "fps", "trim",
    "setpts", "format",
}
AUDIO_FILTERS = {
    "atrim", "asetpts", "aresample", "volume",
    "amix", "apad", "adelay", "anull",
}


def capabilities(*, encoders=None, filters=None, muxers=None):
    return FFmpegCapabilities(
        executable="ffmpeg",
        version="ffmpeg version test",
        configuration="",
        license_text="",
        license_kind="unknown",
        encoders=frozenset(encoders if encoders is not None else {"libx264", "aac"}),
        muxers=frozenset(muxers if muxers is not None else {"mp4"}),
        filters=frozenset(filters if filters is not None else VIDEO_FILTERS | AUDIO_FILTERS),
    )


class FSGVideoRenderOptionsTests(unittest.TestCase):
    def test_default_profile_is_mp4_h264_aac(self):
        options = RenderOptions()
        self.assertEqual(options.container, "mp4")
        self.assertEqual(options.video_codec, "libx264")
        self.assertEqual(options.audio_codec, "aac")
        self.assertEqual(options.pixel_format, "yuv420p")
        self.assertEqual(options.crf, 23)
        self.assertEqual(options.preset, "medium")
        self.assertEqual(options.audio_bitrate_kbps, 192)

    def test_capability_validation_with_audio(self):
        RenderOptions().validate_capabilities(capabilities(), has_audio=True)

    def test_video_only_does_not_require_aac_or_audio_filters(self):
        caps = capabilities(encoders={"libx264"}, filters=VIDEO_FILTERS)
        RenderOptions().validate_capabilities(caps, has_audio=False)

    def test_background_only_does_not_require_visual_event_filters(self):
        caps = capabilities(filters={"color", "fps", "format"})
        RenderOptions().validate_capabilities(
            caps, has_audio=False, audio_event_count=0, visual_event_count=0
        )
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                caps, has_audio=False, audio_event_count=0, visual_event_count=1
            )

    def test_missing_video_encoder_or_muxer_is_rejected(self):
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                capabilities(encoders={"aac"}), has_audio=False
            )
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                capabilities(muxers={"matroska"}), has_audio=False
            )

    def test_missing_audio_encoder_or_filter_is_rejected(self):
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                capabilities(encoders={"libx264"}), has_audio=True
            )
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                capabilities(filters=VIDEO_FILTERS), has_audio=True
            )

    def test_only_the_audio_combiner_used_by_event_count_is_required(self):
        base_filters = VIDEO_FILTERS | {
            "atrim", "asetpts", "aresample", "volume", "apad", "adelay",
        }
        multi = capabilities(filters=base_filters | {"amix"})
        RenderOptions().validate_capabilities(
            multi, has_audio=True, audio_event_count=2
        )
        single = capabilities(filters=base_filters | {"anull"})
        RenderOptions().validate_capabilities(
            single, has_audio=True, audio_event_count=1
        )
        with self.assertRaises(FFmpegCapabilityError):
            RenderOptions().validate_capabilities(
                single, has_audio=True, audio_event_count=2
            )

    def test_output_arguments(self):
        options = RenderOptions(crf=20, preset="slow", audio_bitrate_kbps=256)
        self.assertEqual(
            options.output_arguments(has_audio=True),
            (
                "-c:v", "libx264", "-preset", "slow", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
                "-movflags", "+faststart",
            ),
        )
        self.assertEqual(
            options.output_arguments(has_audio=False),
            (
                "-c:v", "libx264", "-preset", "slow", "-crf", "20",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            ),
        )

    @unittest.skipUnless(find_executable("ffmpeg"), "ffmpeg is not installed")
    def test_real_ffmpeg_supports_default_render_profile(self):
        caps = query_ffmpeg_capabilities()
        RenderOptions().validate_capabilities(caps, has_audio=True)

    def test_invalid_profiles_and_quality_values_are_rejected(self):
        for kwargs in (
            {"container": "mkv"},
            {"video_codec": "mpeg4"},
            {"audio_codec": "opus"},
            {"pixel_format": "rgba"},
            {"crf": -1},
            {"crf": 52},
            {"crf": True},
            {"preset": "unknown"},
            {"audio_bitrate_kbps": 32},
            {"audio_bitrate_kbps": 600},
            {"audio_bitrate_kbps": True},
            {"faststart": 1},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises((ValueError, TypeError)):
                    RenderOptions(**kwargs)


if __name__ == "__main__":
    unittest.main()
