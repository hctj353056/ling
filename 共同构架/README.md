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

## 精确媒体时间基

- parse_media_time：将秒/毫秒文本转换为 Fraction 秒数。
- parse_frame_rate：解析整数/小数/有理数帧率，例如 30fps、29.97fps、30000/1001fps。
- build_media_time_grid：计算帧周期与音频采样周期的公共有理数时间基。
- frame_index_at_or_after / sample_index_at_or_after：按左闭右开边界语义向上取整。
- frame_pts / sample_pts：将帧号/样本号映射到公共时间基 tick。

时间基工具拒绝 float 输入，避免二进制浮点近似进入精确时间轴。


## 统一时间轴 IR

- TimeInterval：左闭右开 [start, end) 秒区间。
- AudioEvent / VideoEvent：同时记录源素材区间与成品时间区间；第一版要求两者时长相等，不支持变速。
- ImageEvent / SvgEvent：静态资源，只记录成品时间区间。
- TimelineTrack：audio 或 visual 轨道，轨道顺序与资源 ID 分离。
- MediaTimeline：包含总时长、轨道、可选帧率和音频采样率；只做结构验证，不调度、不混音、不合成、不编码。


## FFprobe 元数据

- probe_media(path)：通过 FFprobe JSON 读取流类型、编码、time_base、duration_ts、宽高、帧率、采样率和声道数。
- 优先用 duration_ts × time_base 计算精确流时长；缺失时回退到十进制 duration 并转换为 Fraction。
- 探测只读元数据，不解码整段媒体。


CI 会临时安装系统 FFmpeg/FFprobe 运行真实媒体元数据 smoke test；仓库不携带二进制，生产环境需由用户自行安装并确保 PATH 可发现。


## FFmpeg 能力探测

- query_ffmpeg_capabilities()：读取系统 FFmpeg 版本、构建配置、许可证文本、编码器、封装器和滤镜列表。
- FFmpegCapabilities.require_encoder/muxer/filter：在生成渲染计划前检查指定能力是否存在。
- 只探测系统已安装程序，不自动下载或安装 FFmpeg。
- license_kind 是对 FFmpeg -L 输出的粗粒度识别，不替代对具体构建配置和第三方组件许可证的核查。
