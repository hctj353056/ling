# -*- coding: utf-8 -*-
"""网络资源定位器测试；不依赖真实公网服务。"""
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from AntiSSRF import AntiSSRFError, PolicyConfigOptions

from 资源体系 import (
    NetworkResourceLocator, ResourceAddressError, ResourceHTTPError,
    ResourceNetworkError, ResourceSecurityError, ResourceSizeLimitError,
    load_index,
)


class FakeResponse:
    def __init__(self, status=200, headers=None, chunks=()):
        self.status_code = status
        self.headers = headers or {}
        self._chunks = chunks
        self.closed = False

    def iter_content(self, chunk_size):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False
        self.trust_env = True

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True


class NetworkResourceLocatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.index_path = self.root / "assets.xml"
        self.index_path.write_text(
            '<资源索引 版本="0.1">'
            '<资源 编号="7" 类型="audio" 地址="网页:https://example.com/audio.wav"/>'
            '</资源索引>',
            encoding="utf-8",
        )
        self.index = load_index(self.index_path)

    def tearDown(self):
        self.temp.cleanup()

    def locator(self, **kwargs):
        return NetworkResourceLocator(self.index, **kwargs)

    def test_resolve_does_not_make_network_request(self):
        resource = self.locator().resolve(7, expected_type="audio")
        self.assertEqual(resource.record.id, 7)

    def test_secure_session_configuration(self):
        class Session:
            trust_env = True
            headers = {}

        session = Session()
        with patch("资源体系.网络.AntiSSRFPolicy") as policy_class:
            policy = policy_class.return_value
            policy.get_antissrf_session.return_value = session
            from 资源体系.网络 import _new_secure_session
            result = _new_secure_session()
        policy_class.assert_called_once_with(PolicyConfigOptions.EXTERNAL_ONLY_LATEST)
        self.assertTrue(policy.allow_plain_text_http)
        self.assertIs(result, session)
        self.assertFalse(result.trust_env)
        self.assertEqual(result.headers["User-Agent"], "FSG-Resource-System/0.1")

    def test_streaming_read_and_manual_redirect(self):
        first = FakeResponse(302, {"Location": "https://cdn.example.com/audio.wav"})
        second = FakeResponse(200, {"Content-Length": "5"}, [b"ab", b"cde"])
        session = FakeSession([first, second])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            result = self.locator().resolve(7).read_bytes()
        self.assertEqual(result, b"abcde")
        self.assertEqual(len(session.calls), 2)
        self.assertFalse(session.calls[0][1]["allow_redirects"])
        self.assertEqual(session.calls[0][0], "https://example.com/audio.wav")
        self.assertEqual(session.calls[1][0], "https://cdn.example.com/audio.wav")
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)
        self.assertTrue(session.closed)

    def test_redirect_to_private_target_is_rechecked_by_secure_session(self):
        first = FakeResponse(302, {"Location": "https://127.0.0.1/private"})
        session = FakeSession([first, AntiSSRFError("blocked")])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSecurityError):
                self.locator().resolve(7).read_bytes()
        self.assertEqual(session.calls[1][0], "https://127.0.0.1/private")

    def test_url_credentials_are_rejected(self):
        index_path = self.root / "credentials.xml"
        index_path.write_text(
            '<资源索引 版本="0.1"><资源 编号="1" 类型="audio" '
            '地址="网页:https://user:pass@example.com/a.wav"/></资源索引>',
            encoding="utf-8",
        )
        with self.assertRaises(ResourceAddressError):
            NetworkResourceLocator(load_index(index_path)).resolve(1)

    def test_https_to_http_downgrade_is_rejected(self):
        first = FakeResponse(302, {"Location": "http://cdn.example.com/audio.wav"})
        session = FakeSession([first])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSecurityError):
                self.locator().resolve(7).read_bytes()
        self.assertEqual(len(session.calls), 1)

    def test_redirect_credentials_are_rejected_before_second_request(self):
        first = FakeResponse(302, {"Location": "https://user:pass@evil.example/a"})
        session = FakeSession([first])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSecurityError):
                self.locator().resolve(7).read_bytes()
        self.assertEqual(len(session.calls), 1)

    def test_declared_and_actual_size_limits(self):
        declared = FakeResponse(200, {"Content-Length": "9"}, [])
        session = FakeSession([declared])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSizeLimitError):
                self.locator(max_bytes=8).resolve(7).read_bytes()
        actual = FakeResponse(200, {}, [b"12345", b"67890"])
        session = FakeSession([actual])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSizeLimitError):
                self.locator(max_bytes=8).resolve(7).read_bytes()

    def test_http_errors_are_reported(self):
        session = FakeSession([FakeResponse(404)])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceHTTPError):
                self.locator().resolve(7).read_bytes()

    def test_timeout_is_reported_and_session_closed(self):
        import requests
        session = FakeSession([requests.Timeout("timeout")])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceNetworkError):
                self.locator().resolve(7).read_bytes()
        self.assertTrue(session.closed)

    def test_redirect_limit_is_enforced(self):
        session = FakeSession([
            FakeResponse(302, {"Location": "/a"}),
            FakeResponse(302, {"Location": "/b"}),
        ])
        with patch("资源体系.网络._new_secure_session", return_value=session):
            with self.assertRaises(ResourceSecurityError):
                self.locator(max_redirects=1).resolve(7).read_bytes()
        self.assertEqual(len(session.calls), 2)


    def test_real_antissrf_adapter_pins_validated_public_ip(self):
        from 资源体系.网络 import _new_secure_session
        session = _new_secure_session()
        try:
            adapter = session.get_adapter("https://example.com/audio.wav")
            request = requests.Request("GET", "https://example.com/audio.wav").prepare()
            dns_answer = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 443))]
            with patch("AntiSSRF._antissrf_agent.socket.getaddrinfo", return_value=dns_answer):
                host_params, pool_kwargs = adapter.build_connection_pool_key_attributes(request, verify=True, cert=None)
            self.assertEqual(host_params["host"], "8.8.8.8")
            self.assertEqual(request.headers["Host"], "example.com")
            self.assertEqual(pool_kwargs["server_hostname"], "example.com")
            self.assertEqual(pool_kwargs["assert_hostname"], "example.com")
        finally:
            session.close()

    def test_real_antissrf_adapter_blocks_private_and_mixed_dns_answers(self):
        from 资源体系.网络 import _new_secure_session
        session = _new_secure_session()
        try:
            adapter = session.get_adapter("https://example.com/audio.wav")
            request = requests.Request("GET", "https://example.com/audio.wav").prepare()
            private_answer = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443))]
            with patch("AntiSSRF._antissrf_agent.socket.getaddrinfo", return_value=private_answer):
                with self.assertRaises(AntiSSRFError):
                    adapter.build_connection_pool_key_attributes(request, verify=True, cert=None)
            mixed_answers = [
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 443)),
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.1", 443)),
            ]
            with patch("AntiSSRF._antissrf_agent.socket.getaddrinfo", return_value=mixed_answers):
                with self.assertRaises(AntiSSRFError):
                    adapter.build_connection_pool_key_attributes(request, verify=True, cert=None)
        finally:
            session.close()


if __name__ == "__main__":
    unittest.main()
