# -*- coding: utf-8 -*-
"""统一资源访问适配层测试。"""
from pathlib import Path
import io
import tempfile
import unittest
from 资源体系 import ResourceAddressError, ResourceResolver, ResourceTypeError, load_index

class ResourceResolverTests(unittest.TestCase):
    def test_local_resource_uniform_read_and_stream_interface(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "asset.bin").write_bytes(b"fsg-resource")
            index_path = root / "index.xml"
            index_path.write_text(
                '<资源索引 版本="0.1"><资源 编号="7" 类型="binary" 地址="本地:asset.bin"/></资源索引>',
                encoding="utf-8",
            )
            resource = ResourceResolver(load_index(index_path)).resolve(7, expected_type="binary")
            self.assertTrue(resource.is_local)
            self.assertEqual(resource.path, (root / "asset.bin").resolve())
            self.assertEqual(resource.read_bytes(), b"fsg-resource")
            output = io.BytesIO()
            self.assertEqual(resource.stream_to(output, chunk_size=3), len(b"fsg-resource"))
            self.assertEqual(output.getvalue(), b"fsg-resource")

    def test_expected_type_is_checked_before_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "asset.bin").write_bytes(b"x")
            index_path = root / "index.xml"
            index_path.write_text(
                '<资源索引 版本="0.1"><资源 编号="7" 类型="binary" 地址="本地:asset.bin"/></资源索引>',
                encoding="utf-8",
            )
            resolver = ResourceResolver(load_index(index_path))
            with self.assertRaises(ResourceTypeError):
                resolver.resolve(7, expected_type="audio")

    def test_network_resource_does_not_expose_local_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            index_path = Path(temporary) / "index.xml"
            index_path.write_text(
                '<资源索引 版本="0.1"><资源 编号="8" 类型="image" 地址="网页:https://example.com/a.png"/></资源索引>',
                encoding="utf-8",
            )
            resource = ResourceResolver(load_index(index_path)).resolve(8, expected_type="image")
            self.assertFalse(resource.is_local)
            with self.assertRaises(ResourceAddressError):
                _ = resource.path

if __name__ == "__main__":
    unittest.main()
