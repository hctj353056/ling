# 媒体引擎

跨媒体共享的外部工具执行层，供声音、视频及其他媒体模块复用。

## API

- find_executable(name)：在 PATH 中查找可执行程序；未找到返回 None。
- require_executable(name)：查找可执行程序；未找到抛出 ExternalToolNotFoundError。
- run_command(argv, timeout=120, cwd=None, env=None, input_bytes=None)：使用参数数组执行外部命令，返回 CompletedProcess[bytes]。
- 异常：ExternalToolNotFoundError、ExternalToolTimeoutError、ExternalToolProcessError、ExternalToolError。

## 安全与边界

- 命令必须是参数序列；不接受整条命令字符串。
- 固定使用 shell=False；不通过 shell 拼接参数，路径和参数作为独立 argv 项传递。
- 超时显式控制；命令非零退出时保留 returncode/stdout/stderr，并截断异常消息中的 stderr。
- 不自动下载、安装或升级外部工具；只使用系统 PATH 中已安装的程序。
- stdout 不限制大小，因为音频解码可能通过 pipe 输出原始样本；调用方不得让无限量日志或媒体数据意外进入内存捕获。未来需要大体积实时流时，应另建 Popen 流式 API，不应滥用 run_command。
- 本模块不实现 FFmpeg 参数、音视频语义或编解码；这些属于各媒体模块。

## 依赖

仅使用 Python 标准库，无新增第三方依赖。