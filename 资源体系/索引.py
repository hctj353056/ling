# -*- coding: utf-8 -*-
"""FSG 统一资源索引 0.1 解析与查询。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from defusedxml import ElementTree as ET
from urllib.parse import urlsplit, unquote
from pathlib import PurePosixPath, PureWindowsPath

from .异常 import (
    ResourceAddressError, ResourceIndexError, ResourceNotFoundError,
    ResourceTypeError,
)

MAX_INDEX_BYTES = 2 * 1024 * 1024
_INDEX_VERSION = "0.1"
_ID_RE = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_TYPE_RE = re.compile(r"(?:audio|image|video|document|font|data|binary|x-[a-z0-9][a-z0-9.-]*)\Z")
_SHA256_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
_ALLOWED_ATTRIBUTES = {
    "编号", "类型", "地址", "名称", "媒体类型",
    "哈希算法", "哈希值", "来源", "许可", "元数据",
}


@dataclass(frozen=True)
class ResourceRecord:
    """索引中的一条资源记录。"""
    id: int
    type: str
    address: str
    name: str | None = None
    media_type: str | None = None
    hash_algorithm: str | None = None
    hash_value: str | None = None
    source: str | None = None
    license: str | None = None
    metadata: str | None = None


class ResourceIndex:
    """已通过结构校验的资源索引；编号是身份键而非列表位置。"""

    def __init__(self, path: Path, version: str, records: dict[int, ResourceRecord]):
        self.path = path.resolve()
        self.version = version
        self._records = dict(records)

    @property
    def records(self) -> tuple[ResourceRecord, ...]:
        return tuple(self._records.values())

    def get(self, resource_id: int, *, expected_type: str | None = None) -> ResourceRecord:
        if isinstance(resource_id, bool) or not isinstance(resource_id, int) or resource_id < 0:
            raise ResourceNotFoundError(f"资源编号无效：{resource_id!r}")
        try:
            record = self._records[resource_id]
        except KeyError as exc:
            raise ResourceNotFoundError(f"索引中不存在资源编号：{resource_id}") from exc
        if expected_type is not None and record.type != expected_type:
            raise ResourceTypeError(
                f"资源 {resource_id} 类型为 {record.type!r}，调用方要求 {expected_type!r}"
            )
        return record

    def __contains__(self, resource_id: object) -> bool:
        return (
            isinstance(resource_id, int)
            and not isinstance(resource_id, bool)
            and resource_id >= 0
            and resource_id in self._records
        )


def _validate_address(address: str) -> None:
    if address.startswith("本地:"):
        raw = address[len("本地:"):]
        if not raw or "\\" in raw or "\x00" in raw:
            raise ResourceAddressError(f"本地资源地址格式非法：{address!r}")
        posix = PurePosixPath(raw)
        windows = PureWindowsPath(raw)
        if posix.is_absolute() or windows.is_absolute() or windows.drive:
            raise ResourceAddressError(f"0.1 不允许绝对路径：{address!r}")
        if any(part in ("", ".", "..") for part in raw.split("/")):
            raise ResourceAddressError(f"本地资源地址包含空路径段或点路径段：{address!r}")
        if unquote(raw) != raw:
            raise ResourceAddressError("本地资源地址暂不允许百分号编码")
        return
    if address.startswith("网页:"):
        raw = address[len("网页:"):]
        try:
            parsed = urlsplit(raw)
            port = parsed.port
        except ValueError as exc:
            raise ResourceAddressError(f"网络资源 URL 格式非法：{address!r}") from exc
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise ResourceAddressError(f"仅支持带主机名的 HTTP/HTTPS URL：{address!r}")
        if parsed.username is not None or parsed.password is not None:
            raise ResourceAddressError("网络资源 URL 不允许内嵌用户名或密码")
        if port is not None and not (1 <= port <= 65535):
            raise ResourceAddressError(f"网络资源端口非法：{address!r}")
        if any(ord(ch) < 32 for ch in raw):
            raise ResourceAddressError("网络资源 URL 含控制字符")
        return
    raise ResourceAddressError(f"不支持的资源地址方案：{address!r}")


def load_index(path: str | Path) -> ResourceIndex:
    """读取并严格校验 UTF-8 XML 资源索引 0.1。"""
    index_path = Path(path)
    try:
        raw = index_path.read_bytes()
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"索引文件不存在：{index_path}") from exc
    except OSError as exc:
        raise ResourceIndexError(f"无法读取索引文件 {index_path}: {exc}") from exc
    if len(raw) > MAX_INDEX_BYTES:
        raise ResourceIndexError(f"索引文件超过大小上限 {MAX_INDEX_BYTES} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ResourceIndexError("索引文件必须使用 UTF-8 编码") from exc
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ResourceIndexError("索引文件不允许声明 DTD 或实体")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ResourceIndexError(f"XML 格式错误：{exc}") from exc
    if root.tag != "资源索引":
        raise ResourceIndexError("根节点必须是 <资源索引>")
    if set(root.attrib) != {"版本"}:
        raise ResourceIndexError("根节点只允许必需属性 版本")
    if root.attrib["版本"] != _INDEX_VERSION:
        raise ResourceIndexError(f"不支持的资源索引版本：{root.attrib['版本']!r}")
    if root.text and root.text.strip():
        raise ResourceIndexError("资源索引根节点不允许混入文本")
    records: dict[int, ResourceRecord] = {}
    for child in root:
        if child.tag != "资源":
            raise ResourceIndexError(f"不支持的索引子节点：{child.tag!r}")
        if len(child) or (child.text and child.text.strip()) or (child.tail and child.tail.strip()):
            raise ResourceIndexError("资源条目必须为空元素，不允许嵌套内容或文本")
        unknown = set(child.attrib) - _ALLOWED_ATTRIBUTES
        if unknown:
            raise ResourceIndexError(f"资源条目包含未知属性：{sorted(unknown)}")
        for required in ("编号", "类型", "地址"):
            if required not in child.attrib or not child.attrib[required].strip():
                raise ResourceIndexError(f"资源条目缺少必需字段：{required}")
        raw_id = child.attrib["编号"]
        if not _ID_RE.fullmatch(raw_id):
            raise ResourceIndexError(f"资源编号格式非法：{raw_id!r}")
        resource_id = int(raw_id)
        if resource_id in records:
            raise ResourceIndexError(f"资源编号重复：{resource_id}")
        resource_type = child.attrib["类型"]
        if not _TYPE_RE.fullmatch(resource_type):
            raise ResourceIndexError(f"资源类型不受支持或格式非法：{resource_type!r}")
        address = child.attrib["地址"]
        _validate_address(address)
        algorithm = child.attrib.get("哈希算法")
        digest = child.attrib.get("哈希值")
        if (algorithm is None) != (digest is None):
            raise ResourceIndexError("哈希算法与哈希值必须同时声明")
        if algorithm is not None:
            if algorithm.upper() != "SHA-256" or not _SHA256_RE.fullmatch(digest or ""):
                raise ResourceIndexError("0.1 仅支持 64 位十六进制 SHA-256 摘要")
        media_type = child.attrib.get("媒体类型")
        if media_type is not None and ("/" not in media_type or any(ch.isspace() for ch in media_type)):
            raise ResourceIndexError(f"媒体类型格式非法：{media_type!r}")
        records[resource_id] = ResourceRecord(
            id=resource_id,
            type=resource_type,
            address=address,
            name=child.attrib.get("名称"),
            media_type=media_type,
            hash_algorithm=algorithm.upper() if algorithm else None,
            hash_value=digest.lower() if digest else None,
            source=child.attrib.get("来源"),
            license=child.attrib.get("许可"),
            metadata=child.attrib.get("元数据"),
        )
    return ResourceIndex(index_path, _INDEX_VERSION, records)
