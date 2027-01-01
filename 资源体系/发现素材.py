# -*- coding: utf-8 -*-
"""从开放素材库发现候选资源；只输出元数据，不自动下载。"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sys

import requests


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def value(self):
        return " ".join(" ".join(self.parts).split())


def _plain(value):
    parser = _Text()
    parser.feed(value or "")
    return parser.value()


def _session():
    session = requests.Session()
    session.trust_env = False
    session.headers["User-Agent"] = "FSG-Ling-ResourceCatalog/0.1 (open media discovery)"
    return session


def discover_commons(query: str, media_type: str = "any", limit: int = 10):
    """通过 Commons MediaWiki API 搜索并返回带来源/许可信息的文件候选。"""
    if media_type not in {"any", "audio", "image", "video"}:
        raise ValueError("Commons 类型必须是 any/audio/image/video")
    terms = query.strip()
    if not terms:
        raise ValueError("搜索词不能为空")
    if media_type != "any":
        terms += f" filemime:{media_type}/*"
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrnamespace": 6, "gsrsearch": terms, "gsrlimit": max(1, min(limit, 50)),
        "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
    }
    with _session() as session:
        response = session.get("https://commons.wikimedia.org/w/api.php",
                               params=params, timeout=(5, 30))
        response.raise_for_status()
        payload = response.json()
    pages = payload.get("query", {}).get("pages", {})
    results = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        meta = info.get("extmetadata") or {}
        def field(name):
            item = meta.get(name) or {}
            return _plain(item.get("value", ""))
        results.append({
            "provider": "Wikimedia Commons",
            "title": page.get("title", ""),
            "source_url": "https://commons.wikimedia.org/wiki/" + page.get("title", "").replace(" ", "_"),
            "download_url": info.get("url"),
            "media_type": info.get("mime"),
            "size_bytes": info.get("size"),
            "width": info.get("width"),
            "height": info.get("height"),
            "duration_seconds": info.get("duration"),
            "author": field("Artist") or field("Author"),
            "license": field("LicenseShortName"),
            "license_url": field("LicenseUrl"),
            "attribution": field("Credit"),
        })
    return results


def discover_freesound(query: str, limit: int = 10):
    """搜索 Freesound；API token 从环境变量 FREESOUND_API_KEY 读取。"""
    token = os.environ.get("FREESOUND_API_KEY")
    if not token:
        raise RuntimeError(
            "Freesound 搜索需要 API 凭据。请在本地设置 FREESOUND_API_KEY；"
            "不要把密钥写入仓库或资源清单。"
        )
    if not query.strip():
        raise ValueError("搜索词不能为空")
    params = {
        "query": query, "token": token, "page_size": max(1, min(limit, 50)),
        "fields": "id,name,username,url,license,previews,duration,filesize,type",
    }
    with _session() as session:
        response = session.get("https://freesound.org/apiv2/search/",
                               params=params, timeout=(5, 30))
        response.raise_for_status()
        payload = response.json()
    results = []
    for sound in payload.get("results", []):
        previews = sound.get("previews") or {}
        results.append({
            "provider": "Freesound",
            "id": sound.get("id"),
            "title": sound.get("name"),
            "source_url": sound.get("url"),
            "download_url": previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3"),
            "original_download_requires_oauth": True,
            "media_type": sound.get("type"),
            "size_bytes": sound.get("filesize"),
            "duration_seconds": sound.get("duration"),
            "author": sound.get("username"),
            "license": sound.get("license"),
            "quality": "preview",
            "attribution": sound.get("username"),
        })
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="搜索开放素材库并导出 JSON 候选清单")
    parser.add_argument("--source", choices=("commons", "freesound"), required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--type", choices=("any", "audio", "image", "video"), default="any")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--output", default="-", help="输出 JSON 文件；默认输出到标准输出")
    args = parser.parse_args(argv)
    try:
        if args.source == "commons":
            results = discover_commons(args.query, args.type, args.limit)
        else:
            if args.type not in ("any", "audio"):
                parser.error("Freesound 仅提供声音素材")
            results = discover_freesound(args.query, args.limit)
        output = json.dumps({"schema_version": "1.0", "results": results},
                            ensure_ascii=False, indent=2)
        if args.output == "-":
            print(output)
        else:
            Path(args.output).write_text(output + "\n", encoding="utf-8")
            print(f"已写入 {len(results)} 条候选：{args.output}")
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        print(f"素材发现失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
