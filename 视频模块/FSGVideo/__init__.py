# -*- coding: utf-8 -*-
"""FSGVideo 描述解析与统一时间轴编译。"""

from .异常 import FSGVideoError, FSGVideoResourceError, FSGVideoSecurityError
from .描述 import FSGVideoDocument, parse_fsgvideo
from .编译 import CompiledFSGVideo, ResourceBinding, compile_fsgvideo
from .探测 import SourceProbe, validate_fsgvideo_sources
from .渲染选项 import RenderOptions
from .资源准备 import PreparedFSGVideo, prepare_fsgvideo_assets
from .渲染计划 import FFmpegRenderPlan, RenderInput, build_ffmpeg_render_plan

__all__ = [
    "FSGVideoError", "FSGVideoResourceError", "FSGVideoSecurityError",
    "FSGVideoDocument", "parse_fsgvideo",
    "CompiledFSGVideo", "ResourceBinding", "compile_fsgvideo",
    "SourceProbe", "validate_fsgvideo_sources", "RenderOptions",
    "PreparedFSGVideo", "prepare_fsgvideo_assets",
    "FFmpegRenderPlan", "RenderInput", "build_ffmpeg_render_plan",
]
