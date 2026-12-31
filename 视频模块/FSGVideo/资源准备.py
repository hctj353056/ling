# -*- coding: utf-8 -*-
"""为 FSGVideo 准备可供 FFmpeg 使用的本地媒体输入。"""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from 图像模块.FSGSVG import compile_fsgsvg, render_fsgsvg

from .编译 import CompiledFSGVideo
from .异常 import FSGVideoResourceError


class PreparedFSGVideo:
    """保存 FSGVideo 的最终输入路径，并管理临时 SVG 栅格化文件。"""

    def __init__(
        self,
        compiled: CompiledFSGVideo,
        resource_paths: tuple[tuple[int, Path], ...],
        temporary_directory: TemporaryDirectory | None,
    ):
        self.compiled = compiled
        self.resource_paths = resource_paths
        self._temporary_directory = temporary_directory
        self._closed = False

    def resource_for(self, resource_id: int) -> Path:
        if self._closed:
            raise RuntimeError("PreparedFSGVideo 已关闭")
        for current_id, path in self.resource_paths:
            if current_id == resource_id:
                return path
        raise FSGVideoResourceError(f"准备结果中不存在资源编号 {resource_id}")

    def close(self) -> None:
        if not self._closed:
            if self._temporary_directory is not None:
                self._temporary_directory.cleanup()
            self._closed = True

    def __enter__(self):
        if self._closed:
            raise RuntimeError("PreparedFSGVideo 已关闭")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()


def prepare_fsgvideo_assets(compiled: CompiledFSGVideo) -> PreparedFSGVideo:
    """将活动 FSGSVG 场景渲染为临时 PNG，其余资源沿用已验证本地路径。

    同一个 FSGSVG 资源只栅格化一次；临时文件由返回对象管理。
    """
    if not isinstance(compiled, CompiledFSGVideo):
        raise TypeError("compiled 必须是 CompiledFSGVideo")
    resource_paths = {
        binding.resource_id: binding.path for binding in compiled.resources
    }
    active_svg_ids = sorted({
        event.resource_id
        for event in compiled.document.timeline.ordered_events
        if event.kind == "svg"
    })
    temporary_directory = None
    try:
        if active_svg_ids:
            temporary_directory = TemporaryDirectory(prefix="fsgvideo-assets-")
            temp_root = Path(temporary_directory.name)
            for resource_id in active_svg_ids:
                source_path = compiled.resource_for(resource_id).path
                try:
                    xml_text = source_path.read_text(encoding="utf-8")
                    svg_document = compile_fsgsvg(xml_text, source_path)
                    png_bytes = render_fsgsvg(
                        svg_document,
                        compiled.document.width,
                        compiled.document.height,
                    )
                except Exception as exc:
                    raise FSGVideoResourceError(
                        f"FSGSVG 场景资源 {resource_id} 编译/渲染失败：{exc}"
                    ) from exc
                if not isinstance(png_bytes, bytes) or not png_bytes:
                    raise FSGVideoResourceError(
                        f"FSGSVG 场景资源 {resource_id} 未生成有效 PNG 数据"
                    )
                target_path = temp_root / f"svg-{resource_id}.png"
                target_path.write_bytes(png_bytes)
                resource_paths[resource_id] = target_path
        return PreparedFSGVideo(
            compiled=compiled,
            resource_paths=tuple(sorted(resource_paths.items())),
            temporary_directory=temporary_directory,
        )
    except Exception:
        if temporary_directory is not None:
            temporary_directory.cleanup()
        raise
