# -*- coding: utf-8 -*-
import tempfile
import unittest
from pathlib import Path

from 资源体系 import (
    LocalResourceLocator, ResourceAddressError, ResourceIndexError,
    ResourceNotFoundError, ResourceSecurityError, ResourceTypeError,
    ResourceUnsupportedError, load_index,
)


class ResourceIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "media").mkdir()
        (self.root / "media" / "tone.wav").write_bytes(b"RIFF-test")
        self.index_path = self.root / "assets.xml"

    def tearDown(self):
        self.temp.cleanup()

    def write_index(self, body):
        self.index_path.write_text(body, encoding="utf-8")

    def test_load_and_lookup_by_stable_id_not_position(self):
        self.write_index(
            '<资源索引 版本="0.1">'
            '<资源 编号="900" 类型="image" 地址="本地:media/tone.wav"/>'
            '<资源 编号="1" 类型="audio" 地址="本地:media/tone.wav" 名称="tone"/>'
            '</资源索引>'
        )
        index = load_index(self.index_path)
        self.assertEqual(index.get(1).name, "tone")
        self.assertEqual(index.get(900).type, "image")
        self.assertEqual(len(index.records), 2)

    def test_expected_type_is_checked(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/tone.wav"/></资源索引>')
        with self.assertRaises(ResourceTypeError):
            load_index(self.index_path).get(1, expected_type="image")

    def test_local_resource_resolves_relative_to_index_file(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/tone.wav"/></资源索引>')
        index = load_index(self.index_path)
        resolved = LocalResourceLocator(index).resolve(1, expected_type="audio")
        self.assertEqual(resolved.path, (self.root / "media" / "tone.wav").resolve())
        with resolved.open() as handle:
            self.assertEqual(handle.read(), b"RIFF-test")

    def test_missing_id_and_file_are_reported(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/missing.wav"/></资源索引>')
        index = load_index(self.index_path)
        with self.assertRaises(ResourceNotFoundError):
            index.get(2)
        with self.assertRaises(ResourceNotFoundError):
            LocalResourceLocator(index).resolve(1)

    def test_forged_resource_record_is_rejected(self):
        from 资源体系 import ResourceRecord
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/tone.wav"/></资源索引>')
        index = load_index(self.index_path)
        forged = ResourceRecord(id=1, type="audio", address="本地:../../outside.wav")
        with self.assertRaises(ResourceAddressError):
            LocalResourceLocator(index).resolve(forged)

    def test_contains_rejects_bool_and_non_integer_ids(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/tone.wav"/></资源索引>')
        index = load_index(self.index_path)
        self.assertIn(1, index)
        self.assertNotIn(True, index)
        self.assertNotIn("1", index)

    def test_web_resource_is_not_silently_fetched(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="网页:https://example.com/a.wav"/></资源索引>')
        with self.assertRaises(ResourceUnsupportedError):
            LocalResourceLocator(load_index(self.index_path)).resolve(1)

    def test_duplicate_ids_are_rejected(self):
        self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:a.wav"/><资源 编号="1" 类型="image" 地址="本地:b.png"/></资源索引>')
        with self.assertRaises(ResourceIndexError):
            load_index(self.index_path)

    def test_noncanonical_ids_are_rejected(self):
        for value in ("01", "-1", "1.0", "abc", ""):
            with self.subTest(value=value):
                self.write_index(f'<资源索引 版本="0.1"><资源 编号="{value}" 类型="audio" 地址="本地:a.wav"/></资源索引>')
                with self.assertRaises(ResourceIndexError):
                    load_index(self.index_path)

    def test_unknown_version_root_attribute_and_child_are_rejected(self):
        cases = [
            '<资源索引 版本="9.0"/>',
            '<资源索引 版本="0.1" extra="x"/>',
            '<wrong 版本="0.1"/>',
            '<资源索引 版本="0.1"><未知/></资源索引>',
            '<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:a.wav" extra="x"/></资源索引>',
        ]
        for xml in cases:
            with self.subTest(xml=xml):
                self.write_index(xml)
                with self.assertRaises(ResourceIndexError):
                    load_index(self.index_path)

    def test_hash_fields_must_be_paired_and_valid(self):
        invalid = [
            '<资源 编号="1" 类型="audio" 地址="本地:a.wav" 哈希算法="SHA-256"/>',
            '<资源 编号="1" 类型="audio" 地址="本地:a.wav" 哈希算法="MD5" 哈希值="00000000000000000000000000000000"/>',
            '<资源 编号="1" 类型="audio" 地址="本地:a.wav" 哈希算法="SHA-256" 哈希值="bad"/>',
        ]
        for item in invalid:
            self.write_index(f'<资源索引 版本="0.1">{item}</资源索引>')
            with self.assertRaises(ResourceIndexError):
                load_index(self.index_path)

    def test_unsafe_local_paths_are_rejected(self):
        for address in ("本地:../outside.wav", "本地:/etc/passwd", "本地:C:/secret.wav", "本地:media\\tone.wav", "本地:media//tone.wav"):
            with self.subTest(address=address):
                self.write_index(f'<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="{address}"/></资源索引>')
                with self.assertRaises(ResourceAddressError):
                    load_index(self.index_path)

    def test_symlink_escape_is_rejected(self):
        outside = self.root.parent / (self.root.name + "-outside.wav")
        outside.write_bytes(b"outside")
        link = self.root / "media" / "escape.wav"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("当前运行环境不支持创建符号链接")
        try:
            self.write_index('<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="本地:media/escape.wav"/></资源索引>')
            with self.assertRaises(ResourceSecurityError):
                LocalResourceLocator(load_index(self.index_path)).resolve(1)
        finally:
            outside.unlink(missing_ok=True)

    def test_web_url_credentials_and_unsupported_scheme_are_rejected(self):
        for address in ("网页:ftp://example.com/a.wav", "网页:https://user:pass@example.com/a.wav", "网页:https:///missing-host"):
            with self.subTest(address=address):
                self.write_index(f'<资源索引 版本="0.1"><资源 编号="1" 类型="audio" 地址="{address}"/></资源索引>')
                with self.assertRaises(ResourceAddressError):
                    load_index(self.index_path)

    def test_dtd_and_oversized_index_are_rejected(self):
        self.write_index('<!DOCTYPE x [<!ENTITY a "b">]><资源索引 版本="0.1"/>')
        with self.assertRaises(ResourceIndexError):
            load_index(self.index_path)
        self.index_path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
        with self.assertRaises(ResourceIndexError):
            load_index(self.index_path)


if __name__ == "__main__":
    unittest.main()
