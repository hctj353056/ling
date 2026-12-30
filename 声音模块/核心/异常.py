# -*- coding: utf-8 -*-
"""声音模块统一异常类型。"""

class AudioError(Exception):
    """声音模块异常基类。"""

class AudioValidationError(AudioError, ValueError):
    """输入参数或音频数据不满足模型约束。"""

class AudioFormatError(AudioError):
    """文件容器或编码格式无效。"""

class AudioDecodeError(AudioError):
    """音频解码失败。"""

class AudioEncodeError(AudioError):
    """音频编码或写出失败。"""

class AudioUnsupportedError(AudioError):
    """当前运行环境不支持所请求的格式或能力。"""

class AudioIntegrityError(AudioError):
    """文件或数据完整性校验失败。"""
