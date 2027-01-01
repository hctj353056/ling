# -*- coding: utf-8 -*-
"""使用真实 FFmpeg 验证 FSGVideo 渲染计划的滤镜语义。"""
from array import array
from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest

from 共同构架 import (
    find_executable, probe_media, query_ffmpeg_capabilities, run_command,
)
from 视频模块.FSGVideo import (
    compile_fsgvideo, prepare_fsgvideo_assets, render_fsgvideo,
    validate_fsgvideo_sources,
)


@unittest.skipUnless(find_executable("ffmpeg") and find_executable("ffprobe"),
                     "FFmpeg/FFprobe is not installed")
class FSGVideoRenderIntegrationTests(unittest.TestCase):
    def test_video_image_overlay_and_delayed_resampled_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_path = root / "video.mp4"
            audio_path = root / "audio.wav"
            audio2_path = root / "audio2.wav"
            image_path = root / "still.png"
            output_path = root / "result.mp4"

            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", video_path,
            ], timeout=60)
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i",
                "sine=frequency=440:sample_rate=44100:duration=2",
                "-c:a", "pcm_s16le", audio_path,
            ], timeout=60)
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i",
                "sine=frequency=660:sample_rate=44100:duration=2",
                "-c:a", "pcm_s16le", audio2_path,
            ], timeout=60)
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=red:s=120x120:d=0.1",
                "-frames:v", "1", image_path,
            ], timeout=60)

            (root / "assets.xml").write_text(
                '<资源索引 版本="0.1">'
                '<资源 编号="1" 类型="audio" 地址="本地:audio.wav" 媒体类型="audio/wav"/>'
                '<资源 编号="2" 类型="video" 地址="本地:video.mp4" 媒体类型="video/mp4"/>'
                '<资源 编号="3" 类型="image" 地址="本地:still.png" 媒体类型="image/png"/>'
                '<资源 编号="4" 类型="audio" 地址="本地:audio2.wav" 媒体类型="audio/wav"/>'
                '</资源索引>', encoding="utf-8")

            description = (
                '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
                '宽="640" 高="480" 帧率="30fps" 音频采样率="48000Hz" '
                '时长="3s" 背景="#102030">'
                '<轨道 编号="画面" 类型="视觉" 顺序="0">'
                '<视频 素材号="2" 源开始="0s" 源结束="2s" 开始="0s" 顺序="0"/>'
                '<图像 素材号="3" 开始="1s" 结束="2s" 顺序="1"/>'
                '</轨道>'
                '<轨道 编号="声音" 类型="音频" 顺序="0">'
                '<音频 素材号="1" 源开始="0s" 源结束="2s" '
                '开始="1s" 响度="0.5" 顺序="0"/>'
                '<音频 素材号="4" 源开始="0s" 源结束="2s" '
                '开始="1s" 响度="0.25" 顺序="1"/>'
                '</轨道>'
                '</fsgvideo>')

            compiled = compile_fsgvideo(description, root / "project.fsgvideo")
            probes = validate_fsgvideo_sources(compiled)
            capabilities = query_ffmpeg_capabilities()
            with prepare_fsgvideo_assets(compiled) as prepared:
                render_result = render_fsgvideo(
                    prepared, probes, capabilities, output_path)
                self.assertEqual(render_result.frame_count, 90)
                self.assertEqual(render_result.audio_sample_count, 144000)
                self.assertGreater(render_result.file_size_bytes, 0)
                self.assertEqual(render_result.audio_channel_layout, "mono")
                report = render_result.to_dict()
                json.dumps(report, ensure_ascii=False)
                self.assertEqual(report["schema_version"], "fsgvideo-render-report/0.1")
                self.assertEqual(report["video"]["frame_rate"], "30/1")
                self.assertEqual(report["video"]["width"], 640)
                self.assertEqual(len(report["inputs"]), 4)
                self.assertEqual(report["ffmpeg"]["version"], capabilities.version)
                self.assertIn(
                    report["output"]["publication_method"],
                    {"renameat2_noreplace", "hardlink_noreplace", "rename"},
                )
                with self.assertRaises(FileExistsError):
                    render_fsgvideo(prepared, probes, capabilities, output_path)

            result = probe_media(output_path, count_frames=True)
            video_stream = result.first_stream("video")
            audio_stream = result.first_stream("audio")
            self.assertIsNotNone(video_stream)
            self.assertIsNotNone(audio_stream)
            self.assertEqual((video_stream.width, video_stream.height), (640, 480))
            self.assertEqual(video_stream.frame_count, 90)
            self.assertEqual(audio_stream.sample_rate_hz, 48000)
            self.assertEqual(audio_stream.channels, 1)
            self.assertGreaterEqual(result.duration, 3)

            pixel = run_command([
                capabilities.executable, "-hide_banner", "-loglevel", "error",
                "-i", output_path, "-ss", "1.5", "-frames:v", "1",
                "-vf", "format=rgb24,crop=1:1:320:240", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "pipe:1",
            ], timeout=30).stdout
            self.assertEqual(len(pixel), 3)
            self.assertGreater(pixel[0], 180)
            self.assertLess(pixel[1], 100)
            self.assertLess(pixel[2], 100)

            audio_bytes = run_command([
                capabilities.executable, "-hide_banner", "-loglevel", "error",
                "-i", output_path, "-ss", "1.5", "-t", "0.2",
                "-map", "0:a:0", "-f", "s16le", "-acodec", "pcm_s16le",
                "pipe:1",
            ], timeout=30).stdout
            samples = array("h")
            samples.frombytes(audio_bytes[:len(audio_bytes) - len(audio_bytes) % 2])
            self.assertTrue(samples)
            rms = (sum(sample * sample for sample in samples) / len(samples)) ** 0.5
            self.assertGreater(rms, 100)

            decoded_audio = run_command([
                capabilities.executable, "-hide_banner", "-loglevel", "error",
                "-i", output_path, "-map", "0:a:0",
                "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1",
            ], timeout=30).stdout
            all_samples = array("h")
            all_samples.frombytes(
                decoded_audio[:len(decoded_audio) - len(decoded_audio) % 2]
            )
            first_audible = next(
                index for index, sample in enumerate(all_samples)
                if abs(sample) > 1000
            )
            audio_onset = first_audible / 48000
            self.assertLess(abs(audio_onset - 1.0), 0.05)

            ffprobe = find_executable("ffprobe")
            packet_fields = "packet=pts,dts,pts_time,dts_time"
            video_packet_json = run_command([
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_packets", "-show_entries", packet_fields,
                "-of", "json", output_path,
            ], timeout=30).stdout
            audio_packet_json = run_command([
                ffprobe, "-v", "error", "-select_streams", "a:0",
                "-show_packets", "-show_entries", packet_fields,
                "-of", "json", output_path,
            ], timeout=30).stdout
            video_packets = json.loads(video_packet_json)["packets"]
            audio_packets = json.loads(audio_packet_json)["packets"]
            video_dts = [int(packet["dts"]) for packet in video_packets]
            video_pts = [int(packet["pts"]) for packet in video_packets]
            audio_dts = [int(packet["dts"]) for packet in audio_packets]
            audio_pts = [int(packet["pts"]) for packet in audio_packets]
            self.assertTrue(all(b > a for a, b in zip(video_dts, video_dts[1:])))
            self.assertTrue(all(b > a for a, b in zip(audio_dts, audio_dts[1:])))
            self.assertEqual(len(set(video_pts)), 90)
            self.assertEqual(min(video_pts), 0)
            self.assertTrue(all(b > a for a, b in zip(audio_pts, audio_pts[1:])))
            self.assertEqual(video_stream.start_time, 0)
            self.assertIsNotNone(video_stream.duration_ts)
            self.assertIsNotNone(video_stream.time_base)
            self.assertLess(abs(audio_onset - 1.0), 0.05)
            # H.264 B-frame 会使 packet PTS 按解码顺序重排；DTS 仍须递增。
            self.assertTrue(any(b < a for a, b in zip(video_pts, video_pts[1:])))



    def test_fractional_frame_rate_and_truncated_audio_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_path = root / "video.mp4"
            audio_path = root / "audio.wav"
            output_path = root / "fractional.mp4"
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=2",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", video_path,
            ], timeout=60)
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i",
                "sine=frequency=440:sample_rate=44100:duration=2",
                "-c:a", "pcm_s16le", audio_path,
            ], timeout=60)
            (root / "assets.xml").write_text(
                '<资源索引 版本="0.1">'
                '<资源 编号="1" 类型="video" 地址="本地:video.mp4" 媒体类型="video/mp4"/>'
                '<资源 编号="2" 类型="audio" 地址="本地:audio.wav" 媒体类型="audio/wav"/>'
                '</资源索引>', encoding="utf-8")
            description = (
                '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
                '宽="640" 高="480" 帧率="30000/1001fps" 音频采样率="44100Hz" '
                '时长="1s" 背景="#000000">'
                '<轨道 编号="画面" 类型="视觉" 顺序="0">'
                '<视频 素材号="1" 源开始="0s" 源结束="2s" 开始="0s" 顺序="0"/>'
                '</轨道>'
                '<轨道 编号="声音" 类型="音频" 顺序="0">'
                '<音频 素材号="2" 源开始="0s" 源结束="2s" 开始="750ms" 顺序="0"/>'
                '</轨道></fsgvideo>')
            compiled = compile_fsgvideo(description, root / "project.fsgvideo")
            visual_event = compiled.document.timeline.tracks[0].events[0]
            audio_event = compiled.document.timeline.tracks[1].events[0]
            self.assertEqual(visual_event.timeline_interval.end, Fraction(1, 1))
            self.assertEqual(visual_event.source_interval.end, Fraction(1, 1))
            self.assertEqual(audio_event.timeline_interval.start, Fraction(3, 4))
            self.assertEqual(audio_event.timeline_interval.end, Fraction(1, 1))
            self.assertEqual(audio_event.source_interval.start, Fraction(0, 1))
            self.assertEqual(audio_event.source_interval.end, Fraction(1, 4))
            probes = validate_fsgvideo_sources(compiled)
            capabilities = query_ffmpeg_capabilities()
            with prepare_fsgvideo_assets(compiled) as prepared:
                result = render_fsgvideo(
                    prepared, probes, capabilities, output_path)
            # 1 秒按 30000/1001fps 向上量化为 30 帧，即 1.001 秒。
            self.assertEqual(result.frame_count, 30)
            self.assertEqual(result.audio_sample_count, 44145)
            info = probe_media(output_path, count_frames=True)
            video = info.first_stream("video")
            audio = info.first_stream("audio")
            self.assertEqual(video.frame_count, 30)
            self.assertEqual(video.average_frame_rate, Fraction(30000, 1001))
            self.assertEqual(audio.sample_rate_hz, 44100)
            self.assertLess(abs(float(video.duration) - 1.001), 1 / 30)


    def test_video_only_render_omits_audio_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "video.mp4"
            output = root / "video-only.mp4"
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=1",
                "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", source,
            ], timeout=60)
            (root / "assets.xml").write_text(
                '<资源索引 版本="0.1">'
                '<资源 编号="2" 类型="video" 地址="本地:video.mp4" 媒体类型="video/mp4"/>'
                '</资源索引>', encoding="utf-8")
            description = (
                '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
                '宽="640" 高="480" 帧率="30fps" 音频采样率="48000Hz" '
                '时长="1s" 背景="#000000">'
                '<轨道 编号="画面" 类型="视觉" 顺序="0">'
                '<视频 素材号="2" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
                '</轨道></fsgvideo>')
            compiled = compile_fsgvideo(description, root / "project.fsgvideo")
            probes = validate_fsgvideo_sources(compiled)
            capabilities = query_ffmpeg_capabilities()
            with prepare_fsgvideo_assets(compiled) as prepared:
                result = render_fsgvideo(prepared, probes, capabilities, output)
            self.assertEqual(result.frame_count, 30)
            self.assertEqual(result.audio_sample_count, 0)
            info = probe_media(output, count_frames=True)
            self.assertIsNotNone(info.first_stream("video"))
            self.assertIsNone(info.first_stream("audio"))
            self.assertEqual(info.first_stream("video").frame_count, 30)



    def test_audio_only_timeline_uses_background_canvas(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "audio.wav"
            output = root / "audio-only.mp4"
            run_command([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i",
                "sine=frequency=440:sample_rate=44100:duration=1",
                "-c:a", "pcm_s16le", source,
            ], timeout=60)
            (root / "assets.xml").write_text(
                '<资源索引 版本="0.1">'
                '<资源 编号="1" 类型="audio" 地址="本地:audio.wav" 媒体类型="audio/wav"/>'
                '</资源索引>', encoding="utf-8")
            description = (
                '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
                '宽="640" 高="480" 帧率="30fps" 音频采样率="48000Hz" '
                '时长="1s" 背景="#123456">'
                '<轨道 编号="声音" 类型="音频" 顺序="0">'
                '<音频 素材号="1" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
                '</轨道></fsgvideo>')
            compiled = compile_fsgvideo(description, root / "project.fsgvideo")
            probes = validate_fsgvideo_sources(compiled)
            capabilities = query_ffmpeg_capabilities()
            with prepare_fsgvideo_assets(compiled) as prepared:
                result = render_fsgvideo(prepared, probes, capabilities, output)
            self.assertEqual(result.frame_count, 30)
            self.assertEqual(result.audio_sample_count, 48000)
            info = probe_media(output, count_frames=True)
            self.assertEqual(info.first_stream("video").frame_count, 30)
            self.assertEqual(info.first_stream("audio").sample_rate_hz, 48000)
            self.assertEqual(info.first_stream("audio").channel_layout, "mono")

if __name__ == "__main__":
    unittest.main()
