# -*- coding: utf-8 -*-
"""资源定位器：在统一安全边界内定位本地与网络资源。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote
from typing import BinaryIO

from .异常 import (
    ResourceAddressError, ResourceNotFoundError, ResourceSecurityError,
    ResourceUnsupportedError, ResourceTypeError,
)
from .索引 import ResourceIndex, ResourceRecord


def resolve_local_address(root: str | Path, address: str) -> Path:
    """将“本地:相对路径”解析到 root 内；同时防路径穿越和符号链接逃逸。"""
    if not isinstance(address, str) or not address.startswith("本地:"):
        raise ResourceAddressError(f"不是本地资源地址：{address!r}")
    relative = address[len("本地:"):]
    if not relative or "\\" in relative or "\x00" in relative:
        raise ResourceAddressError(f"本地资源地址格式非法：{address!r}")
    posix = PurePosixPath(relative)
    windows = PureWindowsPath(relative)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise ResourceSecurityError(f"不允许本地绝对路径：{address!r}")
    if any(part in ("", ".", "..") for part in relative.split("/")):
        raise ResourceSecurityError(f"本地资源地址包含空路径段或点路径段：{address!r}")
    if unquote(relative) != relative:
        raise ResourceAddressError("本地资源地址暂不允许百分号编码")
    base = Path(root).resolve()
    candidate = base.joinpath(*relative.split("/"))
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"本地资源不存在：{candidate}") from exc
    except OSError as exc:
        raise ResourceAddressError(f"无法解析本地资源路径 {candidate}: {exc}") from exc
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ResourceSecurityError(
            f"本地资源解析后逃逸资源根目录：{resolved}"
        ) from exc
    if not resolved.is_file():
        raise ResourceNotFoundError(f"本地资源不是普通文件：{resolved}")
    return resolved


@dataclass(frozen=True)
class ResolvedLocalResource:
    """已定位的本地资源；open() 每次重新打开文件。"""
    record: ResourceRecord
    path: Path

    def open(self) -> BinaryIO:
        return self.path.open("rb")


class LocalResourceLocator:
    """将本地相对资源地址解析到索引文件目录内。"""

    def __init__(self, index: ResourceIndex):
        self.index = index
        self.root = index.path.parent.resolve()

    def resolve(
        self, resource: int | ResourceRecord, *, expected_type: str | None = None
    ) -> ResolvedLocalResource:
        if isinstance(resource, bool):
            raise ResourceAddressError("资源引用不能是布尔值")
        if isinstance(resource, int):
            record = self.index.get(resource, expected_type=expected_type)
        elif isinstance(resource, ResourceRecord):
            record = self.index.get(resource.id, expected_type=expected_type)
            if record != resource:
                raise ResourceAddressError("资源记录并非来自当前索引表，或内容已不匹配")
        else:
            raise ResourceAddressError("资源引用必须是数字编号或索引记录")
        if expected_type is not None and record.type != expected_type:
            raise ResourceTypeError(
                f"资源 {record.id} 类型为 {record.type!r}，调用方要求 {expected_type!r}"
            )
        if not record.address.startswith("本地:"):
            if record.address.startswith("网页:"):
                raise ResourceUnsupportedError(
                    "HTTP/HTTPS 资源不能交给本地定位器；请使用 NetworkResourceLocator"
                )
            raise ResourceAddressError(f"不支持的资源地址：{record.address!r}")
        resolved = resolve_local_address(self.root, record.address)
        return ResolvedLocalResource(record=record, path=resolved)
