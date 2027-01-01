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


## 开放素材库接入（0.2）

已增加开放素材发现与本地初始化入口：

- `发现素材.py`：搜索 Wikimedia Commons，返回文件直链、来源页、作者、许可、媒体类型和大小等 JSON 元数据；支持音频、图像、视频过滤。
- `发现素材.py --source freesound`：通过 Freesound API 搜索声音。API Key 从环境变量 `FREESOUND_API_KEY` 读取，不写入仓库；当前结果使用官方预览链接并标注 `quality=preview`。原始文件下载需要 OAuth2。
- `素材库/来源目录.json`：登记来源、API、认证方式与许可策略。
- `素材库/初始化清单示例.json`：人工审核后可复制为实际选择清单。
- `初始化素材.py`：只下载清单中明确选中的条目，调用现有安全导入器，执行大小限制、文件类型识别、SHA-256 计算与原子落盘；拒绝覆盖已有文件。

从仓库根目录使用：

```bash
# 搜索 Wikimedia Commons 音频候选，输出 JSON
python 资源体系/发现素材.py --source commons --type audio --query "birds" --output 候选.json

# 搜索 Freesound（先在本地设置 FREESOUND_API_KEY）
python 资源体系/发现素材.py --source freesound --query "forest ambience" --output 声音候选.json

# 下载首批已登记的演示素材到本地缓存
python main.py 初始化素材 资源体系/素材库/默认素材清单.json

# 也可以下载自己审核后的 JSON 清单
python main.py 初始化素材 素材清单.json
```

发现与下载分离：搜索结果不会自动进入素材库，也不会自动下载。许可字段缺失、许可不兼容或仅有预览文件的资源，应先审核再决定用途。下载器不抓取 HTML 页面，只接受媒体直链。


## 统一资源访问适配层

`ResourceResolver(index).resolve(id, expected_type=...)` 是媒体模块读取索引资源的统一入口。它按地址方案选择本地或 HTTP(S) 后端，并返回同一 `ResolvedResource` 接口：`open()`、`read_bytes()`、`stream_to(destination)`。`is_local` 和 `path` 仅对本地资源有效，网络资源不会伪造本地路径。`expected_type` 只校验索引记录声明的资源类型；实际解码、内容识别和渲染仍由各自媒体模块完成。
