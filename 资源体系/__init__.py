# -*- coding: utf-8 -*-
"""FSG 统一资源体系：跨媒体资源索引与定位基础设施。"""
from .异常 import (
    ResourceError, ResourceIndexError, ResourceNotFoundError,
    ResourceTypeError, ResourceAddressError, ResourceSecurityError,
    ResourceUnsupportedError, ResourceNetworkError, ResourceHTTPError,
    ResourceSizeLimitError,
)
from .索引 import ResourceIndex, ResourceRecord, load_index
from .定位 import LocalResourceLocator, ResolvedLocalResource
from .网络 import NetworkResourceLocator, ResolvedNetworkResource

__all__ = [
    "ResourceError", "ResourceIndexError", "ResourceNotFoundError",
    "ResourceTypeError", "ResourceAddressError", "ResourceSecurityError",
    "ResourceUnsupportedError", "ResourceNetworkError", "ResourceHTTPError",
    "ResourceSizeLimitError", "ResourceIndex", "ResourceRecord",
    "load_index", "LocalResourceLocator", "ResolvedLocalResource",
    "NetworkResourceLocator", "ResolvedNetworkResource",
]
