# FSG 统一资源体系

本目录提供跨媒体通用的资源索引、定位、读取与显式导入能力。它不负责解码音频、绘制 SVG、解码视频或排版文档。

## 安装依赖

从仓库根目录执行：

```bash
python -m pip install -r 资源体系/requirements.txt
```

索引 XML 使用 `defusedxml`；HTTP(S) 网络请求使用 Microsoft AntiSSRF Python 与 Requests 适配；文件头类型识别使用 `filetype`。具体版本见 `requirements.txt`。

## 当前实现

- `load_index(path)`：读取并校验 UTF-8 XML 资源索引 0.1。
- `ResourceIndex.get(id, expected_type=None)`：按稳定数字编号查询资源。
- `LocalResourceLocator(index).resolve(id)`：定位索引文件目录内的本地资源，并检查路径穿越与符号链接逃逸。
- `NetworkResourceLocator(index).resolve(id)`：解析网络资源记录；不会在 resolve 阶段立即联网。
- `ResolvedNetworkResource.read_bytes/open/stream_to`：通过 AntiSSRF 安全会话读取 HTTP(S) 资源。
- `ResourceImporter(resource_root).import_url(...)`：显式导入 HTTP(S) 直接资源，执行大小/超时限制、内容识别、SHA-256 计算和原子落盘；不自动分配编号或改写索引。

## 首批真实素材

`素材库/资源索引.xml` 已登记三项真实素材：

- 两段鸟鸣/自然环境 OGG 录音。
- 一张晨雾农田 JPEG 照片。

来源、作者和许可见 `素材库/来源与许可.md`。这些条目当前指向 Wikimedia Commons 的原始媒体文件，属于**远程素材**，不是已经镜像到仓库的本地二进制文件。

## 最小用法

从仓库根目录运行：

```python
from 资源体系 import load_index, NetworkResourceLocator

index = load_index("资源体系/素材库/资源索引.xml")
record = index.get(1001, expected_type="audio")
resource = NetworkResourceLocator(index).resolve(record)
audio_bytes = resource.read_bytes()
print(len(audio_bytes))
```

本地资源路径以索引文件所在目录为基准。网络资源在显式读取时才发起请求。需要持久化到本地时，应明确调用 `ResourceImporter`。

## 资源导入边界

导入器不会自动创建资源索引条目，不会自动分配编号，也不会覆盖现有文件。导入报告包含本地相对路径、SHA-256、来源 URL、最终 URL、UTC 时间、字节数及媒体类型信息；调用方负责按项目流程持久化报告并登记索引。

## 规范与测试

资源索引规范目前仍为草案 0.1，尚未冻结。

```bash
python -m unittest discover -s 资源体系/测试 -v
```

该测试命令已加入 GitHub Actions。
