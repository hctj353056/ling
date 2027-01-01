# 声音模块

本模块是一个可独立调用、可扩展、可复现实验的声音处理与研究工程。

**接手工程前，先阅读 [工程计划](./工程计划.md) 和 [接手说明](./接手说明.md)。** 工程计划记录目标、架构、阶段、验收标准、变更规则和当前进度；新增支线或修改设计时，先更新计划，再执行。

## 三条主线

1. 通用声音工具：音频读取、解码、格式转换、编码与输出。
2. 声音信息研究：采样、量化、压缩的信息变化、误差分析与重建。
3. 声音表示研究：UDSR（Universal Digital Sound Representation，通用数字声音表示）。

## 当前已有

- `核心/数据模型.py`：统一解码音频数据模型，约定样本形状为 `(frames, channels)`，保留输入 dtype，不隐式归一化。
- `核心/异常.py`：统一异常类型。
- `核心/读写.py`：soundfile/libsndfile 读写、FFmpeg 解码回退、格式探测和显式片段读取。
- `核心/格式转换.py`：显式重采样、有限的声道映射和 WAV/FLAC/OGG/AIFF/MP3/M4A/AAC 转换。
- `main.py convert`：格式转换命令；`main.py analyze`：基础元数据探测命令。
- `测试/test_audio_data.py`：数据模型基础测试。
- `UDSR/单位模型.py`、`UDSR/合成.py`、`UDSR/拟合.py`：unit-sound/0.0.3 参数模型、渲染与候选拟合。
- `信息研究/切比雪夫.py`：Independent/C0/C1 分段切比雪夫拟合、稀疏约束求解、模型存取与边界误差指标。
- `信息研究/实验三.py`：六类合成信号族的 Independent/C0/C1 可复现参数扫描；结果见 `UDSR/实验三_初步结果.md`、`实验三_第二轮_16k.md` 及对应 JSON。
- `信息研究/修复.py`：孤立异常点候选检测和拉格朗日替换建议，不自动决定采用。
- `信息研究/瞬态.py`：STFT 正谱通量瞬态候选与周期估计。
- `信息研究/提取.py`：候选片段裁剪、WAV 导出、索引、可选参数拟合和周期试听预览。
- `信息研究/提取.py`：瞬态片段裁剪、WAV 导出、索引和可选单位模型拟合。
- `信息研究/README.md`：算法接口、模型边界、CLI 和测试说明。
- `核心/序列化.py`：UTF-8 原子 JSON 写入。
- `测试/test_unit_sound.py`：单位声音 schema、三类渲染/拟合、CLI 与 JSON 往返测试。
- `测试/test_signal_research.py`：切比雪夫模型往返、损坏模型检测、孤立点修复候选、人工脉冲列检测与研究 CLI 测试。
- `历史实验/`：V0.0.3 扩展版算法基线、迁移映射与历史结果边界。
- `素材/来源与许可.md`：历史素材来源和公开边界记录。

## FSGSound 时间轴描述语言（第一版基础实现）

`FSGSound/规范.md` 记录声明式时间轴格式。当前 `FSGSound/描述.py` 提供 `parse_fsg()` 和 `compile_timeline()`：声明素材完整时长、素材内部取样区间、成品播放位置、周期调度，并输出播放事件与静音区间。示例与边界见规范文件。当前 `compile_fsg(xml_text, description_path)` 会读取根节点声明的本地统一资源索引，按数字编号加载本地/HTTP(S) 音频并调用现有读写层解码；`load_fsg_assets()` 可单独使用。网络素材只临时下载用于解码，不会持久化或改写索引。当前已提供 `mix_timeline()`、`render_timeline()` 与 `render_fsg()`：使用 float64 对重叠事件线性求和，并可输出 WAV。默认要求所有素材采样率和声道数一致；若要混合不同格式素材，必须显式指定 `--sample-rate` 和/或 `--channels`。重采样复用核心格式转换层的 polyphase FIR 实现；声道映射支持保留、单声道复制和多声道平均下混。不自动归一化或限幅，PCM 越界时明确报错。CLI 可使用 `python main.py render-fsg scene.fsg output.wav --encoding PCM_24 --sample-rate 48000 --channels 2`。测试位于 `测试/test_fsgsound.py` 和 `测试/test_fsgsound_resources.py`。

