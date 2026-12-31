# 图像模块

FSG 统一媒体体系中的图像支线。当前主任务为 FSGSVG，负责图形描述、SVG 生成、资源引用和静态图像渲染。

## 与统一资源体系的边界

- 图像模块使用仓库根目录的统一资源索引与资源定位器。
- 索引负责资源身份、地址、类型和元数据；FSGSVG 负责图形语义与绘制顺序。
- SVG 命名空间 `http://www.w3.org/2000/svg` 是 XML 词汇表标识，不是网络资源地址。
- 外部图像必须通过统一资源索引中的数字 ID 引用；不允许任意外部 URL 由渲染器自行获取。

## 当前阶段

- M4：FSGSVG 首版实现已通过 Linux CI；Android/Termux 实机验证待执行。
- 已有 FSGSVG 安全解析器、资源 ID 编译器和 resvg_py PNG 渲染适配首版；CI 验收中。
- 工程计划：仓库根目录 `工程计划.md`。
- 依赖调查：`依赖登记表.md`。
- 规范草案：`FSGSVG/规范.md`。


## 当前 API

- `parse_fsgsvg(xml_text)`：使用 defusedxml 解析并校验 FSGSVG 0.1 静态子集。
- `compile_fsgsvg(xml_text, description_path)`：读取本地索引，按 `素材号` 加载图像并生成无外链的标准 SVG（栅格资源以内嵌 data URI 表示）。
- `render_fsgsvg(compiled, width=None, height=None)`：使用 resvg_py 将已规范化 SVG 渲染为 PNG；默认透明背景。

安装依赖：`python -m pip install -r requirements.txt`。从图像模块目录运行时设置 `PYTHONPATH=..`，以导入仓库根目录的统一资源包。


Android/Termux 验证步骤见 `验证Android.md`，脚本为 `验证Android.py`。Linux CI 已验证 resvg_py 0.6.0 和透明 PNG 输出，但不能替代 Termux 实机测试。
