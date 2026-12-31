# -*- coding: utf-8 -*-
"""FSGSVG 0.1 安全解析与结构验证。"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from .异常 import FSGSVGError, FSGSVGSecurityError


SVG_NS = "http://www.w3.org/2000/svg"
MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_NODES = 100_000
MAX_DEPTH = 64
MAX_CANVAS_DIMENSION = 8192
MAX_CANVAS_PIXELS = 40_000_000
MAX_IMAGE_COUNT = 64
MAX_PATH_DATA_CHARS = 1024 * 1024
_MAX_TEXT_CHARS = 1024 * 1024

_LENGTH_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:px)?\Z")
_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")
_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]{0,127}\Z")
_RESOURCE_ID_RE = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{3,8}\Z")
_COLOR_FN_RE = re.compile(r"(?:rgb|rgba|hsl|hsla)\([0-9A-Za-z.%+\-,\s/]+\)\Z", re.IGNORECASE)
_NAMED_COLOR_RE = re.compile(r"[A-Za-z]+\Z")
_TRANSFORM_RE = re.compile(
    r"(?:translate|scale|rotate|skewX|skewY|matrix)\s*\(\s*[+\-0-9.eE,\s]+\)\s*"
)
_VIEWBOX_SPLIT_RE = re.compile(r"[\s,]+")
_POINT_SPLIT_RE = re.compile(r"[\s,]+")

_COMMON = {
    "id", "transform", "opacity", "fill", "stroke", "stroke-width",
}
_ALLOWED_ATTRS = {
    "svg": {"width", "height", "viewBox", "preserveAspectRatio"},
    "g": _COMMON | {"fill-rule", "clip-rule"},
    "rect": _COMMON | {"x", "y", "width", "height", "rx", "ry"},
    "circle": _COMMON | {"cx", "cy", "r"},
    "ellipse": _COMMON | {"cx", "cy", "rx", "ry"},
    "line": {"id", "transform", "opacity", "stroke", "stroke-width",
             "x1", "y1", "x2", "y2"},
    "polyline": _COMMON | {"points", "fill-rule"},
    "polygon": _COMMON | {"points", "fill-rule"},
    "path": _COMMON | {"d", "fill-rule", "stroke-linecap", "stroke-linejoin"},
    "text": _COMMON | {"x", "y", "dx", "dy", "font-family", "font-size",
                       "font-weight", "text-anchor"},
    "tspan": {"x", "y", "dx", "dy", "font-family", "font-size",
              "font-weight", "text-anchor", "fill", "stroke", "opacity"},
    "image": {"id", "素材号", "x", "y", "width", "height",
              "preserveAspectRatio", "transform", "opacity"},
}
_CHILDREN = {
    "svg": {"g", "rect", "circle", "ellipse", "line", "polyline",
            "polygon", "path", "text", "image"},
    "g": {"g", "rect", "circle", "ellipse", "line", "polyline",
          "polygon", "path", "text", "image"},
    "text": {"tspan"},
    "tspan": set(),
    "rect": set(), "circle": set(), "ellipse": set(), "line": set(),
    "polyline": set(), "polygon": set(), "path": set(), "image": set(),
}


@dataclass(frozen=True)
class FSGSVGDocument:
    """经安全解析与结构验证的 FSGSVG 文档。"""
    index_address: str
    svg_root: object
    image_ids: tuple[int, ...]
    canvas_width: float
    canvas_height: float


def _local_name(tag: str) -> str:
    prefix = f"{{{SVG_NS}}}"
    if not tag.startswith(prefix):
        raise FSGSVGSecurityError(f"元素不在 SVG 命名空间中：{tag!r}")
    return tag[len(prefix):]


def _finite_number(value: str, label: str) -> float:
    if not _NUMBER_RE.fullmatch(value):
        raise FSGSVGError(f"{label} 必须是有限数字：{value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise FSGSVGError(f"{label} 不能是 NaN 或无穷大")
    return number


def _length(value: str, label: str, *, positive: bool = False) -> float:
    if not _LENGTH_RE.fullmatch(value):
        raise FSGSVGError(f"{label} 只允许数字或 px 单位：{value!r}")
    number = float(value[:-2] if value.endswith("px") else value)
    if not math.isfinite(number) or (positive and number <= 0):
        raise FSGSVGError(f"{label} 数值无效：{value!r}")
    return number


def _validate_viewbox(value: str) -> None:
    parts = [part for part in _VIEWBOX_SPLIT_RE.split(value.strip()) if part]
    if len(parts) != 4:
        raise FSGSVGError("viewBox 必须包含四个数字")
    numbers = [_finite_number(part, "viewBox") for part in parts]
    if numbers[2] <= 0 or numbers[3] <= 0:
        raise FSGSVGError("viewBox 宽度和高度必须为正数")


def _validate_transform(value: str) -> None:
    remaining = value.strip()
    if not remaining:
        raise FSGSVGError("transform 不能为空")
    position = 0
    while position < len(remaining):
        while position < len(remaining) and (remaining[position].isspace() or remaining[position] == ","):
            position += 1
        if position == len(remaining):
            break
        match = _TRANSFORM_RE.match(remaining, position)
        if not match:
            raise FSGSVGSecurityError("transform 包含不支持的函数或非法字符")
        fragment = match.group(0)
        for token in re.findall(r"[+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?", fragment):
            if not math.isfinite(float(token)):
                raise FSGSVGError("transform 参数必须为有限数字")
        position = match.end()


def _validate_color(value: str, label: str) -> None:
    candidate = value.strip()
    if candidate in {"none", "currentColor", "transparent"}:
        return
    if ("url" in candidate.lower() or "var(" in candidate.lower()
            or "@" in candidate or ";" in candidate):
        raise FSGSVGSecurityError(f"{label} 不允许外部引用或 CSS 表达式")
    if (_HEX_COLOR_RE.fullmatch(candidate) or _COLOR_FN_RE.fullmatch(candidate)
            or _NAMED_COLOR_RE.fullmatch(candidate)):
        return
    raise FSGSVGError(f"{label} 颜色格式不受支持：{value!r}")


def _validate_attribute(name: str, value: str, tag: str) -> None:
    if name in {"id"}:
        if not _ID_RE.fullmatch(value):
            raise FSGSVGError(f"id 格式非法：{value!r}")
    elif name in {"x", "y", "cx", "cy", "x1", "y1", "x2", "y2",
                  "dx", "dy", "rx", "ry", "r", "stroke-width"}:
        number = _length(value, name)
        if name in {"rx", "ry", "r", "stroke-width"} and number < 0:
            raise FSGSVGError(f"{name} 不能为负数")
    elif name in {"width", "height"}:
        _length(value, name, positive=True)
    elif name == "opacity":
        number = _finite_number(value, name)
        if not 0 <= number <= 1:
            raise FSGSVGError("opacity 必须在 0 至 1 之间")
    elif name in {"fill", "stroke"}:
        _validate_color(value, name)
    elif name in {"fill-rule", "clip-rule"}:
        if value not in {"nonzero", "evenodd"}:
            raise FSGSVGError(f"{name} 只允许 nonzero/evenodd")
    elif name == "stroke-linecap":
        if value not in {"butt", "round", "square"}:
            raise FSGSVGError("stroke-linecap 值非法")
    elif name == "stroke-linejoin":
        if value not in {"miter", "round", "bevel"}:
            raise FSGSVGError("stroke-linejoin 值非法")
    elif name == "transform":
        _validate_transform(value)
    elif name == "viewBox":
        _validate_viewbox(value)
    elif name == "preserveAspectRatio":
        if not re.fullmatch(
            r"(?:none|x(?:Min|Mid|Max)Y(?:Min|Mid|Max)(?:\s+(?:meet|slice))?)",
            value,
        ):
            raise FSGSVGError("preserveAspectRatio 值非法")
    elif name == "points":
        parts = [part for part in _POINT_SPLIT_RE.split(value.strip()) if part]
        if len(parts) < (4 if tag == "polyline" else 6) or len(parts) % 2:
            raise FSGSVGError(f"{tag} points 必须是足够数量的坐标对")
        for part in parts:
            _finite_number(part, "points")
        if len(value) > MAX_PATH_DATA_CHARS:
            raise FSGSVGError("points 数据超过长度上限")
    elif name == "d":
        if not value.strip() or len(value) > MAX_PATH_DATA_CHARS:
            raise FSGSVGError("path d 不能为空或超过长度上限")
    elif name == "font-size":
        _length(value, name, positive=True)
    elif name == "font-weight":
        if value not in {"normal", "bold", "100", "200", "300", "400",
                         "500", "600", "700", "800", "900"}:
            raise FSGSVGError("font-weight 值非法")
    elif name == "text-anchor":
        if value not in {"start", "middle", "end"}:
            raise FSGSVGError("text-anchor 值非法")
    elif name == "font-family":
        if not value.strip() or len(value) > 256 or "url" in value.lower():
            raise FSGSVGError("font-family 值非法")
    elif name == "素材号":
        if not _RESOURCE_ID_RE.fullmatch(value):
            raise FSGSVGError(f"素材号必须是规范的非负十进制整数：{value!r}")


def _validate_svg_tree(svg_root) -> tuple[int, ...]:
    image_ids = []
    seen_ids = set()
    node_count = 0

    def visit(element, depth: int, parent: str | None):
        nonlocal node_count
        node_count += 1
        if node_count > MAX_NODES:
            raise FSGSVGSecurityError("SVG 元素数量超过上限")
        if depth > MAX_DEPTH:
            raise FSGSVGSecurityError("SVG 嵌套深度超过上限")
        tag = _local_name(element.tag)
        if tag not in _ALLOWED_ATTRS:
            raise FSGSVGSecurityError(f"不支持的 SVG 元素：{tag!r}")
        if parent is not None and tag not in _CHILDREN[parent]:
            raise FSGSVGSecurityError(f"{parent} 内不允许出现 {tag}")
        unknown = set(element.attrib) - _ALLOWED_ATTRS[tag]
        if unknown:
            raise FSGSVGSecurityError(f"{tag} 存在未知或不允许的属性：{sorted(unknown)}")
        for name, value in element.attrib.items():
            _validate_attribute(name, value, tag)
        if "id" in element.attrib:
            identifier = element.attrib["id"]
            if identifier in seen_ids:
                raise FSGSVGError(f"SVG id 重复：{identifier}")
            seen_ids.add(identifier)
        required = {
            "rect": {"width", "height"}, "circle": {"r"},
            "ellipse": {"rx", "ry"}, "line": {"x1", "y1", "x2", "y2"},
            "polyline": {"points"}, "polygon": {"points"}, "path": {"d"},
            "image": {"素材号", "width", "height"},
        }.get(tag, set())
        if required - set(element.attrib):
            raise FSGSVGError(f"{tag} 缺少必需属性：{sorted(required - set(element.attrib))}")
        if tag == "image":
            raw_id = element.attrib.get("素材号")
            if raw_id is None:
                raise FSGSVGError("image 必须声明素材号")
            image_ids.append(int(raw_id))
            if len(image_ids) > MAX_IMAGE_COUNT:
                raise FSGSVGSecurityError("图像引用数量超过上限")
        elif "素材号" in element.attrib:
            raise FSGSVGSecurityError("素材号 只允许出现在 image 元素")

        text_value = element.text or ""
        if tag in {"text", "tspan"}:
            if len(text_value) > _MAX_TEXT_CHARS:
                raise FSGSVGSecurityError("SVG 文本长度超过上限")
        elif text_value.strip():
            raise FSGSVGSecurityError(f"{tag} 不允许直接包含文本")

        for child in element:
            visit(child, depth + 1, tag)
            if child.tail and child.tail.strip() and tag not in {"text", "tspan"}:
                raise FSGSVGSecurityError(f"{tag} 中存在不允许的混合文本")
        if tag == "svg":
            width = _length(element.attrib["width"], "svg width", positive=True)
            height = _length(element.attrib["height"], "svg height", positive=True)
            if width > MAX_CANVAS_DIMENSION or height > MAX_CANVAS_DIMENSION:
                raise FSGSVGSecurityError("SVG 画布单边尺寸超过 8192 px")
            if width * height > MAX_CANVAS_PIXELS:
                raise FSGSVGSecurityError("SVG 画布总像素数超过上限")
            if "viewBox" not in element.attrib:
                raise FSGSVGError("svg 必须声明 viewBox")

    visit(svg_root, 1, None)
    return tuple(dict.fromkeys(image_ids))


def parse_fsgsvg(xml_text: str) -> FSGSVGDocument:
    """安全解析并验证 FSGSVG 0.1 描述。"""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise FSGSVGError("FSGSVG 输入不能为空")
    if len(xml_text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise FSGSVGSecurityError(f"FSGSVG 输入超过 {MAX_SOURCE_BYTES} bytes")
    try:
        root = ET.fromstring(xml_text)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise FSGSVGSecurityError(f"FSGSVG XML 解析失败或包含不安全结构：{exc}") from exc
    if root.tag != "fsgsvg":
        raise FSGSVGError("根节点必须是无命名空间的 <fsgsvg>")
    if set(root.attrib) != {"版本", "索引表"}:
        raise FSGSVGError("fsgsvg 根节点只允许声明 版本 和 索引表")
    if root.attrib["版本"] != "0.1":
        raise FSGSVGError(f"不支持的 FSGSVG 版本：{root.attrib['版本']!r}")
    if not root.attrib["索引表"].startswith("本地:"):
        raise FSGSVGSecurityError("第一版只支持本地:相对路径索引表")
    if len(root) != 1:
        raise FSGSVGError("fsgsvg 必须且只能包含一个 svg 根节点")
    if root.text and root.text.strip():
        raise FSGSVGError("fsgsvg 根节点不允许混入文本")
    svg_root = root[0]
    if svg_root.tag != f"{{{SVG_NS}}}svg":
        raise FSGSVGError("fsgsvg 的唯一子节点必须是 W3C SVG 命名空间中的 svg")
    if root[0].tail and root[0].tail.strip():
        raise FSGSVGError("fsgsvg 根节点不允许包含额外文本")
    image_ids = _validate_svg_tree(svg_root)
    canvas_width = _length(svg_root.attrib["width"], "svg width", positive=True)
    canvas_height = _length(svg_root.attrib["height"], "svg height", positive=True)
    return FSGSVGDocument(
        index_address=root.attrib["索引表"],
        svg_root=svg_root,
        image_ids=image_ids,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
    )
