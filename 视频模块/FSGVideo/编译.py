# -*- coding: utf-8 -*-
"""FSGVideo 资源索引绑定与本地资源校验。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from 资源体系 import LocalResourceLocator, load_index, resolve_local_address
from 资源体系.异常 import ResourceSecurityError

from .描述 import FSGVideoDocument, parse_fsgvideo
from .异常 import FSGVideoResourceError, FSGVideoSecurityError


FSGSVG_MEDIA_TYPE = "application/vnd.fsgsvg+xml"


@dataclass(frozen=True)
class ResourceBinding:
    """FSGVideo 资源 ID 到已验证本地路径的绑定。"""
    resource_id: int
    resource_type: str
    path: Path
    media_type: str | None


@dataclass(frozen=True)
class CompiledFSGVideo:
    """已完成索引绑定的 FSGVideo；尚未执行 ffprobe 或编码。"""
    document: FSGVideoDocument
    index_path: Path
    resources: tuple[ResourceBinding, ...]

    def resource_for(self, resource_id: int) -> ResourceBinding:
        for binding in self.resources:
            if binding.resource_id == resource_id:
                return binding
        raise FSGVideoResourceError(f"编译结果中不存在资源编号 {resource_id}")


def _validate_media_type(resource_id: int, expected_type: str, media_type: str | None):
    if expected_type == "document":
        normalized = (media_type or "").split(";", 1)[0].strip().lower()
        if normalized != FSGSVG_MEDIA_TYPE:
            raise FSGVideoResourceError(
                f"矢量场景资源 {resource_id} 的媒体类型必须为 {FSGSVG_MEDIA_TYPE}"
            )
        return
    if not media_type:
        return
    normalized = media_type.split(";", 1)[0].strip().lower()
    if not normalized.startswith(expected_type + "/"):
        raise FSGVideoResourceError(
            f"资源 {resource_id} 声明媒体类型 {normalized!r}，"
            f"与索引类型 {expected_type!r} 不匹配"
        )


def compile_fsgvideo(
    xml_text: str,
    description_path: str | Path,
) -> CompiledFSGVideo:
    """解析 FSGVideo 并绑定统一索引中的本地资源，不启动 FFmpeg。"""
    document = parse_fsgvideo(xml_text)
    try:
        base = Path(description_path).parent.resolve(strict=True)
        index_path = resolve_local_address(base, document.index_address)
        index = load_index(index_path)
        locator = LocalResourceLocator(index)
        bindings = []
        for resource_id, expected_type in document.resource_types:
            record = index.get(resource_id, expected_type=expected_type)
            if not record.address.startswith("本地:"):
                raise FSGVideoSecurityError(
                    f"资源 {resource_id} 是网络地址；第一版要求先显式导入本地"
                )
            _validate_media_type(resource_id, expected_type, record.media_type)
            resolved = locator.resolve(record, expected_type=expected_type)
            bindings.append(ResourceBinding(
                resource_id=resource_id,
                resource_type=expected_type,
                path=resolved.path,
                media_type=record.media_type,
            ))
        return CompiledFSGVideo(
            document=document,
            index_path=index_path,
            resources=tuple(bindings),
        )
    except (FSGVideoResourceError, FSGVideoSecurityError):
        raise
    except ResourceSecurityError as exc:
        raise FSGVideoSecurityError(f"资源路径未通过安全校验：{exc}") from exc
    except Exception as exc:
        raise FSGVideoResourceError(f"FSGVideo 资源索引绑定失败：{exc}") from exc
