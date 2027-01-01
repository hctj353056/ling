# CC0 单位声音素材

本目录对应 Kenney 发布的 CC0 音效拟合得到的参数化单位声音模型。

## 素材范围

- 上升音（riser-01）
- 下降音（drop-01）
- 叮声（ding-01）
- 呼啸（whoosh-02）
- 咔哒（click-03）
- 短弹音（pop-01）
- 轻击（impact-01）
- 闪音（sparkle-01）

原始素材来源：
- https://kenney.nl/assets/interface-sounds
- https://kenney.nl/assets/impact-sounds
- https://kenney.nl/assets/digital-audio

许可：CC0 1.0 Universal。原作者：Kenney。CC0 原文见本目录的 LICENSE-CC0-1.0.txt。

## 资源包结构

将随项目提供的 `ling-CC0单位声音-模型与WAV.zip` 解压到仓库根目录后，会得到：

- `模型/`：8 个 `unit-sound/0.0.3` 参数模型 JSON。
- `来源.json`：来源、原始文件名、许可及哈希记录。
- `许可/`：许可说明文本。
- `生成音频/`：由模型渲染得到的 8 个 WAV 和生成清单。

## 生成音频

从仓库根目录执行：

```bash
python 声音模块/生成CC0单位声音.py --encoding PCM_24
```

默认输出 48 kHz、单声道、PCM 24-bit WAV。已有输出不会被覆盖；明确需要重生成时再加 `--overwrite`。

## 模型边界

这些模型使用 `unit-sound/0.0.3` 格式，记录谐波或扫频参数、相位、包络和拟合指标。

**重要限制：**模型属于参数化近似，不是原始音频的无损编码；没有保存逐样本残差。因此生成 WAV 不是原始 Kenney 音频的逐样本复原。

## 公开范围

本批仅包含来源记录为 CC0-1.0 的 8 个单位声音模型。原始录音 `宋小睿.m4a`、`1_2_1_太上老君说常清静经（云观）.mp3` 及其衍生瞬态片段不属于公开上传范围。
