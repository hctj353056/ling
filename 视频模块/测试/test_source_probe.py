# -*- coding: utf-8 -*-
"""FSGVideo 源素材流类型与时间区间探测测试。"""
from fractions import Fraction
from pathlib import Path
import tempfile
import wave
import unittest
from unittest.mock import patch

from 媒体引擎 import MediaInfo, MediaProbeError, MediaStreamInfo, find_executable
from FSGVideo import (
    FSGVideoResourceError, compile_fsgvideo, validate_fsgvideo_sources,
)


class FSGVideoSourceProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description_path = self.root / "video.fsgvideo"
        for name in ("audio.wav", "video.mp4", "image.png"):
            (self.root / name).write_bytes(b"source")
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">'
            '<资源 编号="1" 类型="audio" 地址="本地:audio.wav" 媒体类型="audio/wav"/>'
            '<资源 编号="2" 类型="video" 地址="本地:video.mp4" 媒体类型="video/mp4"/>'
            '<资源 编号="3" 类型="image" 地址="本地:image.png" 媒体类型="image/png"/>'
            '</资源索引>',
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def xml(self, events=None):
        if events is None:
            events = (
                '<音频 素材号="1" 源开始="0s" 源结束="3s" 开始="0s" 顺序="0"/>|'
                '<视频 素材号="2" 源开始="0s" 源结束="2s" 开始="0s" 顺序="0"/>'
            )
        audio_track = (
            '<轨道 编号="音频" 类型="音频" 顺序="0">'
            + ''.join(part for part in events.split("|") if part.startswith("<音频"))
            + '</轨道>'
        )
        video_track = (
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            + ''.join(part for part in events.split("|") if part.startswith("<视频") or part.startswith("<图像"))
            + '</轨道>'
        )
        return (
            '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" 宽="640" 高="480" '
            '帧率="30fps" 音频采样率="48000Hz" 时长="4s" 背景="#000000">'
            + audio_track + video_track + '</fsgvideo>'
        )

    @staticmethod
    def stream(index, kind, duration, **kwargs):
        return MediaStreamInfo(
            index=index, codec_type=kind, codec_name="test",
            time_base=Fraction(1, 1000), duration=Fraction(duration),
            width=kwargs.get("width"), height=kwargs.get("height"),
            sample_rate_hz=kwargs.get("sample_rate_hz"),
            channels=kwargs.get("channels"),
            average_frame_rate=kwargs.get("average_frame_rate"),
            nominal_frame_rate=kwargs.get("nominal_frame_rate"),
        )

    def infos(self, audio_duration=3, video_duration=2):
        return {
            "audio.wav": MediaInfo(
                self.root / "audio.wav", "wav", Fraction(audio_duration),
                (self.stream(0, "audio", audio_duration, sample_rate_hz=48000, channels=2),),
            ),
            "video.mp4": MediaInfo(
                self.root / "video.mp4", "mp4", Fraction(video_duration),
                (self.stream(0, "video", video_duration, width=640, height=480),),
            ),
        }

    def test_validates_audio_and_video_source_ranges(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        infos = self.infos()
        with patch("FSGVideo.探测.probe_media", side_effect=lambda path, **kwargs: infos[Path(path).name]) as probe:
            results = validate_fsgvideo_sources(compiled)
        self.assertEqual({item.resource_id for item in results}, {1, 2})
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(
            {item.resource_id: item.duration for item in results},
            {1: Fraction(3), 2: Fraction(2)},
        )

    def test_same_resource_is_probed_only_once(self):
        events = (
            '<音频 素材号="1" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>|'
            '<音频 素材号="1" 源开始="1s" 源结束="2s" 开始="2s" 顺序="1"/>'
        )
        compiled = compile_fsgvideo(self.xml(events), self.description_path)
        info = self.infos()["audio.wav"]
        with patch("FSGVideo.探测.probe_media", return_value=info) as probe:
            results = validate_fsgvideo_sources(compiled)
        self.assertEqual(len(results), 1)
        probe.assert_called_once()

    def test_source_interval_beyond_stream_duration_is_rejected(self):
        events = (
            '<视频 素材号="2" 源开始="0s" 源结束="5s" 开始="0s" 顺序="0"/>'
        )
        compiled = compile_fsgvideo(self.xml(events), self.description_path)
        with patch("FSGVideo.探测.probe_media", return_value=self.infos()["video.mp4"]):
            with self.assertRaises(FSGVideoResourceError):
                validate_fsgvideo_sources(compiled)

    def test_missing_required_stream_is_rejected(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        no_audio = MediaInfo(self.root / "audio.wav", "wav", Fraction(3), ())
        infos = self.infos()
        infos["audio.wav"] = no_audio
        with patch("FSGVideo.探测.probe_media", side_effect=lambda path, **kwargs: infos[Path(path).name]):
            with self.assertRaises(FSGVideoResourceError):
                validate_fsgvideo_sources(compiled)

    def test_unknown_stream_duration_is_rejected(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        unknown = MediaInfo(
            self.root / "audio.wav", "wav", None,
            (self.stream(0, "audio", 0),),
        )
        with patch("FSGVideo.探测.probe_media", return_value=unknown):
            with self.assertRaises(FSGVideoResourceError):
                validate_fsgvideo_sources(compiled)

    def test_probe_errors_are_mapped_to_resource_errors(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        with patch("FSGVideo.探测.probe_media", side_effect=MediaProbeError("bad file")):
            with self.assertRaises(FSGVideoResourceError):
                validate_fsgvideo_sources(compiled)

    def test_static_image_only_timeline_does_not_call_ffprobe(self):
        xml = (
            '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" 宽="640" 高="480" '
            '帧率="30fps" 音频采样率="48000Hz" 时长="4s" 背景="#000000">'
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="4s" 顺序="0"/>'
            '</轨道></fsgvideo>'
        )
        compiled = compile_fsgvideo(xml, self.description_path)
        with patch("FSGVideo.探测.probe_media") as probe:
            self.assertEqual(validate_fsgvideo_sources(compiled), ())
        probe.assert_not_called()

    @unittest.skipUnless(find_executable("ffprobe"), "ffprobe is not installed")
    def test_real_ffprobe_audio_source_validation(self):
        wav_path = self.root / "audio.wav"
        with wave.open(str(wav_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\\x00\\x00" * 800)
        events = (
            '<音频 素材号="1" 源开始="0s" 源结束="0.05s" 开始="0s" 顺序="0"/>'
        )
        compiled = compile_fsgvideo(self.xml(events), self.description_path)
        results = validate_fsgvideo_sources(compiled)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].duration, Fraction(1, 10))

    def test_custom_ffprobe_binary_is_forwarded(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        infos = self.infos()
        with patch(
            "FSGVideo.探测.probe_media",
            side_effect=lambda path, **kwargs: infos[Path(path).name],
        ) as probe:
            validate_fsgvideo_sources(compiled, ffprobe_binary="/custom/ffprobe")
        self.assertTrue(all(
            call.kwargs["ffprobe_binary"] == "/custom/ffprobe"
            for call in probe.call_args_list
        ))


if __name__ == "__main__":
    unittest.main()
