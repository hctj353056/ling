# 视频模块

FSG 统一媒体体系中的视频支线，当前启动 M5/FSGVideo 设计与复用调查。

## 架构边界

- 统一资源索引与资源定位由仓库根目录的资源体系负责。
- 声音内容与音频渲染由声音模块负责。
- 图形描述与 SVG/PNG 渲染由图像模块负责。
- 视频模块负责时间轴编排、帧序列组织、视频编码和音视频封装；不自行实现音视频编解码器。
- 首选复用系统 FFmpeg/ffprobe；不在仓库内分发 FFmpeg 二进制。

## 当前状态

- 已完成 M5.1 通用外部工具层和 M5.2 有理数时间基/Timeline IR；M5.3 FSGVideo 0.1 解析与本地资源绑定、M5.4 FFprobe 源区间验证已通过真实集成测试和 CI。
- 当前解析 FSGVideo 0.1 并编译到共享 Timeline IR；下一步建立 FFmpeg 渲染/封装流程。
- 依赖调查：依赖登记表.md。
- 工程计划：工程计划.md。
- 规范草案：FSGVideo/规范.md。


## 当前 API

- parse_fsgvideo(xml_text)：安全解析描述文件并生成 MediaTimeline。
- compile_fsgvideo(xml_text, description_path)：解析统一索引，验证资源类型和本地路径，返回已绑定的资源路径。
- 当前不启动 ffprobe/FFmpeg，不验证素材实际时长，也不生成视频文件。


## 输出配置

- RenderOptions：首版 MP4/libx264/AAC，yuv420p，CRF/preset/音频码率可配置。
- 调用前使用媒体引擎 query_ffmpeg_capabilities 检查编码器、封装器和滤镜。
- 当前尚未实现 RenderPlan/实际编码；RenderOptions 只负责配置与能力预检。


- prepare_fsgvideo_assets(compiled)：将活动 FSGSVG 场景渲染为临时 PNG，其他资源沿用已验证本地路径；返回 PreparedFSGVideo，需使用 with 或显式 close() 清理临时文件。


## FFmpeg 渲染计划

- `build_ffmpeg_render_plan(prepared, source_probes, capabilities, options)` 将已准备的本地资源和统一时间轴 IR 编译为不可变 `FFmpegRenderPlan`。
- `plan.filter_graph` 是 FFmpeg filter graph；`plan.input_arguments` 是输入 argv；`plan.command_arguments(...)` 生成完整命令参数数组。
- 计划生成不启动 FFmpeg、不写文件；实际执行与安全发布将在后续阶段实现。
- 首版按轨道层级合成视觉事件，混合音频事件；不自动限幅、归一化或下混。
