# -*- coding: utf-8 -*-
"""显式网络资源导入器：安全下载、内容识别、摘要与原子创建。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path, PurePosixPath
import tempfile

import filetype

from .异常 import (
    ResourceAddressError, ResourceConflictError, ResourceContentTypeError,
    ResourceImportError, ResourceSecurityError,
)
from .网络 import (
    _DEFAULT_MAX_BYTES, _DEFAULT_MAX_REDIRECTS, _DEFAULT_TIMEOUT,
    _validate_transfer_options, stream_url_to,
)


@dataclass(frozen=True)
class ImportReport:
    """一次资源导入的可追溯结果。"""
    local_path: str
    sha256: str
    source_url: str
    final_url: str
    retrieved_at: str
    bytes_written: int
    declared_media_type: str | None
    detected_media_type: str | None
    status: str = "imported"


def _validate_relative_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value:
        raise ResourceAddressError("导入目标必须是非空相对路径")
    if "\\" in value or value.startswith("/"):
        raise ResourceSecurityError("导入目标必须使用资源根目录内的 POSIX 相对路径")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ResourceSecurityError("导入目标不允许空路径段、'.' 或 '..'")
    path = PurePosixPath(value)
    if path.is_absolute():
        raise ResourceSecurityError("导入目标不能是绝对路径")
    return path


def _sniff_media_type(header: bytes) -> str | None:
    """只识别文件头魔数；未知格式返回 None，不推断其安全性。"""
    sample = header[:261]
    stripped = sample.lstrip(b"\xef\xbb\xbf\x00\t\r\n ")
    lowered = stripped[:128].lower()
    if (lowered.startswith(b"<!doctype html")
            or lowered.startswith(b"<html")
            or lowered.startswith(b"<head")
            or lowered.startswith(b"<body")):
        return "text/html"
    kind = filetype.guess(sample)
    return kind.mime if kind is not None else None


def _matches_expected_type(media_type: str | None, expected_type: str | None) -> bool:
    if media_type is None or expected_type is None:
        return True
    family = {
        "audio": ("audio/",),
        "image": ("image/",),
        "video": ("video/",),
        "font": ("font/", "application/font-", "application/vnd.ms-fontobject"),
        "document": (
            "application/pdf", "text/plain", "text/rtf",
            "application/msword", "application/vnd.openxmlformats-officedocument",
            "application/vnd.oasis.opendocument",
        ),
    }.get(expected_type)
    if family is None:
        return True
    return any(media_type.startswith(prefix) for prefix in family)


class ResourceImporter:
    """将明确给出的 HTTP(S) 直接资源导入到受控本地资源根目录。"""

    def __init__(
        self,
        resource_root: str | os.PathLike,
        *,
        timeout: tuple[float, float] = _DEFAULT_TIMEOUT,
        max_bytes: int = _DEFAULT_MAX_BYTES,
        max_redirects: int = _DEFAULT_MAX_REDIRECTS,
    ):
        _validate_transfer_options(timeout, max_bytes, max_redirects)
        root = Path(resource_root)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ResourceAddressError("资源根目录必须是目录")
        self.timeout = (float(timeout[0]), float(timeout[1]))
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects

    def import_url(
        self,
        url: str,
        relative_path: str,
        *,
        expected_type: str | None = None,
    ) -> ImportReport:
        """显式导入一个直接 URL；不分配编号、不改写索引，也不覆盖文件。"""
        relative = _validate_relative_path(relative_path)
        target = self.root.joinpath(*relative.parts)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        try:
            resolved_parent = parent.resolve(strict=True)
            resolved_parent.relative_to(self.root)
        except ValueError as exc:
            raise ResourceSecurityError("导入目标目录通过符号链接逃逸资源根目录") from exc
        except OSError as exc:
            raise ResourceImportError(f"无法准备导入目标目录：{exc}") from exc
        target = resolved_parent / target.name
        if os.path.lexists(target):
            raise ResourceConflictError(f"导入目标已存在，拒绝覆盖：{relative.as_posix()}")

        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w+b", dir=resolved_parent, prefix=".fsg-import-", suffix=".part",
                delete=False,
            ) as temporary:
                temp_path = Path(temporary.name)
                transfer = stream_url_to(
                    url,
                    temporary,
                    timeout=self.timeout,
                    max_bytes=self.max_bytes,
                    max_redirects=self.max_redirects,
                )
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary.seek(0)
                header = temporary.read(261)
                detected_type = _sniff_media_type(header)
                declared_type = (
                    transfer.declared_media_type.split(";", 1)[0].strip().lower()
                    if transfer.declared_media_type else None
                )
                if declared_type == "text/html" or detected_type == "text/html":
                    raise ResourceContentTypeError(
                        "响应看起来是普通 HTML 网页；资源导入器不抓取网页"
                    )
                if not _matches_expected_type(detected_type, expected_type):
                    raise ResourceContentTypeError(
                        f"检测到的内容类型 {detected_type!r} 与预期资源类型 {expected_type!r} 不符"
                    )
                temporary.seek(0)
                digest = hashlib.sha256()
                while True:
                    chunk = temporary.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                checksum = digest.hexdigest()

            # os.link 在目标已存在时原子失败，不会覆盖并发创建的文件。
            # 临时文件与目标位于同一目录，确保不会跨文件系统。
            try:
                os.link(temp_path, target)
            except FileExistsError as exc:
                raise ResourceConflictError(
                    f"导入目标在下载期间已被创建，拒绝覆盖：{relative.as_posix()}"
                ) from exc
            except OSError as exc:
                raise ResourceImportError(
                    f"当前文件系统不支持安全的原子、不覆盖式文件创建：{exc}"
                ) from exc
            temp_path.unlink()
            temp_path = None
            return ImportReport(
                local_path=relative.as_posix(),
                sha256=checksum,
                source_url=url,
                final_url=transfer.final_url,
                retrieved_at=datetime.now(timezone.utc).isoformat(),
                bytes_written=transfer.bytes_written,
                declared_media_type=declared_type,
                detected_media_type=detected_type,
            )
        except (ResourceAddressError, ResourceConflictError, ResourceContentTypeError,
                ResourceSecurityError, ResourceImportError):
            raise
        except OSError as exc:
            raise ResourceImportError(f"资源导入文件操作失败：{exc}") from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
