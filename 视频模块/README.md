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


## 正式渲染

`render_fsgvideo(prepared, source_probes, capabilities, output_path, options=None, overwrite=False, timeout=600)` 执行 FFmpeg 并返回 RenderResult。

- 只在临时 MP4 通过 FFprobe 成品检查后发布。
- 默认拒绝覆盖已有目标；overwrite=True 才允许原子替换。
- 输出目录必须预先存在，输出扩展名必须为 .mp4。
- 不支持 renameat2(RENAME_NOREPLACE) 且硬链接回退不可用的文件系统会明确失败，不会退化为复制。
- 成品帧数会通过 FFprobe 实际解码统计；长视频会增加验证耗时。


`RenderResult.to_dict()` 返回可 JSON 序列化的 `fsgvideo-render-report/0.1` 构建报告，包含成品信息、画布/帧率/采样率、编码选项、FFmpeg 版本/构建配置/许可证类别和输入资源 ID/类型/本地路径。报告只返回，不自动写入旁路文件；首版不自动对大型输入做全量 SHA-256。


## Android / Termux 注意事项

平台限制与当前证据见 [平台兼容性评估](平台兼容性.md)。Termux 优先使用 Bionic renameat2(RENAME_NOREPLACE) 完成原子 no-clobber 发布；建议输出到私有 $HOME。公共共享存储可能不支持该标志，且 Android SELinux 禁止硬链接回退，遇到不支持时会明确失败。当前 profile 使用 libx264 软件编码，尚未接入 MediaCodec 硬件编码。