## 目录职责

- 素材：原始音频与测试素材；公开素材必须记录来源与许可依据。
- 中间处理：解码数据、缓存、拟合参数和临时产物。
- 成品：正式 WAV、FSGSound 文件和报告。
- 核心：通用音频处理能力。
- 信息研究：信息损失与恢复研究。
- UDSR：自主声音表示研究。
- 上游依赖：第三方项目、版本、许可证和更新记录。
- 配置：日常与实验参数模板。
- 历史实验：旧系统基线、算法说明和迁移记录。

## 重要边界

- WAV 是容器；是否无损取决于内部编码。
- 有损音频解码为 PCM WAV，只能无损保存解码结果，不会恢复此前丢失的信息。
- 内部 float64 计算不代表输入音频具有 64-bit 精度。
- “来源于网络，侵权联系删除”只是联系说明，不构成许可或授权证明。
- 真人声音、第三方音乐及其可识别派生物，在权利依据和隐私处理核实前不公开上传。
- 复用开源项目时，登记来源、版本、具体使用部分及许可证义务。

CLI 已实现 `convert`、`analyze`、`unit-fit`、`unit-render`、`fit-chebyshev`、`compare-chebyshev`、`experiment-chebyshev`、`detect-transients`、`extract-transients`、`render-fsg`。最新主 CI run 53002552951（run 751）成功：声音模块 66 项测试、统一资源体系 40 项、媒体引擎 51 项、FSGSVG 18 项、FSGVideo 60 项全部通过，Python compileall 与 Pylint 均成功。`encode`、`decode`、FSGSound `fit`、`reconstruct` 仍未实现。`analyze` 目前只探测文件元数据，不是完整声学分析。

研究命令示例（在声音模块目录执行）：

```bash
python main.py fit-chebyshev input.wav model.npz --segment-seconds 0.001 --degree 11 --continuity C1
python main.py compare-chebyshev input.wav comparison/ --segment-seconds 0.001 --degree 11
python main.py experiment-chebyshev experiment-3.json
python main.py fit-chebyshev input.wav model.npz --repair-candidates
python main.py detect-transients input.wav transients.json --count 16
python main.py extract-transients input.wav clips/ --count 16 --before 0.03 --after 0.4 --fit
python main.py render-fsg scene.fsg output.wav --encoding PCM_24
```

`--repair-candidates` 只对孤立异常点提出候选；重新拟合后只有当对原始输入的误差确实下降才采用。瞬态输出仍是候选事件，不是鼓点/节拍分类。


### 启动方式与统一入口

仓库根目录的 `main.py` 是统一命令行入口。入口会根据自身文件位置自动定位仓库根目录，不依赖当前工作目录，也不要求使用者设置 `PYTHONPATH`。

```bash
# 查看仓库中文帮助
python /path/to/ling/main.py -cn -帮助

# 查看声音模块中文帮助
python /path/to/ling/main.py -cn 声音 -帮助

# 直接使用声音模块入口也不要求设置 PYTHONPATH
python /path/to/ling/声音模块/main.py --help
```

声音模块通过仓库根目录的 `资源体系` 和 `媒体引擎` 复用公共能力；模块入口会自行定位仓库根目录。模块导入路径属于工程内部实现，不应转化为使用者的额外操作要求。

第一版索引表地址为相对于 `.fsg` 文件目录的 `本地:` 相对路径；索引表可引用本地或 HTTP(S) 音频资源。网络音频经安全定位器流式读取到临时文件后解码，临时文件随后清理。
