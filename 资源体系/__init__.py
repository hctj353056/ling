# -*- coding: utf-8 -*-
"""FSG 统一资源体系：跨媒体资源索引与定位基础设施。"""
from .异常 import (
    ResourceError, ResourceIndexError, ResourceNotFoundError,
    ResourceTypeError, ResourceAddressError, ResourceSecurityError,
    ResourceUnsupportedError,
)
from .索引 import ResourceIndex, ResourceRecord, load_index
from .定位 import LocalResourceLocator, ResolvedLocalResource

__all__ = [
    "ResourceError", "ResourceIndexError", "ResourceNotFoundError",
    "ResourceTypeError", "ResourceAddressError", "ResourceSecurityError",
    "ResourceUnsupportedError", "ResourceIndex", "ResourceRecord",
    "load_index", "LocalResourceLocator", "ResolvedLocalResource",
]
