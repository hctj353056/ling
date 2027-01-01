# -*- coding: utf-8 -*-
"""从 CC0 单位声音模型批量生成可播放 WAV。

默认读取 素材/单位声音/模型/*.单位.json，
输出到 素材/单位声音/生成音频/。模型必须明确标注 CC0-1.0。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

MODULE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = MODULE_ROOT.parent
for import_root in (MODULE_ROOT, PROJECT_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from UDSR import load_element, render_element
from 核心.异常 import AudioError
from 核心.读写 import probe_audio, write_audio


def generate(models_dir: Path, output_dir: Path, encoding: str = "PCM_24",
             overwrite: bool = False) -> list[dict]:
    """使用生产 UDSR 渲染器生成 WAV，并写出可追溯清单。"""
    models_dir = Path(models_dir).resolve()
    output_dir = Path(output_dir).resolve()
    model_paths = sorted(models_dir.glob("*.单位.json"))
    if not model_paths:
        raise FileNotFoundError(f"没有找到单位声音模型：{models_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    expected_outputs = [output_dir / (path.name.removesuffix(".单位.json") + ".wav")
                        for path in model_paths]
    manifest_path = output_dir / "生成清单.json"
    if not overwrite:
        existing = [str(path) for path in [*expected_outputs, manifest_path] if path.exists()]
        if existing:
            raise FileExistsError("输出已存在；如需重新生成请显式使用 --overwrite：" +
                                  "、".join(existing))

    reports = []
    for model_path, output_path in zip(model_paths, expected_outputs):
        element = load_element(model_path)
        source = element.source
        if source.get("license") != "CC0-1.0":
            raise ValueError(f"拒绝处理非 CC0 模型：{model_path.name}")
        if source.get("original_author") != "Kenney":
            raise ValueError(f"来源作者与本批素材登记不符：{model_path.name}")

        audio = render_element(element)
        peak = float(abs(audio.samples).max())
        if encoding.upper().startswith("PCM") and peak > 1.0:
            raise ValueError(f"{model_path.name} 峰值超过 PCM 范围，拒绝自动限幅：{peak}")

        write_audio(output_path, audio, encoding=encoding, overwrite=overwrite)
        probed = probe_audio(output_path)
        if (probed["sample_rate_hz"] != element.sample_rate
                or probed["channels"] != 1
                or probed["frames"] != audio.frames):
            raise RuntimeError(f"生成音频回读信息不一致：{output_path.name}")

        digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
        reports.append({
            "model": model_path.name,
            "output": output_path.name,
            "license": source.get("license"),
            "original_author": source.get("original_author"),
            "source": source.get("source"),
            "source_file": source.get("sourceFile"),
            "sample_rate_hz": probed["sample_rate_hz"],
            "channels": probed["channels"],
            "frames": probed["frames"],
            "duration_seconds": probed["duration_seconds"],
            "encoding": probed["encoding"],
            "peak": peak,
            "bytes": output_path.stat().st_size,
            "sha256": digest,
            "representation": "parametric_approximation",
            "exact_equivalence": False,
        })

    manifest = {
        "schema_version": "ling-unit-sound-render/1.0",
        "renderer": "ling UDSR.render_element + write_audio",
        "assets": reports,
        "information_boundary": (
            "这些 WAV 是参数模型的渲染结果，不是原始 Kenney 音频的逐样本复原。"
        ),
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description="从 CC0 单位声音模型生成 WAV 音频")
    parser.add_argument("--models", default=str(MODULE_ROOT / "素材" / "单位声音" / "模型"))
    parser.add_argument("--output", default=str(MODULE_ROOT / "素材" / "单位声音" / "生成音频"))
    parser.add_argument("--encoding", choices=("PCM_16", "PCM_24", "FLOAT"), default="PCM_24")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        reports = generate(Path(args.models), Path(args.output), args.encoding, args.overwrite)
    except (AudioError, OSError, ValueError, RuntimeError) as exc:
        print(f"单位声音生成失败：{exc}", file=sys.stderr)
        return 2
    print(json.dumps({"generated": len(reports), "assets": reports},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
