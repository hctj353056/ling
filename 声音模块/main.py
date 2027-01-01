"""声音模块统一命令行入口。

提供通用音频转换/探测、UDSR 参数拟合与渲染、信号研究工具，
以及 FSGSound 时间轴解析、混音和 WAV 输出。
未实现的命令会明确提示。
"""
import argparse
import json
import sys
from pathlib import Path

# 从任意工作目录启动时，同时注册模块自身目录与仓库根目录：
# - 模块目录提供“核心”“信息研究”“UDSR”“FSGSound”等内部包；
# - 仓库根目录提供“媒体引擎”“资源体系”等共享包。
MODULE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = MODULE_ROOT.parent
for import_root in (MODULE_ROOT, PROJECT_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from 核心.异常 import AudioError
from 核心.格式转换 import convert_audio
from 核心.读写 import probe_audio, read_audio, write_audio
from 核心.数据模型 import AudioData
from 核心.序列化 import save_json
from 信息研究.切比雪夫 import (
    error_metrics, fit_piecewise_chebyshev, save_chebyshev_model,
)
from 信息研究.修复 import propose_isolated_repairs
from 信息研究.瞬态 import detect_transients
from 信息研究.提取 import export_transient_clips
from 信息研究.实验三 import run_synthetic_continuity_experiment
from UDSR.单位模型 import load_element, save_element
from UDSR.拟合 import fit_element
from UDSR.合成 import render_element
from FSGSound import render_fsg

COMMANDS = {
    "convert": "转换音频格式（已实现）",
    "analyze": "探测音频格式与基础元数据（已实现）",
    "encode": "编码为 FSGSound（尚未实现）",
    "decode": "解码 FSGSound（尚未实现）",
    "fit": "拟合声音表示（尚未实现）",
    "reconstruct": "从声音表示重建音频（尚未实现）",
    "unit-fit": "将单声道音频拟合为单位声音参数 JSON（已实现）",
    "unit-render": "将单位声音参数 JSON 渲染为 WAV（已实现）",
    "fit-chebyshev": "执行分段切比雪夫拟合并保存参数模型（已实现）",
    "compare-chebyshev": "在同一输入上比较 Independent/C0/C1 并生成报告（已实现）",
    "experiment-chebyshev": "运行多信号族 Independent/C0/C1 合成扫描（已实现）",
    "detect-transients": "检测强瞬态候选并保存分析报告（已实现）",
    "extract-transients": "截取瞬态候选片段并生成索引（已实现）",
    "render-fsg": "执行 FSGSound 时间轴混音并输出 WAV（已实现）",
}


class ChineseArgumentParser(argparse.ArgumentParser):
    """将 argparse 的结构性帮助标签固定为中文。"""

    def format_usage(self):
        return super().format_usage().replace("usage:", "用法:", 1)

    def format_help(self):
        # argparse 的完整帮助页会通过内部 formatter 生成 usage，
        # 不一定调用 format_usage()；因此在最终帮助文本上统一本地化。
        return super().format_help().replace("usage:", "用法:", 1)


def build_parser():
    parser = ChineseArgumentParser(
        description="声音模块：通用音频工具、信息研究与 UDSR。"
    )
    parser._positionals.title = "位置参数"
    parser._optionals.title = "选项"
    subparsers = parser.add_subparsers(
        dest="command", title="命令", parser_class=ChineseArgumentParser
    )
    for name, description in COMMANDS.items():
        sub = subparsers.add_parser(name, help=description)
        sub._positionals.title = "位置参数"
        sub._optionals.title = "选项"
        if name == "experiment-chebyshev":
            sub.add_argument("output", help="输出实验报告 JSON")
            sub.add_argument("--sample-rate", type=int, default=8000)
            sub.add_argument("--duration", type=float, default=0.5)
            sub.add_argument("--segment-seconds", default="0.005,0.01,0.02")
            sub.add_argument("--degrees", default="3,5,9")
            sub.add_argument("--seed", type=int, default=2026)
            sub.add_argument("--overwrite", action="store_true")
            continue
        sub.add_argument("input", help="输入文件")
        if name != "analyze":
            sub.add_argument("output", help="输出文件")
        if name == "convert":
            sub.add_argument("--sample-rate", type=int, help="目标采样率（Hz）")
            sub.add_argument("--channels", type=int, help="目标声道数；仅支持保留、单声道复制或平均下混")
            sub.add_argument("--encoding", help="目标编码/子类型，例如 PCM_16、PCM_24、FLOAT")
            sub.add_argument("--bitrate", default="192k", help="MP3/M4A/AAC 目标码率，默认 192k")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有输出文件")
        elif name == "unit-fit":
            sub.add_argument("--model", choices=["auto", "sinusoidal", "sweep", "noise"], default="auto")
            sub.add_argument("--start", type=float, default=0.0, help="拟合起点（秒）")
            sub.add_argument("--duration", type=float, help="拟合时长（秒）")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有模型")
        elif name == "unit-render":
            sub.add_argument("--sample-rate", type=int, help="目标采样率（Hz）")
            sub.add_argument("--duration", type=float, help="目标时长（秒）")
            sub.add_argument("--gain", type=float, default=1.0)
            sub.add_argument("--pitch", type=float, default=0.0, help="音高变化（半音）")
            sub.add_argument("--encoding", default="FLOAT", help="WAV 编码，默认 FLOAT；也可指定 PCM_16/PCM_24 等")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有 WAV")
        elif name == "fit-chebyshev":
            sub.add_argument("--segment-seconds", type=float, default=0.001, help="分段时长（秒）")
            sub.add_argument("--degree", type=int, default=11, help="切比雪夫多项式阶数")
            sub.add_argument("--continuity", choices=["independent", "C0", "C1"], default="independent", help="分段连续性约束模式")
            sub.add_argument("--repair-candidates", action="store_true", help="提出孤立异常点修复候选，并仅在对原音频误差下降时采用")
            sub.add_argument("--repair-threshold", type=float, default=8.0)
            sub.add_argument("--max-repair-fraction", type=float, default=0.00005)
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有模型")
        elif name == "compare-chebyshev":
            sub.add_argument("--segment-seconds", type=float, default=0.001)
            sub.add_argument("--degree", type=int, default=11)
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有比较目录中的同名文件")
        elif name == "detect-transients":
            sub.add_argument("--count", type=int, default=16, help="返回最强候选数量")
            sub.add_argument("--min-spacing", type=float, default=0.12, help="候选最小间隔（秒）")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有 JSON")
        elif name == "render-fsg":
            sub.add_argument("--encoding", default="PCM_16", help="WAV 编码：PCM_16、PCM_24 或 FLOAT")
            sub.add_argument("--sample-rate", type=int, help="显式目标采样率；混合不同采样率素材时必须指定")
            sub.add_argument("--channels", type=int, help="显式目标声道数；混合不同声道数素材时必须指定")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有 WAV")
        elif name == "extract-transients":
            sub.add_argument("--count", type=int, default=16)
            sub.add_argument("--min-spacing", type=float, default=0.12)
            sub.add_argument("--before", type=float, default=0.03, help="候选前置截取秒数")
            sub.add_argument("--after", type=float, default=0.4, help="候选后置截取秒数")
            sub.add_argument("--fit", action="store_true", help="为片段额外拟合单位声音参数 JSON")
            sub.add_argument("--periodic-preview", action="store_true", help="生成候选周期重复试听 WAV")
            sub.add_argument("--encoding", default="FLOAT", help="片段 WAV 编码，默认 FLOAT")
            sub.add_argument("--overwrite", action="store_true", help="允许写入已有输出目录")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return 0

    try:
        if args.command == "convert":
            result = convert_audio(
                args.input,
                args.output,
                sample_rate_hz=args.sample_rate,
                channels=args.channels,
                encoding=args.encoding,
                bitrate=args.bitrate,
                overwrite=args.overwrite,
            )
        elif args.command == "analyze":
            result = probe_audio(args.input)
        elif args.command == "render-fsg":
            xml_text = Path(args.input).read_text(encoding="utf-8")
            result = render_fsg(
                xml_text, args.input, args.output,
                encoding=args.encoding, sample_rate_hz=args.sample_rate,
                channels=args.channels, overwrite=args.overwrite,
            )
        elif args.command == "unit-fit":
            audio = read_audio(args.input, args.start, args.duration)
            models = ("sinusoidal", "sweep", "noise") if args.model == "auto" else (args.model,)
            element, candidates = fit_element(audio, element_id=Path(args.input).stem, models=models)
            saved = save_element(args.output, element, overwrite=args.overwrite)
            result = {
                "operation": "unit-fit",
                "input": args.input,
                "output": saved,
                "model_type": element.model_type,
                "schema_version": element.schema_version,
                "metrics": element.metrics,
                "candidates": candidates,
                "information_boundary": "参数模型是有损近似，不保存逐样本残差，不保证精确还原。",
            }
        elif args.command == "unit-render":
            element = load_element(args.input)
            audio = render_element(
                element, duration_s=args.duration, sample_rate=args.sample_rate,
                gain=args.gain, pitch_semitones=args.pitch,
            )
            written = write_audio(args.output, audio, encoding=args.encoding, overwrite=args.overwrite)
            result = {
                "operation": "unit-render",
                "input": args.input,
                "output": written,
                "model_type": element.model_type,
                "schema_version": element.schema_version,
                "information_boundary": "输出是参数模型的渲染结果，不等同原始输入音频。",
            }
        elif args.command == "fit-chebyshev":
            audio = read_audio(args.input)
            rebuilt, model, baseline_metrics = fit_piecewise_chebyshev(
                audio, args.segment_seconds, args.degree, continuity=args.continuity
            )
            selected_metrics = baseline_metrics
            repair_report = None
            if args.repair_candidates:
                cleaned, repair = propose_isolated_repairs(
                    audio.samples[:, 0], rebuilt.samples[:, 0],
                    threshold=args.repair_threshold,
                    max_fraction=args.max_repair_fraction,
                )
                repair_report = {
                    key: value.tolist() if hasattr(value, "tolist") else value
                    for key, value in repair.items()
                }
                if repair["repair_count"]:
                    cleaned_audio = AudioData(
                        cleaned, audio.sample_rate_hz, sample_format="float64",
                        encoding="FLOAT", source_format=audio.source_format,
                        metadata=dict(audio.metadata),
                    )
                    corrected, corrected_model, _ = fit_piecewise_chebyshev(
                        cleaned_audio, args.segment_seconds, args.degree, continuity=args.continuity
                    )
                    corrected_metrics = error_metrics(
                        audio.samples[:, 0], corrected.samples[:, 0]
                    )
                    repair_report["refit_metrics_against_original"] = corrected_metrics
                    if corrected_metrics["relative_rmse"] < baseline_metrics["relative_rmse"]:
                        rebuilt, model, selected_metrics = corrected, corrected_model, corrected_metrics
                        repair_report["adopted"] = True
                    else:
                        repair_report["adopted"] = False
                else:
                    repair_report["adopted"] = False
            saved = save_chebyshev_model(
                args.output, model,
                source={"input": Path(args.input).name, "sample_rate_hz": audio.sample_rate_hz,
                        "channels": audio.channels, "fit_input": "repaired" if repair_report and repair_report.get("adopted") else "original"},
                overwrite=args.overwrite,
            )
            result = {
                "operation": "fit-chebyshev", "input": args.input, "output": saved,
                "segments": len(model["segment_lengths"]),
                "continuity": model["continuity"],
                "coefficient_count": len(model["coefficients"]),
                "constraint_count": model["constraint_count"],
                "constraint_rank": model["constraint_rank"],
                "max_constraint_residual": model["max_constraint_residual"],
                "effective_parameter_count": model["effective_parameter_count"],
                "metrics_against_original": selected_metrics,
                "repair": repair_report,
                "information_boundary": "分段参数模型是近似表示，不包含逐样本残差。",
            }
        elif args.command == "experiment-chebyshev":
            segment_values = tuple(float(value) for value in args.segment_seconds.split(",") if value.strip())
            degree_values = tuple(int(value) for value in args.degrees.split(",") if value.strip())
            report = run_synthetic_continuity_experiment(
                sample_rate=args.sample_rate, duration=args.duration,
                segment_seconds=segment_values, degrees=degree_values, seed=args.seed,
            )
            saved = save_json(args.output, report, overwrite=args.overwrite)
            result = {
                "operation": "experiment-chebyshev",
                "output": saved,
                "case_count": report["case_count"],
                "failure_count": report["failure_count"],
                "summary_by_mode": report["summary_by_mode"],
            }
        elif args.command == "compare-chebyshev":
            audio = read_audio(args.input)
            output_dir = Path(args.output)
            if output_dir.exists() and any(output_dir.iterdir()) and not args.overwrite:
                raise FileExistsError(f"比较目录已有内容：{output_dir}；如需覆盖请添加 --overwrite")
            output_dir.mkdir(parents=True, exist_ok=True)
            comparisons = {}
            for mode in ("independent", "C0", "C1"):
                try:
                    _, model, metrics = fit_piecewise_chebyshev(
                        audio, args.segment_seconds, args.degree, continuity=mode
                    )
                    model_path = output_dir / f"{mode}.npz"
                    saved = save_chebyshev_model(
                        model_path, model,
                        source={"input": Path(args.input).name, "comparison_mode": mode},
                        overwrite=args.overwrite,
                    )
                    comparisons[mode] = {
                        "status": "success",
                        "model_file": model_path.name,
                        "model_bytes": saved["bytes"],
                        "metrics": metrics,
                        "segments": len(model["segment_lengths"]),
                        "coefficient_count": model["coefficient_count"],
                        "constraint_count": model["constraint_count"],
                        "constraint_rank": model["constraint_rank"],
                        "max_constraint_residual": model["max_constraint_residual"],
                        "effective_parameter_count": model["effective_parameter_count"],
                    }
                except Exception as exc:
                    comparisons[mode] = {
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
            report = {
                "input": Path(args.input).name,
                "sample_rate_hz": audio.sample_rate_hz,
                "sample_count": audio.frames,
                "duration_seconds": audio.duration_seconds,
                "segment_seconds": args.segment_seconds,
                "requested_degree": args.degree,
                "comparison_rule": "same decoded input, sample rate, segmentation, degree and error metric",
                "modes": comparisons,
                "interpretation_boundary": "C0/C1 reduce boundary jumps by constraints, but do not guarantee lower global error or better perceived quality.",
            }
            report_path = output_dir / "比较报告.json"
            saved_report = save_json(report_path, report, overwrite=args.overwrite)
            result = {"operation": "compare-chebyshev", "output_dir": str(output_dir),
                      "report": saved_report, "comparisons": comparisons}
        elif args.command == "detect-transients":
            audio = read_audio(args.input)
            report = detect_transients(
                audio, count=args.count, min_spacing_seconds=args.min_spacing
            )
            saved = save_json(args.output, report, overwrite=args.overwrite)
            result = {"operation": "detect-transients", "input": args.input,
                      "output": saved, "report": report}
        elif args.command == "extract-transients":
            audio = read_audio(args.input)
            report = detect_transients(
                audio, count=args.count, min_spacing_seconds=args.min_spacing
            )
            result = {
                "operation": "extract-transients",
                "input": args.input,
                **export_transient_clips(
                    audio, report, args.output,
                    before_seconds=args.before, after_seconds=args.after,
                    fit_models=args.fit, periodic_preview=args.periodic_preview,
                    encoding=args.encoding, overwrite=args.overwrite,
                    source_name=Path(args.input).name,
                ),
            }
        else:
            parser.error(
                f"命令 '{args.command}' 尚未实现。请查看 工程计划.md 的阶段进度。"
            )
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (AudioError, OSError, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
