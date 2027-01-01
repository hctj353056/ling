# -*- coding: utf-8 -*-
"""按 JSON 选择清单将远程素材下载到本地资源缓存。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from 资源体系.导入 import ResourceImporter


def initialize(manifest_path: Path, cache_root: Path):
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0" or not isinstance(payload.get("resources"), list):
        raise ValueError("清单必须包含 schema_version=1.0 和 resources 数组")
    importer = ResourceImporter(cache_root)
    root = importer.root
    reports = []
    for item in payload["resources"]:
        if not isinstance(item, dict):
            raise ValueError("resources 中的每一项必须是对象")
        url = item.get("download_url")
        relative = item.get("target")
        kind = item.get("type")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ValueError("每项必须提供 HTTP(S) download_url")
        if not isinstance(relative, str) or not relative:
            raise ValueError("每项必须提供 target 相对路径")
        if kind not in {"audio", "image", "video", "document", "font", "binary"}:
            raise ValueError(f"不支持的素材类型：{kind!r}")
        target = Path(relative)
        if target.is_absolute() or ".." in target.parts or "\\" in relative:
            raise ValueError(f"不安全的目标路径：{relative!r}")
        parent = root
        for part in target.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                resolved = parent.resolve(strict=True)
                try:
                    resolved.relative_to(root)
                except ValueError as exc:
                    raise ValueError(f"缓存目录符号链接逃逸：{relative!r}") from exc
                if not resolved.is_dir():
                    raise ValueError(f"缓存路径不是目录：{relative!r}")
                parent = resolved
            else:
                parent.mkdir(exist_ok=True)
        report = importer.import_url(url, relative.replace("\\", "/"), expected_type=kind)
        expected = item.get("sha256")
        if expected and report.sha256.lower() != str(expected).lower():
            (cache_root / relative).unlink(missing_ok=True)
            raise ValueError(f"{item.get('name', relative)} SHA-256 不匹配，已删除错误文件")
        reports.append({
            "name": item.get("name"),
            "target": report.local_path,
            "sha256": report.sha256,
            "bytes": report.bytes_written,
            "source_url": report.source_url,
            "final_url": report.final_url,
            "media_type": report.detected_media_type,
            "status": report.status,
        })
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description="按选择清单初始化本地素材缓存")
    parser.add_argument("manifest", help="已审核的 JSON 素材清单")
    parser.add_argument("--cache", default=None, help="本地缓存根目录；默认使用仓库内资源体系/本地缓存")
    args = parser.parse_args(argv)
    try:
        cache = Path(args.cache) if args.cache else Path(__file__).resolve().parent / "资源体系" / "本地缓存"
        reports = initialize(Path(args.manifest), cache)
        print(json.dumps({"downloaded": len(reports), "resources": reports},
                         ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"素材初始化失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
