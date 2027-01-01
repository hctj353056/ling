# -*- coding: utf-8 -*-
"""FSGVideo 时间轴到 FFmpeg 渲染计划的测试。"""
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from 共同构架 import FFmpegCapabilities, MediaInfo, MediaStreamInfo
from FSGVideo import (
    FSGVideoError, SourceProbe, build_ffmpeg_render_plan,
    compile_fsgvideo, prepare_fsgvideo_assets,
)

FILTERS = {
    "color", "scale", "pad", "overlay", "fps", "trim", "setpts",
    "settb", "format", "atrim", "asetpts", "asettb", "aresample",
    "volume", "amix", "apad", "adelay", "aformat", "anull",
}


def make_capabilities(encoders=None, filters=None):
    return FFmpegCapabilities(
        executable="ffmpeg", version="ffmpeg version test",
        configuration="", license_text="", license_kind="unknown",
        encoders=frozenset(encoders or {"libx264", "aac"}),
        muxers=frozenset({"mp4"}),
        filters=frozenset(FILTERS if filters is None else filters),
    )


class RenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description = self.root / "project.fsgvideo"
        for name, data in (("video.mp4", b"video"), ("audio.wav", b"audio"),
                           ("still.png", b"image")):
            (self.root / name).write_bytes(data)
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">'
            '<资源 编号="1" 类型="audio" 地址="本地:audio.wav" 媒体类型="audio/wav"/>'
            '<资源 编号="2" 类型="video" 地址="本地:video.mp4" 媒体类型="video/mp4"/>'
            '<资源 编号="3" 类型="image" 地址="本地:still.png" 媒体类型="image/png"/>'
            '</资源索引>', encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def compile(self, tracks, width=640):
        xml = (
            '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
            f'宽="{width}" 高="480" 帧率="30fps" 音频采样率="48000Hz" '
            '时长="4s" 背景="#102030">' + tracks + '</fsgvideo>')
        return compile_fsgvideo(xml, self.description)

    def probe(self, resource_id, kind, sample_rate=None, channels=None, layout=None):
        path = self.root / ("audio.wav" if kind == "audio" else "video.mp4")
        stream = MediaStreamInfo(
            index=0, codec_type=kind, codec_name="test",
            time_base=Fraction(1, sample_rate or 90000), duration=Fraction(4),
            width=640 if kind == "video" else None,
            height=480 if kind == "video" else None,
            sample_rate_hz=sample_rate, channels=channels,
            average_frame_rate=Fraction(30) if kind == "video" else None,
            nominal_frame_rate=Fraction(30) if kind == "video" else None,
            channel_layout=layout)
        info = MediaInfo(path, "test", Fraction(4), (stream,))
        return SourceProbe(resource_id, kind, info, stream, Fraction(4))

    def test_builds_video_image_audio_graph_and_command(self):
        tracks = (
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<视频 素材号="2" 源开始="0s" 源结束="2s" 开始="0s" 顺序="0"/>'
            '<图像 素材号="3" 开始="1s" 结束="3s" 顺序="1"/>'
            '</轨道>'
            '<轨道 编号="声音" 类型="音频" 顺序="0">'
            '<音频 素材号="1" 源开始="1s" 源结束="2s" 开始="500ms" 响度="0.5" 顺序="0"/>'
            '</轨道>')
        probes = (
            self.probe(1, "audio", 48000, 2, "stereo"),
            self.probe(2, "video"))
        with prepare_fsgvideo_assets(self.compile(tracks)) as prepared:
            plan = build_ffmpeg_render_plan(prepared, probes, make_capabilities())
        self.assertEqual(plan.frame_count, 120)
        self.assertEqual(plan.output_duration, Fraction(4))
        self.assertEqual(plan.sample_count, 192000)
        self.assertTrue(plan.has_audio)
        self.assertEqual(plan.audio_channel_layout, "stereo")
        self.assertEqual([x.resource_id for x in plan.inputs], [1, 2, 3])
        self.assertIn("trim=start=0:end=2", plan.filter_graph)
        self.assertIn("enable='between(t,0,2)'", plan.filter_graph)
        self.assertIn("adelay=24000S:all=1", plan.filter_graph)
        self.assertIn("volume=0.5", plan.filter_graph)
        self.assertIn("[aout]", plan.filter_graph)
        self.assertIn("48000", plan.output_arguments)
        command = plan.command_arguments(
            "ffmpeg", self.root / "filters.txt", self.root / "result.mp4")
        self.assertIn("-filter_complex_script", command)
        self.assertIn(str(self.root / "video.mp4"), command)
        self.assertNotIn(str(self.root / "video.mp4"), plan.filter_graph)
        self.assertEqual(command[-1], str(self.root / "result.mp4"))

    def test_reuses_one_input_for_repeated_image(self):
        tracks = (
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '<图像 素材号="3" 开始="2s" 结束="3s" 顺序="1"/>'
            '</轨道>')
        with prepare_fsgvideo_assets(self.compile(tracks)) as prepared:
            plan = build_ffmpeg_render_plan(prepared, (), make_capabilities())
        self.assertEqual(len(plan.inputs), 1)
        self.assertEqual(plan.input_arguments.count(str(self.root / "still.png")), 1)

    def test_visual_only_does_not_require_aac(self):
        tracks = (
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>')
        with prepare_fsgvideo_assets(self.compile(tracks)) as prepared:
            plan = build_ffmpeg_render_plan(
                prepared, (), make_capabilities(encoders={"libx264"}))
        self.assertFalse(plan.has_audio)
        self.assertNotIn("-c:a", plan.output_arguments)
        self.assertNotIn("[aout]", plan.filter_graph)

    def test_multiple_mono_audio_sources_use_default_mono_layout_and_amix(self):
        (self.root / "audio2.wav").write_bytes(b"audio2")
        index = (self.root / "assets.xml").read_text(encoding="utf-8")
        index = index.replace("</资源索引>",
            '<资源 编号="4" 类型="audio" 地址="本地:audio2.wav" 媒体类型="audio/wav"/>'
            "</资源索引>")
        (self.root / "assets.xml").write_text(index, encoding="utf-8")
        tracks = (
            '<轨道 编号="声音" 类型="音频" 顺序="0">'
            '<音频 素材号="1" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '<音频 素材号="4" 源开始="0s" 源结束="1s" 开始="0s" 顺序="1"/>'
            "</轨道>")
        second_stream = MediaStreamInfo(
            index=0, codec_type="audio", codec_name="pcm_s16le",
            time_base=Fraction(1, 48000), duration=Fraction(4),
            width=None, height=None, sample_rate_hz=48000, channels=1,
            average_frame_rate=None, nominal_frame_rate=None, channel_layout=None)
        second_info = MediaInfo(
            self.root / "audio2.wav", "wav", Fraction(4), (second_stream,))
        probes = (
            self.probe(1, "audio", 48000, 1, None),
            SourceProbe(4, "audio", second_info, second_stream, Fraction(4)),
        )
        with prepare_fsgvideo_assets(self.compile(tracks)) as prepared:
            plan = build_ffmpeg_render_plan(prepared, probes, make_capabilities())
        self.assertEqual(plan.audio_channel_layout, "mono")
        self.assertIn("amix=inputs=2", plan.filter_graph)

    def test_missing_probe_is_rejected(self):
        tracks = (
            '<轨道 编号="声音" 类型="音频" 顺序="0">'
            '<音频 素材号="1" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '</轨道>')
        with prepare_fsgvideo_assets(self.compile(tracks)) as prepared:
            with self.assertRaisesRegex(FSGVideoError, "缺少音视频源探测结果"):
                build_ffmpeg_render_plan(prepared, (), make_capabilities())

    def test_odd_canvas_dimensions_are_rejected(self):
        tracks = (
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>')
        with prepare_fsgvideo_assets(self.compile(tracks, width=641)) as prepared:
            with self.assertRaisesRegex(FSGVideoError, "偶数"):
                build_ffmpeg_render_plan(prepared, (), make_capabilities())


if __name__ == "__main__":
    unittest.main()
