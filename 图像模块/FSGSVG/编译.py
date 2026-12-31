# -*- coding: utf-8 -*-
"""FSGSVG 资源绑定、标准 SVG 编译与 PNG 渲染。"""
from __future__ import annotations

import base64
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import math
import xml.etree.ElementTree as StdET
from pathlib import Path

import filetype

from 资源体系 import (
    LocalResourceLocator, NetworkResourceLocator, ResourceIndex,
    load_index, resolve_local_address,
)

from .描述 import (
    MAX_CANVAS_DIMENSION, MAX_CANVAS_PIXELS, MAX_DEPTH, SVG_NS,
    FSGSVGDocument, parse_fsgsvg,
)
from .异常 import FSGSVGError, FSGSVGResourceError, FSGSVGSecurityError


MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 64 * 1024 * 1024
MAX_RENDERED_PNG_BYTES = 128 * 1024 * 1024
_ALLOWED_IMAGE_MIME = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
}
_MIME_ALIAS = {"image/jpg": "image/jpeg"}


@dataclass(frozen=True)
class CompiledFSGSVG:
    """资源已内嵌、可交给 SVG 渲染器的标准 SVG 文档。"""
    svg_text: str
    resource_ids: tuple[int, ...]
    resource_mime_types: tuple[tuple[int, str], ...]
    canvas_width: float
    canvas_height: float


def _read_local_image(locator, record, max_bytes: int) -> bytes:
    resolved = locator.resolve(record, expected_type="image")
    if resolved.path.stat().st_size > max_bytes:
        raise FSGSVGSecurityError(
            f"图像资源 {record.id} 超过单文件大小上限 {max_bytes} bytes"
        )
    with resolved.open() as source:
        data = source.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FSGSVGSecurityError(
            f"图像资源 {record.id} 实际读取大小超过上限 {max_bytes} bytes"
        )
    return data


def _load_image_bytes(index: ResourceIndex, record, local_locator, network_locator) -> bytes:
    if record.address.startswith("本地:"):
        return _read_local_image(local_locator, record, MAX_IMAGE_BYTES)
    if record.address.startswith("网页:"):
        return network_locator.resolve(record, expected_type="image").read_bytes()
    raise FSGSVGResourceError(f"图像资源 {record.id} 地址方案不支持")


def _image_data_uri(index: ResourceIndex, image_id: int, local_locator, network_locator):
    record = index.get(image_id, expected_type="image")
    try:
        data = _load_image_bytes(index, record, local_locator, network_locator)
    except FSGSVGError:
        raise
    except Exception as exc:
        raise FSGSVGResourceError(f"无法读取图像资源 {image_id}：{exc}") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise FSGSVGSecurityError(
            f"图像资源 {image_id} 超过单文件大小上限 {MAX_IMAGE_BYTES} bytes"
        )
    kind = filetype.guess(data)
    detected = kind.mime if kind is not None else None
    if detected not in _ALLOWED_IMAGE_MIME:
        raise FSGSVGResourceError(
            f"图像资源 {image_id} 不是第一版支持的栅格格式：{detected!r}"
        )
    declared = _MIME_ALIAS.get((record.media_type or "").split(";", 1)[0].strip().lower(),
                               (record.media_type or "").split(";", 1)[0].strip().lower())
    if declared and declared != detected:
        raise FSGSVGResourceError(
            f"图像资源 {image_id} 声明 MIME {declared!r} 与文件头检测 {detected!r} 不一致"
        )
    if record.hash_value:
        if record.hash_algorithm.upper() != "SHA-256":
            raise FSGSVGResourceError(f"图像资源 {image_id} 声明了不支持的摘要算法")
        actual = hashlib.sha256(data).hexdigest()
        if actual.lower() != record.hash_value.lower():
            raise FSGSVGResourceError(f"图像资源 {image_id} 的 SHA-256 校验失败")
    return f"data:{detected};base64," + base64.b64encode(data).decode("ascii"), detected, len(data)


