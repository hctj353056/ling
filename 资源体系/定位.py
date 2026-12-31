# -*- coding: utf-8 -*-
"""资源定位器：首轮实现安全约束下的本地资源定位。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .异常 import (
    ResourceAddressError, ResourceNotFoundError, ResourceSecurityError,
    ResourceUnsupportedError,
)
from .索引 import ResourceIndex, ResourceRecord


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

    def resolve(self, resource: int | ResourceRecord, *, expected_type: str | None = None) -> ResolvedLocalResource:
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
            from .异常 import ResourceTypeError
            raise ResourceTypeError(
                f"资源 {record.id} 类型为 {record.type!r}，调用方要求 {expected_type!r}"
            )
        if not record.address.startswith("本地:"):
            if record.address.startswith("网页:"):
                raise ResourceUnsupportedError("HTTP/HTTPS 资源定位尚未实现；当前不会自动发起网络请求")
            raise ResourceAddressError(f"不支持的资源地址：{record.address!r}")
        relative = record.address[len("本地:"):]
        candidate = self.root.joinpath(*relative.split("/"))
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"本地资源不存在：编号 {record.id}，路径 {candidate}") from exc
        except OSError as exc:
            raise ResourceAddressError(f"无法解析本地资源路径 {candidate}: {exc}") from exc
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ResourceSecurityError(
                f"资源 {record.id} 解析后逃逸索引资源根目录：{resolved}"
            ) from exc
        if not resolved.is_file():
            raise ResourceNotFoundError(f"资源 {record.id} 不是普通文件：{resolved}")
        return ResolvedLocalResource(record=record, path=resolved)
