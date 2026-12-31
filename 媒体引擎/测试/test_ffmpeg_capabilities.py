# -*- coding: utf-8 -*-
"""FFmpeg 构建能力解析与查询测试。"""
import subprocess
import unittest
from unittest.mock import patch

from 媒体引擎 import (
    FFmpegCapabilities, FFmpegCapabilityError, FFmpegNotFoundError,
    find_executable, parse_encoder_list, parse_filter_list,
    parse_muxer_list, query_ffmpeg_capabilities,
)
from 媒体引擎.外部工具 import ExternalToolNotFoundError


class FFmpegCapabilityTests(unittest.TestCase):
    def test_encoder_list_parser(self):
        output = (
            "Encoders:\n"
            " V..... = Video\n"
            " A..... = Audio\n"
            " V....D libx264 H.264 encoder\n"
            " A....D aac AAC encoder\n"
        )
        self.assertEqual(parse_encoder_list(output), frozenset({"libx264", "aac"}))

    def test_muxer_list_parser(self):
        output = (
            "Muxers:\n"
            " E mp4 MP4 format\n"
            " .E. matroska Matroska format\n"
            " D.. mov MOV demuxer\n"
        )
        self.assertEqual(parse_muxer_list(output), frozenset({"mp4", "matroska", "mov"}))

    def test_filter_list_parser(self):
        output = (
            "Filters:\n"
            " T.. = Timeline support\n"
            " ... null Null filter\n"
            " ..C overlay Overlay video\n"
            " TSC trim Trim input\n"
            " AV.. scale_cuda CUDA scale filter\n"
        )
        self.assertEqual(parse_filter_list(output), frozenset({"null", "overlay", "trim", "scale_cuda"}))

    def test_capability_require_methods(self):
        capabilities = FFmpegCapabilities(
            executable="ffmpeg", version="ffmpeg version test",
            configuration="--enable-gpl", license_text="GNU General Public License",
            license_kind="GPL", encoders=frozenset({"libx264"}),
            muxers=frozenset({"mp4"}), filters=frozenset({"overlay"}),
        )
        capabilities.require_encoder("libx264")
        capabilities.require_muxer("mp4")
        capabilities.require_filter("overlay")
        with self.assertRaises(FFmpegCapabilityError):
            capabilities.require_encoder("missing")
        with self.assertRaises(FFmpegCapabilityError):
            capabilities.require_muxer("missing")
        with self.assertRaises(FFmpegCapabilityError):
            capabilities.require_filter("missing")

    def test_query_ffmpeg_capabilities_parses_all_outputs(self):
        outputs = [
            b"ffmpeg version 8.0.1\nbuilt with gcc\nconfiguration: --enable-gpl --enable-libx264\n",
            b"ffmpeg is free software\nGNU General Public License version 2\n",
            b" V....D libx264 H.264 encoder\n A....D aac AAC encoder\n",
            b" .E. mp4 MP4 muxer\n",
            b" ... overlay Overlay filter\n TSC trim Trim filter\n",
        ]
        results = [
            subprocess.CompletedProcess(["ffmpeg"], 0, stdout=output, stderr=b"")
            for output in outputs
        ]
        with patch("媒体引擎.能力.require_executable", return_value="ffmpeg"), patch(
            "媒体引擎.能力.run_command", side_effect=results
        ) as run:
            caps = query_ffmpeg_capabilities()
        self.assertEqual(caps.version, "ffmpeg version 8.0.1")
        self.assertEqual(caps.configuration, "--enable-gpl --enable-libx264")
        self.assertEqual(caps.license_kind, "GPL")
        self.assertIn("libx264", caps.encoders)
        self.assertIn("aac", caps.encoders)
        self.assertIn("mp4", caps.muxers)
        self.assertIn("overlay", caps.filters)
        self.assertEqual(run.call_count, 5)

    def test_missing_ffmpeg_is_reported(self):
        with patch(
            "媒体引擎.能力.require_executable",
            side_effect=ExternalToolNotFoundError("missing"),
        ):
            with self.assertRaises(FFmpegNotFoundError):
                query_ffmpeg_capabilities()

    @unittest.skipUnless(find_executable("ffmpeg"), "ffmpeg is not installed")
    def test_real_ffmpeg_capability_smoke(self):
        capabilities = query_ffmpeg_capabilities()
        self.assertTrue(capabilities.version.startswith("ffmpeg version "))
        self.assertTrue(capabilities.encoders)
        self.assertTrue(capabilities.muxers)
        self.assertTrue(capabilities.filters)
        self.assertTrue(capabilities.license_text)


if __name__ == "__main__":
    unittest.main()