def compile_fsgsvg(
    xml_text: str,
    description_path: str | Path,
    *,
    max_total_image_bytes: int = MAX_TOTAL_IMAGE_BYTES,
) -> CompiledFSGSVG:
    """解析 FSGSVG，读取索引图像并生成无外链的标准 SVG XML。"""
    if (isinstance(max_total_image_bytes, bool)
            or not isinstance(max_total_image_bytes, int)
            or not 1 <= max_total_image_bytes <= MAX_TOTAL_IMAGE_BYTES):
        raise ValueError(f"max_total_image_bytes 必须在 1 至 {MAX_TOTAL_IMAGE_BYTES} 之间")
    document: FSGSVGDocument = parse_fsgsvg(xml_text)
    try:
        base = Path(description_path).parent.resolve(strict=True)
        index_path = resolve_local_address(base, document.index_address)
        index = load_index(index_path)
        local_locator = LocalResourceLocator(index)
        network_locator = NetworkResourceLocator(index, max_bytes=MAX_IMAGE_BYTES)
        uri_by_id = {}
        mime_by_id = {}
        total_bytes = 0
        for image_id in document.image_ids:
            if image_id in uri_by_id:
                continue
            data_uri, mime_type, byte_count = _image_data_uri(
                index, image_id, local_locator, network_locator
            )
            total_bytes += byte_count
            if total_bytes > max_total_image_bytes:
                raise FSGSVGSecurityError(
                    f"图像资源总量超过上限 {max_total_image_bytes} bytes"
                )
            uri_by_id[image_id] = data_uri
            mime_by_id[image_id] = mime_type
    except FSGSVGError:
        raise
    except Exception as exc:
        raise FSGSVGResourceError(f"FSGSVG 资源绑定失败：{exc}") from exc

    svg_root = deepcopy(document.svg_root)
    for element in svg_root.iter():
        if element.tag == f"{{{SVG_NS}}}image":
            image_id = int(element.attrib.pop("素材号"))
            if "href" in element.attrib or "{http://www.w3.org/1999/xlink}href" in element.attrib:
                raise FSGSVGSecurityError("image 不允许自带 href/xlink:href")
            element.attrib["href"] = uri_by_id[image_id]

    StdET.register_namespace("", SVG_NS)
    svg_text = StdET.tostring(svg_root, encoding="unicode", method="xml")
    return CompiledFSGSVG(
        svg_text=svg_text,
        resource_ids=document.image_ids,
        resource_mime_types=tuple(sorted(mime_by_id.items())),
        canvas_width=document.canvas_width,
        canvas_height=document.canvas_height,
    )


def render_fsgsvg(
    compiled: CompiledFSGSVG,
    *,
    width: int | None = None,
    height: int | None = None,
) -> bytes:
    """将已规范化的 SVG 渲染为 PNG；背景默认透明。"""
    if not isinstance(compiled, CompiledFSGSVG):
        raise TypeError("compiled 必须是 CompiledFSGSVG")
    for name, value in (("width", width), ("height", height)):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int)
            or value <= 0 or value > MAX_CANVAS_DIMENSION
        ):
            raise FSGSVGSecurityError(
                f"渲染 {name} 必须是 1 至 {MAX_CANVAS_DIMENSION} 的整数"
            )
    if width is not None and height is not None:
        output_width, output_height = width, height
    elif width is not None:
        output_width = width
        output_height = max(1, math.ceil(compiled.canvas_height * width / compiled.canvas_width))
    elif height is not None:
        output_height = height
        output_width = max(1, math.ceil(compiled.canvas_width * height / compiled.canvas_height))
    else:
        output_width = math.ceil(compiled.canvas_width)
        output_height = math.ceil(compiled.canvas_height)
    if (output_width > MAX_CANVAS_DIMENSION or output_height > MAX_CANVAS_DIMENSION
            or output_width * output_height > MAX_CANVAS_PIXELS):
        raise FSGSVGSecurityError("渲染目标尺寸或总像素数超过上限")
    try:
        import resvg_py
    except ImportError as exc:
        raise FSGSVGError(
            "缺少 resvg_py；请安装图像模块/requirements.txt"
        ) from exc
    try:
        png = resvg_py.svg_to_bytes(
            svg_string=compiled.svg_text,
            width=width,
            height=height,
            max_depth=MAX_DEPTH,
        )
    except Exception as exc:
        raise FSGSVGError(f"SVG 静态渲染失败：{exc}") from exc
    if len(png) > MAX_RENDERED_PNG_BYTES:
        raise FSGSVGSecurityError("PNG 输出超过大小上限")
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise FSGSVGError("渲染器未返回有效 PNG 数据")
    return png
