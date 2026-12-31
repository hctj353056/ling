# -*- coding: utf-8 -*-
"""FSGVideo 渲染执行器失败清理和输出路径保护测试。"""
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from 媒体引擎 import (
    ExternalToolProcessError, ExternalToolTimeoutError, FFmpegCapabilities,
)
from FSGVideo.渲染执行 import _atomic_rename_no_replace
from FSGVideo import (
    FSGVideoRenderError, compile_fsgvideo,
    prepare_fsgvideo_assets, render_fsgvideo,
)


VIDEO_FILTERS = {
    "color", "scale", "pad", "overlay", "fps", "trim",
    "setpts", "settb", "format",
}


class RenderExecutionSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "still.png").write_bytes(b"not decoded in this failure test")
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">'
            '<资源 编号="3" 类型="image" 地址="本地:still.png" 媒体类型="image/png"/>'
            '</资源索引>', encoding="utf-8")
        self.compiled = compile_fsgvideo(
            '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" '
            '宽="640" 高="480" 帧率="30fps" 音频采样率="48000Hz" '
            '时长="1s" 背景="#000000">'
            '<轨道 编号="画面" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道></fsgvideo>',
            self.root / "project.fsgvideo")
        self.capabilities = FFmpegCapabilities(
            executable="ffmpeg", version="ffmpeg version test",
            configuration="", license_text="", license_kind="unknown",
            encoders=frozenset({"libx264"}), muxers=frozenset({"mp4"}),
            filters=frozenset(VIDEO_FILTERS))

    def tearDown(self):
        self.temp.cleanup()

    def test_atomic_no_replace_publication_moves_complete_file(self):
        source = self.root / "complete.tmp"
        target = self.root / "complete.mp4"
        source.write_bytes(b"complete data")
        method = _atomic_rename_no_replace(source, target)
        self.assertIn(method, {"renameat2_noreplace", "hardlink_noreplace", "rename"})
        self.assertEqual(target.read_bytes(), b"complete data")

    def test_atomic_no_replace_never_replaces_existing_target(self):
        source = self.root / "new.tmp"
        target = self.root / "existing.mp4"
        source.write_bytes(b"new data")
        target.write_bytes(b"existing data")
        with self.assertRaises(FileExistsError):
            _atomic_rename_no_replace(source, target)
        self.assertEqual(target.read_bytes(), b"existing data")
        self.assertEqual(source.read_bytes(), b"new data")

    def test_failed_ffmpeg_does_not_publish_partial_output(self):
        target = self.root / "failed.mp4"
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with patch(
                "FSGVideo.渲染执行.run_command",
                side_effect=ExternalToolProcessError(
                    ("ffmpeg",), 1, b"", b"synthetic encode failure"),
            ):
                with self.assertRaises(FSGVideoRenderError):
                    render_fsgvideo(
                        prepared, (), self.capabilities, target)
        self.assertFalse(target.exists())
        self.assertEqual(
            {item.name for item in self.root.iterdir()},
            {"still.png", "assets.xml"},
        )

    def test_unsupported_atomic_publish_fails_without_copy_fallback(self):
        target = self.root / "shared-storage.mp4"

        def fake_ffmpeg(command, timeout=None):
            Path(command[-1]).write_bytes(b"verified temporary mp4")
            return SimpleNamespace(returncode=0)
        verified = SimpleNamespace(first_stream=lambda _kind: None)
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with patch("FSGVideo.渲染执行.run_command", side_effect=fake_ffmpeg), patch(
                "FSGVideo.渲染执行._validate_rendered_file", return_value=verified
            ), patch(
                "FSGVideo.渲染执行._atomic_rename_no_replace", side_effect=OSError("Operation not permitted")
            ):
                with self.assertRaisesRegex(FSGVideoRenderError, "无法原子发布 MP4"):
                    render_fsgvideo(prepared, (), self.capabilities, target)
        self.assertFalse(target.exists())
        self.assertEqual(
            {item.name for item in self.root.iterdir()},
            {"still.png", "assets.xml"},
        )

    def test_render_timeout_cleans_partial_output(self):
        target = self.root / "timeout.mp4"
        def fake_timeout(command, timeout=None):
            Path(command[-1]).write_bytes(b"partial output")
            raise ExternalToolTimeoutError(tuple(map(str, command)), timeout)
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with patch("FSGVideo.渲染执行.run_command", side_effect=fake_timeout) as mocked:
                with self.assertRaisesRegex(FSGVideoRenderError, "超时"):
                    render_fsgvideo(
                        prepared, (), self.capabilities, target, timeout=0.01
                    )
        self.assertEqual(mocked.call_args.kwargs["timeout"], 0.01)
        self.assertFalse(target.exists())
        self.assertEqual(
            {item.name for item in self.root.iterdir()},
            {"still.png", "assets.xml"},
        )

    def test_disk_full_cleans_partial_output_and_does_not_publish(self):
        target = self.root / "disk-full.mp4"
        def fake_disk_full(command, timeout=None):
            Path(command[-1]).write_bytes(b"partial output")
            raise ExternalToolProcessError(
                tuple(map(str, command)), 1, b"", b"No space left on device"
            )
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with patch("FSGVideo.渲染执行.run_command", side_effect=fake_disk_full):
                with self.assertRaisesRegex(FSGVideoRenderError, "No space left"):
                    render_fsgvideo(prepared, (), self.capabilities, target)
        self.assertFalse(target.exists())
        self.assertEqual(
            {item.name for item in self.root.iterdir()},
            {"still.png", "assets.xml"},
        )

    def test_non_mp4_extension_is_rejected(self):
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with self.assertRaisesRegex(ValueError, r"\.mp4"):
                render_fsgvideo(
                    prepared, (), self.capabilities, self.root / "output.mkv")

    def test_missing_output_directory_is_reported(self):
        with prepare_fsgvideo_assets(self.compiled) as prepared:
            with self.assertRaises(FSGVideoRenderError):
                render_fsgvideo(
                    prepared, (), self.capabilities,
                    self.root / "missing" / "output.mp4")


if __name__ == "__main__":
    unittest.main()
