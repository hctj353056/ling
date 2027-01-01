# -*- coding: utf-8 -*-
"""FSG 统一资源体系：跨媒体资源索引与定位基础设施。"""
from .异常 import (
    ResourceError, ResourceIndexError, ResourceNotFoundError,
    ResourceTypeError, ResourceAddressError, ResourceSecurityError,
    ResourceUnsupportedError, ResourceNetworkError, ResourceHTTPError,
    ResourceSizeLimitError, ResourceImportError, ResourceConflictError,
    ResourceContentTypeError,
)
from .索引 import ResourceIndex, ResourceRecord, load_index
from .定位 import LocalResourceLocator, ResolvedLocalResource, resolve_local_address
from .网络 import NetworkResourceLocator, ResolvedNetworkResource
from .导入 import ResourceImporter, ImportReport
from .访问 import ResourceResolver, ResolvedResource

__all__ = [
    "ResourceError", "ResourceIndexError", "ResourceNotFoundError",
    "ResourceTypeError", "ResourceAddressError", "ResourceSecurityError",
    "ResourceUnsupportedError", "ResourceNetworkError", "ResourceHTTPError",
    "ResourceSizeLimitError", "ResourceImportError", "ResourceConflictError",
    "ResourceContentTypeError", "ResourceIndex", "ResourceRecord",
    "load_index", "LocalResourceLocator", "ResolvedLocalResource", "resolve_local_address",
    "NetworkResourceLocator", "ResolvedNetworkResource", "ResourceImporter", "ImportReport",
    "ResourceResolver", "ResolvedResource",
]
