# FSG 统一资源体系

本目录提供跨媒体通用的资源索引与定位能力。它不属于声音模块专属实现，也不负责解码音频、绘制 SVG、解码视频或排版文档。

## 安装依赖

从仓库根目录执行：

```bash
python -m pip install -r 资源体系/requirements.txt
```

索引 XML 使用 `defusedxml` 解析器（PSF License）。HTTP(S) 网络请求使用 Microsoft AntiSSRF Python（MIT，固定 1.0.0）和 Requests 适配。文件头类型识别使用 `filetype` 1.2.0（MIT，纯 Python）；它只提供格式线索，不是安全扫描器。具体依赖见 `requirements.txt`。

## 当前实现

- `load_index(path)`：读取并校验 UTF-8 XML 资源索引 0.1。
- `ResourceIndex.get(id, expected_type=None)`：按稳定数字编号查询资源，可校验预期资源类型。
- `LocalResourceLocator(index).resolve(id)`：解析索引文件目录内的本地资源，校验符号链接最终目标没有越出资源根目录。
- `ResolvedLocalResource.open()`：以二进制只读方式打开已定位的本地文件。\n- `NetworkResourceLocator(index).resolve(id)`：解析网络资源记录；不会立即联网。\n- `ResolvedNetworkResource.open()` / `read_bytes()`：通过 AntiSSRF 会话读取 HTTP(S) 直接资源，返回内存二进制句柄/字节。
- `ResolvedNetworkResource.stream_to(fileobj)`：安全地把网络响应流式写入调用方已打开的二进制句柄。
- `ResourceImporter(resource_root).import_url(url, relative_path, expected_type=None)`：显式导入 HTTP(S) 直接资源，返回 `ImportReport`，包含本地相对路径、SHA-256、原始/最终 URL、UTC 时间、字节数及媒体类型信息。

## 最小用法

从仓库根目录运行：

```python
from 资源体系 import load_index, LocalResourceLocator

index = load_index("资源体系/示例/资源索引.xml")
record = index.get(1, expected_type="audio")
resource = LocalResourceLocator(index).resolve(record)

with resource.open() as audio_file:
    header = audio_file.read(16)
```

示例索引中的本地资源路径仅用于展示格式；实际运行前需要按示例目录创建对应文件。

## 显式导入示例

```python
from 资源体系 import ResourceImporter

importer = ResourceImporter("素材库", max_bytes=256 * 1024 * 1024)
report = importer.import_url(
    "https://example.com/audio.wav",
    "声音/audio.wav",
    expected_type="audio",
)
print(report.sha256, report.local_path, report.final_url)
```

目标父目录（此例中的 `素材库/声音`）必须预先存在并位于资源根目录内。导入返回的 `ImportReport` 包含来源和摘要信息；调用方应按自己的项目流程持久化该报告。导入器不自动创建资源索引条目。

导入完成后，若 `ResourceImporter.resource_root` 与资源索引文件所在目录相同，调用方可将 `ImportReport.local_path` 登记为 `本地:<local_path>`，并将 `sha256`、`source_url`、媒体类型写入对应可选字段。资源编号和类型由调用方决定；导入器不写索引。导入报告本身由调用方按需持久化。

## 当前边界

- 只实现本地资源定位；网络 URL 目前只在索引解析阶段校验语法。
- 对网络资源调用本地定位器会得到明确的“不支持”异常，不会隐式联网。
- 尚未实现 HTTP(S) 网络定位器、资源导入器、自动编号分配或索引表写入。
- 索引 0.1 当前只接受内建类型及 `x-` 扩展类型；遇到未支持的媒体类型由上层适配器决定是否处理。
- 本地资源必须位于索引文件所在目录内；绝对路径、路径穿越和符号链接逃逸均拒绝。

## 测试

```bash
python -m unittest discover -s 资源体系/测试 -v
```

该测试命令已加入 GitHub Actions。
