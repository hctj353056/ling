# -*- coding: utf-8 -*-
"""FSGVideo 本地资源准备与 FSGSVG 场景栅格化测试。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from FSGVideo import (
    FSGVideoResourceError, compile_fsgvideo, prepare_fsgvideo_assets,
)


class FSGVideoAssetPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description_path = self.root / "video.fsgvideo"
        (self.root / "scene.fsgsvg").write_text("<fsgsvg/>", encoding="utf-8")
        (self.root / "image.png").write_bytes(b"image")
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">'
            '<资源 编号="3" 类型="image" 地址="本地:image.png" 媒体类型="image/png"/>'
            '<资源 编号="4" 类型="document" 地址="本地:scene.fsgsvg" 媒体类型="application/vnd.fsgsvg+xml"/>'
            '</资源索引>',
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def xml(self, body):
        return (
            '<fsgvideo 版本="0.1" 索引表="本地:assets.xml" 宽="640" 高="480" '
            '帧率="30fps" 音频采样率="48000Hz" 时长="4s" 背景="#000000">'
            + body + '</fsgvideo>'
        )

    def compile(self, body):
        return compile_fsgvideo(self.xml(body), self.description_path)

    def test_active_svg_scene_is_rendered_once_and_reused(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<矢量场景 素材号="4" 开始="0s" 结束="1s" 顺序="0"/>'
            '<矢量场景 素材号="4" 开始="2s" 结束="3s" 顺序="1"/>'
            '</轨道>'
        )
        compiled = self.compile(body)
        with patch("FSGVideo.资源准备.compile_fsgsvg", return_value="compiled-svg") as compile_svg, patch(
            "FSGVideo.资源准备.render_fsgsvg", return_value=b"PNG-DATA"
        ) as render_svg:
            with prepare_fsgvideo_assets(compiled) as prepared:
                png_path = prepared.resource_for(4)
                self.assertTrue(png_path.is_file())
                self.assertEqual(png_path.read_bytes(), b"PNG-DATA")
                self.assertEqual(compile_svg.call_count, 1)
                render_svg.assert_called_once_with("compiled-svg", 640, 480)
        self.assertFalse(png_path.exists())

    def test_non_svg_resources_keep_original_paths(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="2s" 顺序="0"/>'
            '</轨道>'
        )
        compiled = self.compile(body)
        with patch("FSGVideo.资源准备.compile_fsgsvg") as compile_svg, patch(
            "FSGVideo.资源准备.render_fsgsvg"
        ) as render_svg:
            with prepare_fsgvideo_assets(compiled) as prepared:
                self.assertEqual(prepared.resource_for(3), self.root / "image.png")
            compile_svg.assert_not_called()
            render_svg.assert_not_called()

    def test_svg_render_failure_is_mapped_to_resource_error(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<矢量场景 素材号="4" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        compiled = self.compile(body)
        with patch("FSGVideo.资源准备.compile_fsgsvg", side_effect=ValueError("bad svg")):
            with self.assertRaises(FSGVideoResourceError):
                prepare_fsgvideo_assets(compiled)

    def test_empty_svg_render_result_is_rejected(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<矢量场景 素材号="4" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        compiled = self.compile(body)
        with patch("FSGVideo.资源准备.compile_fsgsvg", return_value="compiled"), patch(
            "FSGVideo.资源准备.render_fsgsvg", return_value=b""
        ):
            with self.assertRaises(FSGVideoResourceError):
                prepare_fsgvideo_assets(compiled)

    def test_prepared_object_rejects_use_after_close(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="2s" 顺序="0"/>'
            '</轨道>'
        )
        prepared = prepare_fsgvideo_assets(self.compile(body))
        prepared.close()
        with self.assertRaises(RuntimeError):
            prepared.resource_for(3)
        with self.assertRaises(RuntimeError):
            prepared.__enter__()

    def test_invalid_compiled_object_is_rejected(self):
        with self.assertRaises(TypeError):
            prepare_fsgvideo_assets(None)


if __name__ == "__main__":
    unittest.main()
