# -*- coding: utf-8 -*-
"""显式资源导入器测试；网络传输由受控替身模拟。"""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from 资源体系 import (
    ImportReport, ResourceAddressError, ResourceConflictError, ResourceContentTypeError,
    ResourceImporter, ResourceSecurityError,
)
from 资源体系.异常 import ResourceImportError, ResourceNetworkError
from 资源体系.网络 import NetworkTransferInfo


_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


class ResourceImporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "assets").mkdir()
        self.importer = ResourceImporter(self.root, max_bytes=1024)

    def tearDown(self):
        self.temp.cleanup()

    def fake_transfer(self, payload=_PNG, media_type="image/png", final_url=None):
        def transfer(url, destination, **kwargs):
            destination.write(payload)
            return NetworkTransferInfo(
                final_url=final_url or url,
                bytes_written=len(payload),
                declared_media_type=media_type,
            )
        return transfer

    def test_successful_import_hash_and_report(self):
        with patch("资源体系.导入.stream_url_to", side_effect=self.fake_transfer()):
            report = self.importer.import_url(
                "https://example.com/picture", "assets/picture.png", expected_type="image"
            )
        self.assertIsInstance(report, ImportReport)
        saved = self.root / "assets/picture.png"
        self.assertEqual(saved.read_bytes(), _PNG)
        self.assertEqual(report.local_path, "assets/picture.png")
        self.assertEqual(report.sha256, hashlib.sha256(_PNG).hexdigest())
        self.assertEqual(report.bytes_written, len(_PNG))
        self.assertEqual(report.declared_media_type, "image/png")
        self.assertEqual(report.detected_media_type, "image/png")
        self.assertEqual(report.status, "imported")
        self.assertTrue(report.retrieved_at.endswith("+00:00"))

    def test_end_to_end_secure_stream_transfer_into_importer(self):
        class Response:
            status_code = 200
            headers = {"Content-Type": "image/png", "Content-Length": str(len(_PNG))}
            def __init__(self):
                self.closed = False
            def iter_content(self, chunk_size):
                yield _PNG[:8]
                yield _PNG[8:]
            def close(self):
                self.closed = True

        class Session:
            def __init__(self):
                self.response = Response()
                self.trust_env = False
                self.headers = {}
                self.closed = False
            def get(self, url, **kwargs):
                self.url = url
                self.kwargs = kwargs
                return self.response
            def close(self):
                self.closed = True

        session = Session()
        with patch("资源体系.网络._new_secure_session", return_value=session):
            report = self.importer.import_url(
                "https://example.com/picture.png", "assets/e2e.png", expected_type="image"
            )
        self.assertEqual((self.root / "assets/e2e.png").read_bytes(), _PNG)
        self.assertEqual(report.sha256, hashlib.sha256(_PNG).hexdigest())
        self.assertTrue(session.response.closed)
        self.assertTrue(session.closed)
        self.assertFalse(session.kwargs["allow_redirects"])

    def test_atomic_publish_race_does_not_overwrite(self):
        with patch("资源体系.导入.stream_url_to", side_effect=self.fake_transfer()):
            with patch("资源体系.导入.os.link", side_effect=FileExistsError("raced")):
                with self.assertRaises(ResourceConflictError):
                    self.importer.import_url("https://example.com/file", "assets/race.png")
        self.assertEqual(list((self.root / "assets").iterdir()), [])

    def test_final_url_is_recorded(self):
        with patch(
            "资源体系.导入.stream_url_to",
            side_effect=self.fake_transfer(final_url="https://cdn.example.com/file.png"),
        ):
            report = self.importer.import_url("https://example.com/file.png", "assets/file.png")
        self.assertEqual(report.source_url, "https://example.com/file.png")
        self.assertEqual(report.final_url, "https://cdn.example.com/file.png")

    def test_existing_target_is_not_overwritten(self):
        target = self.root / "assets/existing.bin"
        target.write_bytes(b"original")
        with patch("资源体系.导入.stream_url_to") as transfer:
            with self.assertRaises(ResourceConflictError):
                self.importer.import_url("https://example.com/file", "assets/existing.bin")
        transfer.assert_not_called()
        self.assertEqual(target.read_bytes(), b"original")

    def test_html_response_is_rejected_and_temp_removed(self):
        html = b"<!doctype html><html><body>not a file</body></html>"
        with patch(
            "资源体系.导入.stream_url_to",
            side_effect=self.fake_transfer(html, "text/html; charset=utf-8"),
        ):
            with self.assertRaises(ResourceContentTypeError):
                self.importer.import_url("https://example.com/page", "assets/page.bin")
        self.assertFalse((self.root / "assets/page.bin").exists())
        self.assertEqual(list((self.root / "assets").glob(".fsg-import-*.part")), [])

    def test_detected_type_mismatch_is_rejected(self):
        with patch("资源体系.导入.stream_url_to", side_effect=self.fake_transfer()):
            with self.assertRaises(ResourceContentTypeError):
                self.importer.import_url(
                    "https://example.com/picture", "assets/picture.bin", expected_type="audio"
                )
        self.assertEqual(list((self.root / "assets").iterdir()), [])

    def test_invalid_paths_are_rejected(self):
        for path in ("../escape.bin", "/absolute.bin", "a/../b.bin", r"a\\b.bin", "./x.bin"):
            with self.subTest(path=path):
                with self.assertRaises(ResourceSecurityError):
                    self.importer.import_url("https://example.com/file", path)
        with self.assertRaises(ResourceAddressError):
            self.importer.import_url("https://example.com/file", "")

    def test_parent_symlink_escape_is_rejected(self):
        outside = self.root.parent / (self.root.name + "-outside")
        outside.mkdir(exist_ok=True)
        try:
            (self.root / "escape").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ResourceSecurityError):
                self.importer.import_url("https://example.com/file", "escape/file.bin")
            self.assertEqual(list(outside.iterdir()), [])
        finally:
            if outside.exists():
                for item in outside.iterdir():
                    item.unlink()
                outside.rmdir()

    def test_failed_transfer_cleans_temporary_file(self):
        def broken(url, destination, **kwargs):
            destination.write(b"partial")
            raise ResourceNetworkError("connection interrupted")
        with patch("资源体系.导入.stream_url_to", side_effect=broken):
            with self.assertRaises(ResourceImportError):
                self.importer.import_url("https://example.com/file", "assets/partial.bin")
        self.assertFalse((self.root / "assets/partial.bin").exists())
        self.assertEqual(list((self.root / "assets").glob(".fsg-import-*.part")), [])

    def test_import_does_not_modify_any_index_file(self):
        index = self.root / "assets.xml"
        index.write_text("<资源索引 版本=\"0.1\"/>", encoding="utf-8")
        original = index.read_bytes()
        with patch("资源体系.导入.stream_url_to", side_effect=self.fake_transfer()):
            report = self.importer.import_url("https://example.com/file", "assets/file.png")
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(report.local_path, "assets/file.png")

    def test_url_and_size_limits_are_enforced_before_commit(self):
        with self.assertRaises(ResourceAddressError):
            self.importer.import_url("file:///etc/passwd", "assets/file.bin")
        self.assertEqual(list((self.root / "assets").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
