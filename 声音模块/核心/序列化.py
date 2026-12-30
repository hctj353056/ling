# -*- coding: utf-8 -*-
"""安全 JSON 序列化工具：UTF-8、原子替换和显式覆盖保护。"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .异常 import AudioValidationError


def save_json(path: str | Path, data: Any, *, overwrite: bool = False) -> dict[str, Any]:
    output = Path(path)
    if output.suffix.lower() != ".json":
        raise AudioValidationError("JSON 输出文件必须使用 .json 扩展名")
    if output.exists() and not overwrite:
        raise FileExistsError(f"输出已存在：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    fd, temp_path = tempfile.mkstemp(prefix=output.name+".", suffix=".tmp", dir=str(output.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if output.exists() and not overwrite:
            raise FileExistsError(f"输出已存在：{output}")
        os.replace(temp_path, output)
    except Exception:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        raise
    return {"path": str(output), "bytes": output.stat().st_size}
