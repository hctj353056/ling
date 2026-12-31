# -*- coding: utf-8 -*-
"""受 SSRF 防护的 HTTP(S) 资源读取器。

底层 DNS/IP 绑定交给 Microsoft AntiSSRF；本模块只负责 FSG 资源语义、
逐跳重定向、流式字节上限和错误映射。网络读取不持久化资源。
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from urllib.parse import urljoin, urlsplit, urlunsplit

from AntiSSRF import AntiSSRFError, AntiSSRFPolicy, PolicyConfigOptions
import requests

from .异常 import (
    ResourceAddressError, ResourceHTTPError, ResourceNetworkError,
    ResourceSecurityError, ResourceSizeLimitError, ResourceTypeError,
)
from .索引 import ResourceIndex, ResourceRecord


_DEFAULT_TIMEOUT = (5.0, 20.0)
_DEFAULT_MAX_BYTES = 256 * 1024 * 1024
_DEFAULT_MAX_REDIRECTS = 5
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CHUNK_SIZE = 64 * 1024


def _validate_http_url(url: str) -> str:
    """验证 URL 的外形；目标 IP 安全性由 AntiSSRF 在连接时校验。"""
    if not isinstance(url, str) or not url:
        raise ResourceAddressError("网络资源 URL 不能为空")
    if any(ord(char) < 32 or char.isspace() for char in url) or "\\" in url:
        raise ResourceAddressError("网络资源 URL 含空白、控制字符或反斜杠")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ResourceAddressError(f"网络资源 URL 格式非法：{exc}") from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ResourceAddressError("网络资源只允许带主机名的 HTTP/HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise ResourceSecurityError("网络资源 URL 不允许内嵌用户名或密码")
    if port is not None and not (1 <= port <= 65535):
        raise ResourceAddressError("网络资源 URL 端口超出有效范围")
    # Fragment 不会发送给服务器，规范化时去除，避免同一资源出现无意义变体。
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path or "/", parsed.query, ""))


def _new_secure_session():
    """创建无代理继承、逐请求执行 AntiSSRF 策略的 Requests 会话。"""
    policy = AntiSSRFPolicy(PolicyConfigOptions.EXTERNAL_ONLY_LATEST)
    # 索引 0.1 明确允许 HTTP 与 HTTPS；安全目标仍由 IP 策略约束。
    policy.allow_plain_text_http = True
    session = policy.get_antissrf_session()
    # AntiSSRF 不支持代理；Requests 默认会读取 HTTP_PROXY/HTTPS_PROXY。
    session.trust_env = False
    session.headers["User-Agent"] = "FSG-Resource-System/0.1"
    return session


@dataclass(frozen=True)
class ResolvedNetworkResource:
    """已验证索引记录对应的网络资源；open() 每次重新请求，不做持久化。"""
    record: ResourceRecord
    timeout: tuple[float, float] = _DEFAULT_TIMEOUT
    max_bytes: int = _DEFAULT_MAX_BYTES
    max_redirects: int = _DEFAULT_MAX_REDIRECTS

    def read_bytes(self) -> bytes:
        """安全读取完整响应；限制实际解压后的字节数。"""
        current_url = _validate_http_url(self.record.address[len("网页:"):])
        session = _new_secure_session()
        try:
            for hop in range(self.max_redirects + 1):
                response = None
                try:
                    response = session.get(
                        current_url,
                        stream=True,
                        timeout=self.timeout,
                        allow_redirects=False,
                    )
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("Location")
                        if not location:
                            raise ResourceHTTPError(
                                f"资源 {self.record.id} 返回重定向状态但缺少 Location"
                            )
                        if hop >= self.max_redirects:
                            raise ResourceSecurityError(
                                f"资源 {self.record.id} 重定向次数超过上限 {self.max_redirects}"
                            )
                        current_url = _validate_http_url(urljoin(current_url, location))
                        continue
                    if response.status_code >= 400:
                        raise ResourceHTTPError(
                            f"资源 {self.record.id} 请求失败，HTTP 状态码 {response.status_code}"
                        )
                    content_length = response.headers.get("Content-Length")
                    if content_length is not None:
                        try:
                            declared_length = int(content_length)
                        except ValueError as exc:
                            raise ResourceNetworkError("响应 Content-Length 格式非法") from exc
                        if declared_length < 0:
                            raise ResourceNetworkError("响应 Content-Length 不能为负数")
                        if declared_length > self.max_bytes:
                            raise ResourceSizeLimitError(
                                f"资源 {self.record.id} 声明长度超过上限 {self.max_bytes} bytes"
                            )
                    body = bytearray()
                    for chunk in response.iter_content(chunk_size=_CHUNK_SIZE):
                        if not chunk:
                            continue
                        if len(body) + len(chunk) > self.max_bytes:
                            raise ResourceSizeLimitError(
                                f"资源 {self.record.id} 实际响应超过上限 {self.max_bytes} bytes"
                            )
                        body.extend(chunk)
                    return bytes(body)
                finally:
                    if response is not None:
                        response.close()
            raise ResourceSecurityError("网络资源重定向流程意外终止")
        except (ResourceHTTPError, ResourceSecurityError, ResourceSizeLimitError,
                ResourceNetworkError, ResourceAddressError):
            raise
        except AntiSSRFError as exc:
            raise ResourceSecurityError(
                f"资源 {self.record.id} 的网络目标未通过 SSRF 安全策略"
            ) from exc
        except requests.Timeout as exc:
            raise ResourceNetworkError(f"资源 {self.record.id} 网络请求超时") from exc
        except requests.RequestException as exc:
            raise ResourceNetworkError(f"资源 {self.record.id} 网络请求失败：{exc}") from exc
        finally:
            session.close()

    def open(self) -> BytesIO:
        """返回内存中的二进制读取句柄；不会将网络内容写入磁盘。"""
        return BytesIO(self.read_bytes())


class NetworkResourceLocator:
    """按索引编号读取经过 SSRF 防护的 HTTP(S) 直接资源。"""

    def __init__(
        self,
        index: ResourceIndex,
        *,
        timeout: tuple[float, float] = _DEFAULT_TIMEOUT,
        max_bytes: int = _DEFAULT_MAX_BYTES,
        max_redirects: int = _DEFAULT_MAX_REDIRECTS,
    ):
        if (not isinstance(timeout, tuple) or len(timeout) != 2
                or any(not isinstance(value, (int, float)) or value <= 0 for value in timeout)):
            raise ValueError("timeout 必须是正数连接/读取超时二元组")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ValueError("max_bytes 必须是正整数")
        if (isinstance(max_redirects, bool) or not isinstance(max_redirects, int)
                or max_redirects < 0):
            raise ValueError("max_redirects 必须是非负整数")
        self.index = index
        self.timeout = (float(timeout[0]), float(timeout[1]))
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects

    def resolve(
        self,
        resource: int | ResourceRecord,
        *,
        expected_type: str | None = None,
    ) -> ResolvedNetworkResource:
        """解析网络资源引用；不发起请求，只有 open/read_bytes 才访问网络。"""
        if isinstance(resource, bool):
            raise ResourceAddressError("资源引用不能是布尔值")
        if isinstance(resource, int):
            record = self.index.get(resource, expected_type=expected_type)
        elif isinstance(resource, ResourceRecord):
            stored = self.index.get(resource.id, expected_type=expected_type)
            if stored != resource:
                raise ResourceAddressError("资源记录并非来自当前索引表，或内容已不匹配")
            record = stored
        else:
            raise ResourceAddressError("资源引用必须是数字编号或索引记录")
        if expected_type is not None and record.type != expected_type:
            raise ResourceTypeError(
                f"资源 {record.id} 类型为 {record.type!r}，调用方要求 {expected_type!r}"
            )
        if not record.address.startswith("网页:"):
            raise ResourceAddressError(f"资源 {record.id} 不是网络地址")
        _validate_http_url(record.address[len("网页:"):])
        return ResolvedNetworkResource(
            record=record,
            timeout=self.timeout,
            max_bytes=self.max_bytes,
            max_redirects=self.max_redirects,
        )
