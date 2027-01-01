"""ling 统一命令行入口。

从任意工作目录启动本文件；仓库内部的模块搜索路径由入口自行管理。
"""
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


GLOBAL_HELP = """ling｜统一命令行入口

用法：
  python main.py -cn -帮助
  python main.py -cn 声音 -帮助
  python main.py 声音 <声音命令> [参数...]

当前可用模块：
  声音    音频格式转换、音频探测、WAV 处理与 FSGSound 时间轴渲染

说明：
  素材                搜索 Wikimedia Commons / Freesound 开放素材\n  初始化素材          按 JSON 清单下载素材到本地缓存\n  -cn、--chinese       使用中文帮助（当前默认语言也是中文）
  -帮助、--帮助、-h   显示帮助
  模块内部命令及参数由对应模块负责。

示例：
  python main.py -cn 声音 -帮助
  python main.py 素材 --source commons --type audio --query "birds"\n  python main.py 初始化素材 素材清单.json\n  python main.py 声音 analyze input.wav
  python main.py 声音 convert input.wav output.flac
"""


def _is_help_token(token):
    return token in {"-h", "--help", "-帮助", "--帮助", "帮助"}


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)

    # 目前仓库提供中文界面；接受显式语言选项，避免用户输入时产生歧义。
    arguments = [item for item in arguments if item not in {"-cn", "--chinese"}]

    if not arguments or _is_help_token(arguments[0]):
        print(GLOBAL_HELP, end="")
        return 0

    module_name = arguments.pop(0)
    if module_name in {"素材", "resources", "resource"}:
        from 资源体系.发现素材 import main as discover_main
        return discover_main(arguments)

    if module_name in {"初始化素材", "init-resources"}:
        from 初始化素材 import main as initialize_main
        return initialize_main(arguments)

    if module_name not in {"声音", "sound", "audio"}:
        print(f"错误：未知模块“{module_name}”。\n", file=sys.stderr)
        print(GLOBAL_HELP, end="", file=sys.stderr)
        return 2

    if not arguments or _is_help_token(arguments[0]):
        arguments = ["--help"] + arguments[1:] if arguments else ["--help"]
    else:
        arguments = ["--help" if _is_help_token(item) else item for item in arguments]

    # 导入发生在项目根目录加入 sys.path 之后；声音模块自身也会独立定位根目录。
    from importlib import import_module

    sound_module = import_module("声音模块.main")
    sys.argv = [str(PROJECT_ROOT / "声音模块" / "main.py"), *arguments]
    return sound_module.main()


if __name__ == "__main__":
    raise SystemExit(main())
