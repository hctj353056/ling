# -*- coding: utf-8 -*-
"""FSGVideo 0.1 解析、时间轴编译与资源绑定测试。"""
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from FSGVideo import (
    FSGVideoError, FSGVideoResourceError, FSGVideoSecurityError,
    compile_fsgvideo, parse_fsgvideo,
)


class FSGVideoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description_path = self.root / "timeline.fsgvideo"
        for name in ("sound.wav", "clip.mp4", "still.png", "scene.fsgsvg"):
            (self.root / name).write_bytes(b"test-resource")
        self.write_index([
            '<资源 编号="1" 类型="audio" 地址="本地:sound.wav" 媒体类型="audio/wav"/>',
            '<资源 编号="2" 类型="video" 地址="本地:clip.mp4" 媒体类型="video/mp4"/>',
            '<资源 编号="3" 类型="image" 地址="本地:still.png" 媒体类型="image/png"/>',
            '<资源 编号="4" 类型="document" 地址="本地:scene.fsgsvg" 媒体类型="application/vnd.fsgsvg+xml"/>',
        ])

    def tearDown(self):
        self.temp.cleanup()

    def write_index(self, records):
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">' + "".join(records) + '</资源索引>',
            encoding="utf-8",
        )

    def xml(self, body=None, **overrides):
        attrs = {
            "版本": "0.1",
            "索引表": "本地:assets.xml",
            "宽": "1920",
            "高": "1080",
            "帧率": "30000/1001fps",
            "音频采样率": "48000Hz",
            "时长": "4s",
            "背景": "#000000",
        }
        attrs.update(overrides)
        attr_text = " ".join(f'{key}="{value}"' for key, value in attrs.items())
        if body is None:
            body = (
                '<轨道 编号="画面" 类型="视觉" 顺序="1">'
                '<图像 素材号="3" 开始="0s" 结束="2s" 顺序="0"/>'
                '<视频 素材号="2" 源开始="1s" 源结束="4s" 开始="2s" 顺序="1"/>'
                '<矢量场景 素材号="4" 开始="3s" 结束="5s" 顺序="2"/>'
                '</轨道>'
                '<轨道 编号="声音" 类型="音频" 顺序="0">'
                '<音频 素材号="1" 源开始="0s" 源结束="5s" 开始="0s" 响度="0.5" 顺序="0"/>'
                '</轨道>'
            )
        return f'<fsgvideo {attr_text}>{body}</fsgvideo>'

    def test_parse_builds_shared_media_timeline(self):
        document = parse_fsgvideo(self.xml())
        self.assertEqual(document.width, 1920)
        self.assertEqual(document.height, 1080)
        self.assertEqual(document.frame_rate, Fraction(30000, 1001))
        self.assertEqual(document.audio_sample_rate_hz, 48000)
        self.assertEqual(document.duration, Fraction(4))
        self.assertEqual(document.background, "#000000")
        self.assertEqual(document.resource_ids, (3, 2, 4, 1))
        self.assertEqual(document.resource_types, (
            (1, "audio"), (2, "video"), (3, "image"), (4, "document")
        ))

    def test_events_are_clipped_at_output_duration(self):
        document = parse_fsgvideo(self.xml())
        events = document.timeline.ordered_events
        audio = next(event for event in events if event.kind == "audio")
        video = next(event for event in events if event.kind == "video")
        svg = next(event for event in events if event.kind == "svg")
        self.assertEqual(audio.timeline_interval.end, Fraction(4))
        self.assertEqual(audio.source_interval.end, Fraction(4))
        self.assertEqual(video.timeline_interval.end, Fraction(4))
        self.assertEqual(video.source_interval.end, Fraction(3))
        self.assertEqual(svg.timeline_interval.end, Fraction(4))

    def test_events_starting_after_total_duration_are_omitted_but_ids_retained(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="5s" 结束="6s" 顺序="0"/>'
            '</轨道>'
        )
        document = parse_fsgvideo(self.xml(body))
        self.assertEqual(document.timeline.ordered_events, ())
        self.assertEqual(document.resource_ids, (3,))

    def test_compile_binds_all_local_resources(self):
        compiled = compile_fsgvideo(self.xml(), self.description_path)
        self.assertEqual(compiled.index_path, self.root / "assets.xml")
        self.assertEqual(
            [(item.resource_id, item.resource_type) for item in compiled.resources],
            [(1, "audio"), (2, "video"), (3, "image"), (4, "document")],
        )
        self.assertEqual(compiled.resource_for(2).path, self.root / "clip.mp4")

    def test_skipped_events_still_validate_resource_existence(self):
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="99" 开始="5s" 结束="6s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoResourceError):
            compile_fsgvideo(self.xml(body), self.description_path)

    def test_network_resources_are_rejected_before_ffmpeg(self):
        self.write_index([
            '<资源 编号="1" 类型="audio" 地址="网页:https://example.com/a.wav" 媒体类型="audio/wav"/>'
        ])
        body = (
            '<轨道 编号="声音" 类型="音频" 顺序="0">'
            '<音频 素材号="1" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoSecurityError):
            compile_fsgvideo(self.xml(body), self.description_path)

    def test_resource_type_mismatch_is_rejected(self):
        self.write_index(['<资源 编号="3" 类型="audio" 地址="本地:still.png"/>'])
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoResourceError):
            compile_fsgvideo(self.xml(body), self.description_path)

    def test_media_type_mismatch_is_rejected(self):
        self.write_index([
            '<资源 编号="3" 类型="image" 地址="本地:still.png" 媒体类型="text/html"/>'
        ])
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoResourceError):
            compile_fsgvideo(self.xml(body), self.description_path)

    def test_fsgsvg_document_media_type_is_required(self):
        self.write_index([
            '<资源 编号="4" 类型="document" 地址="本地:scene.fsgsvg"/>'
        ])
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<矢量场景 素材号="4" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoResourceError):
            compile_fsgvideo(self.xml(body), self.description_path)
        self.write_index([
            '<资源 编号="4" 类型="document" 地址="本地:scene.fsgsvg" 媒体类型="application/xml"/>'
        ])
        body = (
            '<轨道 编号="视觉" 类型="视觉" 顺序="0">'
            '<矢量场景 素材号="4" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoResourceError):
            compile_fsgvideo(self.xml(body), self.description_path)

    def test_index_path_traversal_is_rejected(self):
        with self.assertRaises(FSGVideoError):
            compile_fsgvideo(self.xml(索引表="本地:../outside.xml"), self.description_path)

    def test_dtd_and_entities_are_rejected(self):
        malicious = '<!DOCTYPE fsgvideo [<!ENTITY x "x">]>' + self.xml()
        with self.assertRaises(FSGVideoSecurityError):
            parse_fsgvideo(malicious)

    def test_nonlocal_index_is_rejected(self):
        with self.assertRaises(FSGVideoSecurityError):
            parse_fsgvideo(self.xml(索引表="网页:https://example.com/index.xml"))

    def test_invalid_root_attributes_and_dimensions_are_rejected(self):
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(额外="x"))
        with self.assertRaises(FSGVideoSecurityError):
            parse_fsgvideo(self.xml(宽="9000"))
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(背景="transparent"))

    def test_invalid_track_type_and_event_kind_are_rejected(self):
        body = '<轨道 编号="x" 类型="其他" 顺序="0"/>'
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))
        body = (
            '<轨道 编号="x" 类型="音频" 顺序="0">'
            '<视频 素材号="2" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoSecurityError):
            parse_fsgvideo(self.xml(body))

    def test_duplicate_track_ids_and_orders_are_rejected(self):
        body = (
            '<轨道 编号="x" 类型="视觉" 顺序="0"/>'
            '<轨道 编号="x" 类型="视觉" 顺序="1"/>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))
        body = (
            '<轨道 编号="x" 类型="视觉" 顺序="0"/>'
            '<轨道 编号="y" 类型="视觉" 顺序="0"/>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))

    def test_duplicate_event_order_and_cross_type_resource_use_are_rejected(self):
        body = (
            '<轨道 编号="x" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '<图像 素材号="3" 开始="1s" 结束="2s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))
        body = (
            '<轨道 编号="x" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="0s" 结束="1s" 顺序="0"/>'
            '</轨道>'
            '<轨道 编号="a" 类型="音频" 顺序="0">'
            '<音频 素材号="3" 源开始="0s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))

    def test_invalid_source_intervals_and_event_times_are_rejected(self):
        body = (
            '<轨道 编号="a" 类型="音频" 顺序="0">'
            '<音频 素材号="1" 源开始="2s" 源结束="1s" 开始="0s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))
        body = (
            '<轨道 编号="v" 类型="视觉" 顺序="0">'
            '<图像 素材号="3" 开始="1" 结束="2s" 顺序="0"/>'
            '</轨道>'
        )
        with self.assertRaises(FSGVideoError):
            parse_fsgvideo(self.xml(body))


if __name__ == "__main__":
    unittest.main()
