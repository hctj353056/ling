"""声音模块统一命令行入口。

当前实现：convert（格式转换）、analyze（基础格式/元数据探测）。
其他命令会明确提示尚未实现。
"""
import argparse
import json
import sys

from 核心.异常 import AudioError
from 核心.格式转换 import convert_audio
from 核心.读写 import probe_audio

COMMANDS = {
    "convert": "转换音频格式（已实现）",
    "analyze": "探测音频格式与基础元数据（已实现）",
    "encode": "编码为 FSGSound（尚未实现）",
    "decode": "解码 FSGSound（尚未实现）",
    "fit": "拟合声音表示（尚未实现）",
    "reconstruct": "从声音表示重建音频（尚未实现）",
}


def build_parser():
    parser = argparse.ArgumentParser(
        description="声音模块：通用音频工具、信息研究与 UDSR。"
    )
    subparsers = parser.add_subparsers(dest="command")
    for name, description in COMMANDS.items():
        sub = subparsers.add_parser(name, help=description)
        sub.add_argument("input", help="输入文件")
        if name != "analyze":
            sub.add_argument("output", help="输出文件")
        if name == "convert":
            sub.add_argument("--sample-rate", type=int, help="目标采样率（Hz）")
            sub.add_argument("--channels", type=int, help="目标声道数；仅支持保留、单声道复制或平均下混")
            sub.add_argument("--encoding", help="目标编码/子类型，例如 PCM_16、PCM_24、FLOAT")
            sub.add_argument("--bitrate", default="192k", help="MP3/M4A/AAC 目标码率，默认 192k")
            sub.add_argument("--overwrite", action="store_true", help="允许覆盖已有输出文件")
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
