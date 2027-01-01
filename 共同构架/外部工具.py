# -*- coding: utf-8 -*-
"""安全、可复用的外部命令执行基础层。"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Mapping, Sequence


_DEFAULT_ERROR_CHARS = 2000


class ExternalToolError(RuntimeError):
    """外部工具执行错误基类。"""

    def __init__(self, message: str, command: tuple[str, ...] = ()):
        super().__init__(message)
        self.command = command


class ExternalToolNotFoundError(ExternalToolError):
    """找不到外部可执行程序。"""


class ExternalToolTimeoutError(ExternalToolError):
    """外部命令超过执行时限。"""

    def __init__(self, command: tuple[str, ...], timeout: float):
        super().__init__(f"外部命令执行超时（{timeout:g}s）：{command[0]}", command)
        self.timeout = timeout


class ExternalToolProcessError(ExternalToolError):
    """外部命令以非零状态退出。"""

    def __init__(
        self,
        command: tuple[str, ...],
        returncode: int,
        stdout: bytes | None,
        stderr: bytes | None,
        max_error_chars: int = _DEFAULT_ERROR_CHARS,
    ):
        self.returncode = returncode
        self.stdout = stdout or b""
        self.stderr = stderr or b""
        detail = self.stderr.decode("utf-8", errors="replace").strip()
        if len(detail) > max_error_chars:
            detail = detail[-max_error_chars:]
        message = detail or f"外部命令失败，退出码 {returncode}"
        super().__init__(message, command)


def find_executable(name: str) -> str | None:
    """在 PATH 中查找可执行程序；找不到时返回 None。"""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("可执行程序名称必须是非空字符串")
    return shutil.which(name)


def require_executable(name: str) -> str:
    """查找可执行程序；找不到时抛出明确异常。"""
    path = find_executable(name)
    if path is None:
        raise ExternalToolNotFoundError(f"未找到外部可执行程序：{name}", (name,))
    return path


def _normalize_command(command: Sequence[str | os.PathLike]) -> tuple[str, ...]:
    if isinstance(command, (str, bytes)) or not isinstance(command, Sequence):
        raise TypeError("command 必须是参数序列，不能是命令字符串")
    if not command:
        raise ValueError("command 不能为空")
    normalized = []
    for argument in command:
        if isinstance(argument, bytes):
            raise TypeError("命令参数必须是 str 或 PathLike，不能是 bytes")
        try:
            value = os.fspath(argument)
        except TypeError as exc:
            raise TypeError("命令参数必须是 str 或 PathLike") from exc
        if not isinstance(value, str):
            raise TypeError("命令参数必须解析为 str")
        if "\x00" in value:
            raise ValueError("命令参数不能包含 NUL 字符")
        normalized.append(value)
    if not normalized[0]:
        raise ValueError("可执行程序路径不能为空")
    return tuple(normalized)


def run_command(
    command: Sequence[str | os.PathLike],
    *,
    timeout: float | None = 120,
    cwd: str | os.PathLike | None = None,
    env: Mapping[str, str] | None = None,
    input_bytes: bytes | None = None,
    max_error_chars: int = _DEFAULT_ERROR_CHARS,
) -> subprocess.CompletedProcess:
    """以 argv 参数数组执行命令，不经过 shell，返回 stdout/stderr 原始字节。

    stdout 不做大小限制，因为部分媒体解码命令会通过 pipe 输出原始样本；
    stderr 仅在构造异常消息时截断。调用方应避免让大体积媒体数据写入 stderr。
    """
    args = _normalize_command(command)
    if timeout is not None:
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout 必须是有限正数或 None")
        timeout_value = float(timeout)
    else:
        timeout_value = None
    if (isinstance(max_error_chars, bool) or not isinstance(max_error_chars, int)
            or max_error_chars <= 0):
        raise ValueError("max_error_chars 必须是正整数")
    if input_bytes is not None and not isinstance(input_bytes, bytes):
        raise TypeError("input_bytes 必须是 bytes 或 None")

    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            timeout=timeout_value,
            cwd=cwd,
            env=env,
            input=input_bytes,
            shell=False,
        )
    except FileNotFoundError as exc:
        raise ExternalToolNotFoundError(
            f"未找到外部可执行程序：{args[0]}", args
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ExternalToolTimeoutError(args, timeout_value or 0.0) from exc
    except OSError as exc:
        raise ExternalToolError(f"启动外部命令失败：{exc}", args) from exc

    if result.returncode != 0:
        raise ExternalToolProcessError(
            args,
            result.returncode,
            result.stdout,
            result.stderr,
            max_error_chars=max_error_chars,
        )
    return result
