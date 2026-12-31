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

class ResourceNetworkError(ResourceError, OSError):
    """网络连接、超时或响应协议错误。"""

class ResourceHTTPError(ResourceNetworkError):
    """远端服务器返回 HTTP 错误状态。"""

class ResourceSizeLimitError(ResourceSecurityError):
    """网络响应超过配置的最大字节数。"""

class ResourceImportError(ResourceError, OSError):
    """显式资源导入失败。"""

class ResourceConflictError(ResourceImportError, FileExistsError):
    """导入目标已存在，拒绝覆盖。"""

class ResourceContentTypeError(ResourceImportError, ValueError):
    """响应内容与预期资源类型不符，或检测为普通网页。"""
