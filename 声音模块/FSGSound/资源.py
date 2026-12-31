# -*- coding: utf-8 -*-
"""FSGSound 与统一资源索引的适配层。"""
from __future__ import annotations

from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from 核心.读写 import read_audio
from 资源体系 import (
    LocalResourceLocator, NetworkResourceLocator, ResourceAddressError,
    ResourceIndexError, ResourceRecord, load_index, resolve_local_address,
)

from .描述 import FSGDescription, TimelinePlan, compile_timeline, parse_fsg


def _temporary_suffix(record: ResourceRecord) -> str:
    if record.address.startswith("网页:"):
        suffix = Path(urlsplit(record.address[len("网页:"):]).path).suffix
        if re.fullmatch(r"\.[A-Za-z0-9]{1,10}", suffix or ""):
            return suffix
    return ".audio"


def load_fsg_assets(
    description: FSGDescription,
    description_path: str | Path,
):
    """读取描述文件声明的本地索引，并按编号加载音频资源。

    网络资源只写入系统临时文件供现有音频解码器读取；不会导入资源库。
    """
    source_path = Path(description_path)
    try:
        description_root = source_path.parent.resolve(strict=True)
    except OSError as exc:
        raise ResourceAddressError(
            f"无法定位 FSGSound 描述文件所在目录：{source_path.parent}"
        ) from exc
    index_path = resolve_local_address(description_root, description.index_address)
    index = load_index(index_path)
    local_locator = LocalResourceLocator(index)
    network_locator = NetworkResourceLocator(index)
    assets = {}

    for asset_id in dict.fromkeys(item.asset_id for item in description.items):
        record = index.get(asset_id, expected_type="audio")
        if record.address.startswith("本地:"):
            resource = local_locator.resolve(record, expected_type="audio")
            assets[asset_id] = read_audio(resource.path)
            continue
        if record.address.startswith("网页:"):
            resource = network_locator.resolve(record, expected_type="audio")
            temporary_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w+b", suffix=_temporary_suffix(record), delete=False
                ) as temporary:
                    temporary_path = Path(temporary.name)
                    resource.stream_to(temporary)
                assets[asset_id] = read_audio(temporary_path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
            continue
        raise ResourceAddressError(
            f"资源 {asset_id} 使用了不支持的地址方案：{record.address!r}"
        )
    return assets


def compile_fsg(
    xml_text: str,
    description_path: str | Path,
) -> TimelinePlan:
    """解析 FSGSound 文件、加载统一索引中的音频素材并编译时间轴。"""
    description = parse_fsg(xml_text)
    assets = load_fsg_assets(description, description_path)
    return compile_timeline(description, assets)
