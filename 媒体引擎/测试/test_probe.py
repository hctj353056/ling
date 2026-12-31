# -*- coding: utf-8 -*-
"""FFprobe 元数据解析测试。"""
from fractions import Fraction
from pathlib import Path
import json
import subprocess
import tempfile
import wave
import unittest
from unittest.mock import patch

from 媒体引擎 import (
    MediaProbeError, MediaProbeNotFoundError, MediaProbeOutputError,
    MediaProbeTimeoutError, find_executable, probe_media,
)
from 媒体引擎.外部工具 import (
    ExternalToolNotFoundError, ExternalToolProcessError, ExternalToolTimeoutError,
)


class MediaProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "sample.mp4"
        self.path.write_bytes(b"metadata-test")

    def tearDown(self):
        self.temp.cleanup()

    def payload(self):
        return {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "h264",
                    "time_base": "1/90000",
                    "duration_ts": 90090,
                    "start_pts": 0,
                    "start_time": "0.000000",
                    "duration": "1.001",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "30000/1001",
                    "r_frame_rate": "30000/1001",
                },
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "time_base": "1/48000",
                    "duration_ts": 48048,
                    "start_pts": 0,
                    "start_time": "0.000000",
                    "sample_rate": "48000",
                    "channels": 2,
                    "channel_layout": "stereo",
                    "avg_frame_rate": "0/0",
                    "r_frame_rate": "0/0",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "duration": "1.001",
            },
        }

    def run_mock(self, payload=None):
        raw = self.payload() if payload is None else payload
        result = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=0,
            stdout=json.dumps(raw).encode("utf-8"), stderr=b"",
        )
        return patch("媒体引擎.探测.require_executable", return_value="ffprobe"), patch(
            "媒体引擎.探测.run_command", return_value=result
        )

    def test_probe_parses_exact_stream_durations(self):
        require_patch, run_patch = self.run_mock()
        with require_patch, run_patch:
            info = probe_media(self.path)
        video = info.first_stream("video")
        audio = info.first_stream("audio")
        self.assertEqual(info.format_name, "mov,mp4,m4a,3gp,3g2,mj2")
        self.assertEqual(video.duration, Fraction(1001, 1000))
        self.assertEqual(video.time_base, Fraction(1, 90000))
        self.assertEqual(video.start_pts, 0)
        self.assertEqual(video.start_time, Fraction(0))
        self.assertEqual(video.duration_ts, 90090)
        self.assertEqual(video.average_frame_rate, Fraction(30000, 1001))
        self.assertEqual((video.width, video.height), (1920, 1080))
        self.assertEqual(audio.duration, Fraction(1001, 1000))
        self.assertEqual(audio.sample_rate_hz, 48000)
        self.assertEqual(audio.channels, 2)
        self.assertEqual(audio.channel_layout, "stereo")
        self.assertIsNone(audio.average_frame_rate)

    def test_count_frames_option_parses_decoded_frame_count(self):
        payload = self.payload()
        payload["streams"][0]["nb_read_frames"] = "30"
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch as mocked_run:
            info = probe_media(self.path, count_frames=True)
        self.assertEqual(info.first_stream("video").frame_count, 30)
        command = mocked_run.call_args.args[0]
        self.assertIn("-count_frames", command)

    def test_negative_stream_start_time_is_preserved(self):
        payload = self.payload()
        payload["streams"][0]["start_time"] = "-0.033333"
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch:
            info = probe_media(self.path)
        self.assertEqual(info.first_stream("video").start_time, Fraction("-0.033333"))

    def test_frame_count_falls_back_when_decoded_count_is_unavailable(self):
        payload = self.payload()
        payload["streams"][0]["nb_read_frames"] = "N/A"
        payload["streams"][0]["nb_frames"] = "29"
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch:
            info = probe_media(self.path, count_frames=True)
        self.assertEqual(info.first_stream("video").frame_count, 29)

    def test_duration_ts_and_time_base_take_precedence_over_decimal_duration(self):
        payload = {
            "streams": [{
                "index": 0, "codec_type": "audio", "time_base": "1/10",
                "duration_ts": 3, "duration": "99.0",
            }],
            "format": {"duration": "99.0"},
        }
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch:
            info = probe_media(self.path)
        self.assertEqual(info.first_stream("audio").duration, Fraction(3, 10))

    def test_decimal_duration_is_fallback_when_ticks_are_unavailable(self):
        payload = {
            "streams": [{
                "index": 0, "codec_type": "video", "duration": "1.25",
                "time_base": "N/A", "avg_frame_rate": "0/0",
            }],
            "format": {"duration": "1.5"},
        }
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch:
            info = probe_media(self.path)
        self.assertEqual(info.first_stream("video").duration, Fraction(5, 4))
        self.assertEqual(info.duration, Fraction(3, 2))

    def test_duration_for_falls_back_to_container_duration(self):
        payload = {
            "streams": [{"index": 0, "codec_type": "audio"}],
            "format": {"duration": "2.5"},
        }
        require_patch, run_patch = self.run_mock(payload)
        with require_patch, run_patch:
            info = probe_media(self.path)
        self.assertEqual(info.duration_for("audio"), Fraction(5, 2))

    def test_invalid_json_and_stream_structure_are_rejected(self):
        with patch("媒体引擎.探测.require_executable", return_value="ffprobe"), patch(
            "媒体引擎.探测.run_command",
            return_value=subprocess.CompletedProcess(["ffprobe"], 0, b"{", b""),
        ):
            with self.assertRaises(MediaProbeOutputError):
                probe_media(self.path)
        require_patch, run_patch = self.run_mock({"streams": [1], "format": {}})
        with require_patch, run_patch:
            with self.assertRaises(MediaProbeOutputError):
                probe_media(self.path)

    def test_missing_ffprobe_is_reported(self):
        with patch("媒体引擎.探测.require_executable",
                   side_effect=ExternalToolNotFoundError("missing")):
            with self.assertRaises(MediaProbeNotFoundError):
                probe_media(self.path)

    def test_timeout_and_process_failure_are_reported(self):
        with patch("媒体引擎.探测.require_executable", return_value="ffprobe"), patch(
            "媒体引擎.探测.run_command",
            side_effect=ExternalToolTimeoutError(("ffprobe",), 1),
        ):
            with self.assertRaises(MediaProbeTimeoutError):
                probe_media(self.path)
        with patch("媒体引擎.探测.require_executable", return_value="ffprobe"), patch(
            "媒体引擎.探测.run_command",
            side_effect=ExternalToolProcessError(("ffprobe",), 1, b"", b"bad input"),
        ):
            with self.assertRaises(MediaProbeError):
                probe_media(self.path)

    @unittest.skipUnless(find_executable("ffprobe"), "ffprobe is not installed")
    def test_real_ffprobe_wav_smoke(self):
        wav_path = Path(self.temp.name) / "real.wav"
        with wave.open(str(wav_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\x00\x00" * 800)
        info = probe_media(wav_path)
        stream = info.first_stream("audio")
        self.assertIsNotNone(stream)
        self.assertEqual(stream.sample_rate_hz, 8000)
        self.assertEqual(stream.channels, 1)
        self.assertEqual(stream.duration, Fraction(1, 10))

    def test_missing_media_path_is_reported(self):
        with self.assertRaises(MediaProbeError):
            probe_media(self.path.parent / "missing.mp4")


if __name__ == "__main__":
    unittest.main()
