# -*- coding: utf-8 -*-
"""统一资源访问适配层：屏蔽本地文件与 HTTP(S) 读取后端差异。"""
from __future__ import annotations
from dataclasses import dataclass
from typing import BinaryIO
from .异常 import ResourceAddressError
from .索引 import ResourceIndex, ResourceRecord
from .定位 import LocalResourceLocator
from .网络 import NetworkResourceLocator

@dataclass(frozen=True)
class ResolvedResource:
    """统一的只读资源句柄；不负责解码或持久化。"""
    record: ResourceRecord
    _backend: object

    @property
    def is_local(self) -> bool:
        return hasattr(self._backend, "path")

    @property
    def path(self):
        if not self.is_local:
            raise ResourceAddressError("网络资源没有持久本地路径")
        return self._backend.path

    def open(self) -> BinaryIO:
        return self._backend.open()

    def stream_to(self, destination: BinaryIO, *, chunk_size: int = 1024 * 1024):
        if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
            raise ValueError("chunk_size 必须是正整数")
        if not self.is_local:
            result = self._backend.stream_to(destination)
            return result.bytes_written
        total = 0
        with self.open() as source:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                written = destination.write(chunk)
                if written is not None and written != len(chunk):
                    raise OSError("目标句柄未能完整写入资源数据")
                total += len(chunk)
        return total

    def read_bytes(self) -> bytes:
        if not self.is_local:
            return self._backend.read_bytes()
        with self.open() as source:
            return source.read()


class ResourceResolver:
    """统一资源解析入口；类型校验与内容解码保持分离。"""
    def __init__(self, index: ResourceIndex, *, timeout=(5.0, 20.0),
                 max_bytes=256 * 1024 * 1024, max_redirects=5):
        self.index = index
        self._local = LocalResourceLocator(index)
        self._network = NetworkResourceLocator(
            index, timeout=timeout, max_bytes=max_bytes, max_redirects=max_redirects
        )

    def resolve(self, resource: int | ResourceRecord, *, expected_type: str | None = None):
        if isinstance(resource, bool):
            raise ResourceAddressError("资源引用不能是布尔值")
        if isinstance(resource, int):
            record = self.index.get(resource, expected_type=expected_type)
        elif isinstance(resource, ResourceRecord):
            record = self.index.get(resource.id, expected_type=expected_type)
            if record != resource:
                raise ResourceAddressError("资源记录并非来自当前索引表，或内容已不匹配")
        else:
            raise ResourceAddressError("资源引用必须是数字编号或资源记录")
        if record.address.startswith("本地:"):
            backend = self._local.resolve(record, expected_type=expected_type)
        elif record.address.startswith("网页:"):
            backend = self._network.resolve(record, expected_type=expected_type)
        else:
            raise ResourceAddressError(f"不支持的资源地址：{record.address!r}")
        return ResolvedResource(record=record, _backend=backend)
