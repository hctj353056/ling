# -*- coding: utf-8 -*-
"""FSGVideo 专属异常类型。"""


class FSGVideoError(ValueError):
    """FSGVideo 描述、编译或执行错误。"""


class FSGVideoSecurityError(FSGVideoError):
    """FSGVideo 输入违反安全策略。"""


class FSGVideoResourceError(FSGVideoError):
    """FSGVideo 引用的资源不可用或类型不匹配。"""


class FSGVideoRenderError(FSGVideoError):
    """FFmpeg 执行、成品校验或发布失败。"""
