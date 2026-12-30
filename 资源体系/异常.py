# -*- coding: utf-8 -*-
"""统一资源体系异常类型。"""

class ResourceError(Exception):
    """资源体系异常基类。"""

class ResourceIndexError(ResourceError, ValueError):
    """索引文件格式、字段或版本错误。"""

class ResourceNotFoundError(ResourceError, FileNotFoundError):
    """资源编号或本地资源不存在。"""

class ResourceTypeError(ResourceError, TypeError):
    """资源类型不符合调用方要求。"""

class ResourceAddressError(ResourceError, ValueError):
    """资源地址语法或方案错误。"""

class ResourceSecurityError(ResourceAddressError):
    """资源地址违反路径或网络安全边界。"""

class ResourceUnsupportedError(ResourceError, NotImplementedError):
    """当前版本尚不支持该资源操作。"""
