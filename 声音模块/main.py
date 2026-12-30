"""声音模块统一命令行入口（当前为工程骨架）。

运行：python main.py --help
具体命令将按工程计划逐阶段实现。
"""
import argparse
import sys

COMMANDS = {
    "convert": "转换音频格式（尚未实现）",
    "analyze": "分析音频（尚未实现）",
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
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return 0
    parser.error(
        f"命令 '{args.command}' 尚未实现。请查看 工程计划.md 的阶段进度。"
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
