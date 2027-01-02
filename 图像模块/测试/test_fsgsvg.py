# -*- coding: utf-8 -*-
"""FSGSVG 安全解析、资源绑定与渲染测试。"""
import hashlib
import io
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

import resvg_py

from FSGSVG import (
    FSGSVGError, FSGSVGResourceError, FSGSVGSecurityError,
    compile_fsgsvg, parse_fsgsvg, render_fsgsvg,
)


class FSGSVGTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description_path = self.root / "drawing.fsgsvg"
        self.png = resvg_py.svg_to_bytes(
            svg_string='<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1" viewBox="0 0 1 1"><rect width="1" height="1" fill="#ff0000"/></svg>'
        )
        self.write_index([])

    def tearDown(self):
        self.temp.cleanup()

    def write_index(self, records):
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">' + "".join(records) + '</资源索引>',
            encoding="utf-8",
        )

    def xml(self, body="", width="2", height="2", viewbox="0 0 2 2"):
        return (
            '<fsgsvg 版本="0.1" 索引表="本地:assets.xml">'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="{viewbox}">'
            f'{body}'
            '</svg></fsgsvg>'
        )

    @staticmethod
    def png_dimensions(png):
        return struct.unpack(">II", png[16:24])

    @staticmethod
    def png_first_pixel_alpha(png):
        offset = 8
        compressed = bytearray()
        while offset < len(png):
            size = struct.unpack(">I", png[offset:offset + 4])[0]
            kind = png[offset + 4:offset + 8]
            data = png[offset + 8:offset + 8 + size]
            offset += 12 + size
            if kind == b"IDAT":
                compressed.extend(data)
            if kind == b"IEND":
                break
        raw = zlib.decompress(bytes(compressed))
        # For a 1x1 RGBA pixel, all PNG filters have zero left/up predictors.
        return raw[4]

    def test_parse_fsgsvg_structure(self):
        doc = parse_fsgsvg(self.xml('<rect x="0" y="0" width="1" height="1" fill="#ff0000"/>'))
        self.assertEqual(doc.index_address, "本地:assets.xml")
        self.assertEqual(doc.image_ids, ())
        self.assertEqual(doc.canvas_width, 2)

    def test_compile_and_render_local_image(self):
        (self.root / "pixel.png").write_bytes(self.png)
        digest = hashlib.sha256(self.png).hexdigest()
        self.write_index([
            '<资源 编号="7" 类型="image" 地址="本地:pixel.png" 媒体类型="image/png" '
            f'哈希算法="SHA-256" 哈希值="{digest}"/>'
        ])
        compiled = compile_fsgsvg(
            self.xml('<image 素材号="7" x="0" y="0" width="2" height="2"/>'),
            self.description_path,
        )
        self.assertEqual(compiled.resource_ids, (7,))
        self.assertEqual(compiled.resource_mime_types, ((7, "image/png"),))
        self.assertIn("data:image/png;base64,", compiled.svg_text)
        self.assertNotIn("素材号", compiled.svg_text)
        self.assertNotIn("pixel.png", compiled.svg_text)
        rendered = render_fsgsvg(compiled)
        self.assertTrue(rendered.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(self.png_dimensions(rendered), (2, 2))

    def test_transparent_background_is_preserved(self):
        compiled = compile_fsgsvg(self.xml(), self.description_path)
        png = render_fsgsvg(compiled)
        self.assertEqual(self.png_dimensions(png), (2, 2))
        self.assertEqual(png[25], 6)  # PNG RGBA color type
        one_pixel = render_fsgsvg(
            compile_fsgsvg(self.xml(width="1", height="1", viewbox="0 0 1 1"), self.description_path)
        )
        self.assertEqual(self.png_first_pixel_alpha(one_pixel), 0)

    def test_network_image_uses_unified_network_locator(self):
        self.write_index([
            '<资源 编号="9" 类型="image" 地址="网页:https://example.com/pixel.png" 媒体类型="image/png"/>'
        ])
        png_bytes = self.png

        class Resolved:
            def open(self):
                return io.BytesIO(png_bytes)

        class Resolver:
            def __init__(self, index, **kwargs):
                self.index = index

            def resolve(self, record, expected_type=None):
                if record.id != 9 or expected_type != "image":
                    raise AssertionError("统一资源解析器收到错误的资源引用或类型")
                return Resolved()

        with patch("FSGSVG.编译.ResourceResolver", Resolver):
            compiled = compile_fsgsvg(
                self.xml('<image 素材号="9" x="0" y="0" width="1" height="1"/>'),
                self.description_path,
            )
        self.assertIn("data:image/png;base64,", compiled.svg_text)

    def test_declared_hash_mismatch_is_rejected(self):
        (self.root / "pixel.png").write_bytes(self.png)
        self.write_index([
            '<资源 编号="1" 类型="image" 地址="本地:pixel.png" 媒体类型="image/png" '
            '哈希算法="SHA-256" 哈希值="' + "0" * 64 + '"/>'
        ])
        with self.assertRaises(FSGSVGResourceError):
            compile_fsgsvg(
                self.xml('<image 素材号="1" x="0" y="0" width="1" height="1"/>'),
                self.description_path,
            )

    def test_resource_type_mismatch_is_rejected(self):
        (self.root / "pixel.png").write_bytes(self.png)
        self.write_index(['<资源 编号="1" 类型="audio" 地址="本地:pixel.png"/>'])
        with self.assertRaises(FSGSVGResourceError):
            compile_fsgsvg(
                self.xml('<image 素材号="1" x="0" y="0" width="1" height="1"/>'),
                self.description_path,
            )

    def test_missing_resource_id_is_rejected(self):
        with self.assertRaises(FSGSVGResourceError):
            compile_fsgsvg(
                self.xml('<image 素材号="99" x="0" y="0" width="1" height="1"/>'),
                self.description_path,
            )

    def test_index_path_traversal_is_rejected(self):
        xml = self.xml().replace("本地:assets.xml", "本地:../outside.xml")
        with self.assertRaises(FSGSVGError):
            compile_fsgsvg(xml, self.description_path)

    def test_dtd_and_entities_are_rejected(self):
        xml = '<!DOCTYPE fsgsvg [<!ENTITY x "x">]>' + self.xml()
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(xml)

    def test_script_unknown_element_and_event_attributes_are_rejected(self):
        samples = [
            self.xml('<script/>'),
            self.xml('<rect width="1" height="1" onload="alert(1)"/>'),
            self.xml('<foreignObject/>'),
            self.xml('<rect width="1" height="1" style="fill:red"/>'),
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                with self.assertRaises(FSGSVGSecurityError):
                    parse_fsgsvg(sample)

    def test_external_href_and_css_url_are_rejected(self):
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml('<image 素材号="1" href="https://evil.example/a.png" width="1" height="1"/>'))
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml('<rect width="1" height="1" fill="url(https://evil.example/a)"/>'))

    def test_wrong_namespace_and_unknown_attributes_are_rejected(self):
        with self.assertRaises(FSGSVGError):
            parse_fsgsvg('<fsgsvg 版本="0.1" 索引表="本地:assets.xml"><svg width="2" height="2" viewBox="0 0 2 2"/></fsgsvg>')
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml('<rect width="1" height="1" onclick="x"/>'))

    def test_invalid_numeric_values_and_canvas_limits_are_rejected(self):
        with self.assertRaises(FSGSVGError):
            parse_fsgsvg(self.xml('<rect width="NaN" height="1"/>'))
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml(width="9000", height="2", viewbox="0 0 9000 2"))

    def test_duplicate_ids_and_invalid_image_ids_are_rejected(self):
        with self.assertRaises(FSGSVGError):
            parse_fsgsvg(self.xml('<g id="x"/><g id="x"/>'))
        with self.assertRaises(FSGSVGError):
            parse_fsgsvg(self.xml('<image 素材号="01" width="1" height="1"/>'))

    def test_render_output_limits_are_enforced(self):
        compiled = compile_fsgsvg(self.xml(), self.description_path)
        with self.assertRaises(FSGSVGSecurityError):
            render_fsgsvg(compiled, width=8192, height=8192)
        with self.assertRaises(FSGSVGSecurityError):
            render_fsgsvg(compiled, width=9000)

    def test_xml_input_and_nesting_depth_limits(self):
        from FSGSVG.描述 import MAX_SOURCE_BYTES
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(" " * (MAX_SOURCE_BYTES + 1) + self.xml())
        body = "<g>" * 65 + "</g>" * 65
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml(body))

    def test_total_embedded_image_bytes_limit(self):
        (self.root / "pixel.png").write_bytes(self.png)
        self.write_index(['<资源 编号="1" 类型="image" 地址="本地:pixel.png" 媒体类型="image/png"/>'])
        with self.assertRaises(FSGSVGSecurityError):
            compile_fsgsvg(
                self.xml('<image 素材号="1" x="0" y="0" width="1" height="1"/>'),
                self.description_path,
                max_total_image_bytes=1,
            )

    def test_resource_count_limit(self):
        body = "".join(
            f'<image 素材号="{i}" x="0" y="0" width="1" height="1"/>'
            for i in range(65)
        )
        with self.assertRaises(FSGSVGSecurityError):
            parse_fsgsvg(self.xml(body))


if __name__ == "__main__":
    unittest.main()
