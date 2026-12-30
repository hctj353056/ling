# 信息研究模块

本目录保存与具体声学语义无关的信号分析算法。算法 API 接受统一 AudioData，不自行猜测声道映射，不覆盖输入文件。

## 当前模块

### 切比雪夫分段拟合

文件：`切比雪夫.py`

- API：`fit_piecewise_chebyshev(audio, segment_seconds=0.001, degree=11, continuity="independent")`；`continuity` 可选 `independent`、`C0`、`C1`。
- `C0` 约束相邻段端点函数值相等；`C1` 进一步约束实际时间一阶导数相等，采用稀疏 KKT 联合求解。
- API：`reconstruct_piecewise_chebyshev(model)`
- 新模型版本：`chebyshev-audio/0.0.3`，采用 cell-centered 坐标；旧版 `0.0.2` 继续按 endpoint-inclusive 坐标重建。
- 输出：分段系数、样本边界、系数边界、各段实际长度和阶数。
- 存取：`save_chebyshev_model` / `load_chebyshev_model`，NPZ 使用 `allow_pickle=False`。
- 指标：RMSE、relative RMSE、最大绝对误差、SNR、源 RMS、残差 RMS、边界函数值/导数跳变、约束矩阵结构秩、最大约束残差、系数数、有效参数数、拟合/重建耗时。

模型是分段参数近似，不保存逐样本残差。末段可能短于标准分段，使用其实际样本数和实际阶数。

### 孤立异常点候选修复

文件：`修复.py`

- API：`propose_isolated_repairs(original, baseline_reconstruction, threshold=8.0, max_fraction=0.00005)`
- 通过残差局部中位数/MAD 检测候选。
- 连续候选群不按孤立点处理。
- 只对孤立候选使用前后各两个点的三次拉格朗日插值。
- 返回清理候选数组与索引、原值、替换值、分数等审计记录。

此函数不决定是否采用。工作流必须对清理候选重新拟合，并比较“新模型对原始输入”的误差，只有误差下降才采用；不得把修复候选自动写回原始音频。

### 瞬态候选检测

文件：`瞬态.py`

- API：`detect_transients(audio, count=16, min_spacing_seconds=0.12)`
- 流程：STFT → 正谱通量 → 局部中位数/MAD → 峰值检测。
- 帧移严格按 `nperseg - noverlap` 计算，帧率为采样率除以实际帧移。
- 周期候选通过峰值序列自相关估计。

检测结果只代表算法提出的强瞬态候选，不等于已识别鼓点、撞击或真实节拍。候选必须试听/人工复核。

### 瞬态片段提取与索引

文件：`提取.py`

- API：`extract_transient_clips(audio, detection_report, before_seconds=0.03, after_seconds=0.4)`
- API：`export_transient_clips(..., fit_models=False, periodic_preview=False)`
- 每个候选独立写出 WAV，并在索引记录原始时间、截取边界、强度、谱通量、相邻候选间隔和实际 WAV 参数。
- 可选拟合单位声音 JSON；单段拟合失败时保留 WAV 并记录错误，不中断整批提取。
- 可选周期试听预览会重复最强候选片段，并记录限峰增益；它只是候选周期实验，不是节拍确认。
- 片段拟合失败时保留 WAV，在索引中记录错误。

## CLI

在声音模块目录执行：

```bash
python main.py fit-chebyshev input.wav model.npz --segment-seconds 0.001 --degree 11
python main.py fit-chebyshev input.wav model-c0.npz --continuity C0
python main.py fit-chebyshev input.wav model-c1.npz --continuity C1
python main.py compare-chebyshev input.wav comparison/ --segment-seconds 0.001 --degree 11
python main.py fit-chebyshev input.wav model.npz --repair-candidates
python main.py detect-transients input.wav transients.json --count 16
python main.py extract-transients input.wav clips/ --count 16 --before 0.03 --after 0.4 --fit
python main.py extract-transients input.wav clips/ --periodic-preview
python main.py extract-transients input.wav clips/ --fit --encoding FLOAT
```

`fit-chebyshev`、`detect-transients` 和 `extract-transients` 当前只接受单声道。多声道必须先显式转换。输出目录/文件不会覆盖已有内容，除非指定 `--overwrite`。

### Independent/C0/C1 多信号族实验

文件：`实验三.py`

API：`run_synthetic_continuity_experiment(...)`

六类固定生成器：
- 多谐波平稳信号；
- 线性扫频；
- 幅度调制；
- 分段频率/偏置变化；
- 高斯脉冲列；
- 固定 seed 高斯噪声。

默认扫描：采样率 8 kHz、时长 0.5 秒、分段时长 5/10/20 ms、多项式阶数 3/5/9。每组配置对三种模式使用同一数组和相同边界。报告包含误差、连续性跳变、约束诊断、参数量、拟合/重建耗时和 NPZ 模型字节数。

CLI：

```bash
python main.py experiment-chebyshev experiment-3.json
python main.py experiment-chebyshev quick.json --sample-rate 4000 --duration 0.2 --segment-seconds 0.02 --degrees 3 --seed 123
```

完整默认扫描会运行 6 × 3 × 3 × 3 = 162 次拟合。它只衡量数值近似、边界约束、文件大小和计算成本，不直接推断听觉质量。

## 测试

`测试/test_signal_research.py` 使用合成信号覆盖：

- 切比雪夫模型拟合、保存、回读和重建；
- 模型分段索引损坏检测；
- 孤立异常点的候选提出与原输入不变性；
- 人工脉冲列瞬态检测；
- CLI 的模型拟合与瞬态报告生成。

不需要真实录音作为测试依赖。
