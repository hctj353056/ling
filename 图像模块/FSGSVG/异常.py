# -*- coding: utf-8 -*-
"""FSGSVG 专属异常类型。"""


class FSGSVGError(ValueError):
    """FSGSVG 输入、编译或渲染错误。"""


class FSGSVGSecurityError(FSGSVGError):
    """FSGSVG 输入违反安全策略。"""


class FSGSVGResourceError(FSGSVGError):
    """FSGSVG 引用的资源不可用或不符合要求。"""
