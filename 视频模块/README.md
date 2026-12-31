# 视频模块

FSG 统一媒体体系中的视频支线。当前 FSGVideo 0.1 已具备从描述文件、统一资源索引到 MP4 输出的首版执行链；语法规范仍为草案，尚未冻结。

## 架构边界

- 统一资源索引与资源定位由仓库根目录的资源体系负责。
- 声音内容与音频处理复用声音模块及媒体引擎。
- 图形/矢量场景复用图像模块 FSGSVG。
- 视频模块负责时间轴编排、源媒体验证、视觉合成、音频混合、编码与封装。
- FFmpeg/FFprobe 负责实际媒体解码、滤镜、编码和封装；不自研编解码器，不在仓库分发二进制。

## 环境要求

- Python 3.11 或项目当前 CI 支持的 Python 版本。
- 安装系统 FFmpeg 和 FFprobe，并确保二者位于 PATH。
- FFmpeg 构建需包含 MP4 muxer、libx264、基础视频滤镜；有音频事件时还需 AAC encoder 和音频滤镜。
- 具体能力在运行时通过 query_ffmpeg_capabilities() 探测；不自动下载、安装或切换编码器。
- 安装 Python 依赖：在仓库根目录执行 `pip install -r 视频模块/requirements.txt`。

## 当前公开 API

从仓库根目录运行时：

```python
from 视频模块.FSGVideo import (
    parse_fsgvideo,
    compile_fsgvideo,
    validate_fsgvideo_sources,
    prepare_fsgvideo_assets,
    build_ffmpeg_render_plan,
    render_fsgvideo,
    RenderOptions,
)
from 媒体引擎 import query_ffmpeg_capabilities
```

- `parse_fsgvideo(xml_text)`：安全解析描述文件，返回 FSGVideoDocument 和共享 MediaTimeline。
- `compile_fsgvideo(xml_text, description_path)`：解析统一资源索引，验证资源类型/本地路径，返回 CompiledFSGVideo。
- `validate_fsgvideo_sources(compiled)`：通过 FFprobe 验证音视频流与源区间，返回 SourceProbe 元组；同一资源只探测一次。
- `prepare_fsgvideo_assets(compiled)`：准备活动资源；FSGSVG 场景临时栅格化为 PNG。返回对象应使用 `with` 管理。
- `build_ffmpeg_render_plan(prepared, source_probes, capabilities, options=None)`：生成不可变 FFmpegRenderPlan，不启动外部进程、不写成品。
- `render_fsgvideo(prepared, source_probes, capabilities, output_path, options=None, overwrite=False, timeout=600)`：执行 FFmpeg，验证临时 MP4，再原子发布，返回 RenderResult。
- `RenderResult.to_dict()`：返回可 JSON 序列化的 `fsgvideo-render-report/0.1` 构建报告。

## 最小项目结构

```text
project/
├── assets.xml
├── project.fsgvideo
└── video.mp4
```

资源索引 `assets.xml`：

```xml
<资源索引 版本="0.1">
  <资源 编号="1" 类型="video"
       地址="本地:video.mp4" 媒体类型="video/mp4"/>
</资源索引>
```

描述文件 `project.fsgvideo`：

```xml
<fsgvideo 版本="0.1" 索引表="本地:assets.xml"
          宽="640" 高="480" 帧率="30fps"
          音频采样率="48000Hz" 时长="10s" 背景="#000000">
  <轨道 编号="画面" 类型="视觉" 顺序="0">
    <视频 素材号="1" 源开始="0s" 源结束="10s"
         开始="0s" 顺序="0"/>
  </轨道>
</fsgvideo>
```

Python 执行：

```python
from pathlib import Path

from 视频模块.FSGVideo import (
    compile_fsgvideo,
    prepare_fsgvideo_assets,
    render_fsgvideo,
    validate_fsgvideo_sources,
)
from 媒体引擎 import query_ffmpeg_capabilities

project = Path("project")
description_path = project / "project.fsgvideo"
description = description_path.read_text(encoding="utf-8")

compiled = compile_fsgvideo(description, description_path)
source_probes = validate_fsgvideo_sources(compiled)
capabilities = query_ffmpeg_capabilities()

with prepare_fsgvideo_assets(compiled) as prepared:
    result = render_fsgvideo(
        prepared,
        source_probes,
        capabilities,
        project / "output.mp4",
    )

print(result.to_dict())
```

上例要求 `video.mp4` 至少包含 10 秒可用视频流；输出目录必须已存在。若需要音频，在索引中声明 audio 资源，并在音频轨道中添加 `音频` 事件。

## 时间与输出语义

- 所有区间为左闭右开 `[start, end)`；内部使用 Fraction，帧率可写整数、小数或有理数（如 `30000/1001fps`）。
- 事件超出成品总时长时在总时长处截断；音频/视频源区间同步截断相同长度。
- 输出帧数为 `ceil(请求时长 × 帧率)`；实际视频时长按帧网格量化。音频样本数按量化后视频时长和声明采样率计算。
- 视觉事件按轨道顺序与轨道内事件顺序合成；音频事件按线性振幅增益混合。首版不自动归一化、限幅或下混。
- 多个音频源要求声道数与有效布局兼容；不能可靠协商时明确失败，不猜测、不静默改变布局。
- 视频素材自带音轨默认忽略；音频必须作为独立事件声明。

## 安全与失败语义

- 第一版只允许统一资源索引中的本地资源；不把网络 URL 直接传给 FFmpeg。
- 默认不覆盖已有输出；仅在临时 MP4 通过 FFprobe 校验后原子发布。
- 不支持安全原子 no-clobber 发布的文件系统会明确失败，不降级为非原子复制。
- FFmpeg/FFprobe 缺失、超时、非零退出，或缺少必要编码器/封装器/滤镜时明确失败。
- 失败时清理临时工作目录，不发布半成品。
- FFprobe 会实际解码统计成品帧数；长视频会增加验证耗时。
- 构建报告记录输出参数、FFmpeg 版本/构建配置/许可证类别和输入资源摘要；默认不额外对大型输入做全量 SHA-256。

## 已知范围限制

FSGVideo 0.1 暂不支持 VFR、变速、倒放、循环、转场、复杂滤镜、动态 SVG、嵌套 FSGVideo、透明视频、实时摄像头、直播、字幕识别或 AI 视频生成。规范见 [FSGVideo 规范草案](FSGVideo/规范.md)。

## 工程记录

- [工程计划](工程计划.md)
- [依赖登记表](依赖登记表.md)
- [平台兼容性评估](平台兼容性.md)
- [接手说明](FSGVideo/接手说明.md)
