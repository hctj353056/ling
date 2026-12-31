# Android / Termux 验证

resvg_py 0.6.0 在 PyPI 发布了 Android API 24+ ARM64 v8a wheel，但 Termux 的 pip 是否会自动接受该 wheel tag 尚未验证。

在 Android ARM64 的 Termux Python 环境中：

1. 进入仓库根目录。
2. 执行 `python -m pip install -r 图像模块/requirements.txt`。
3. 执行 `cd 图像模块 && PYTHONPATH=.. python 验证Android.py`。

成功时应输出 Python 平台信息、resvg_py 版本和 PNG 签名校验结果。

如果安装阶段提示没有匹配发行版，不要手工强制安装不匹配的平台 wheel。先执行 `python -m pip debug --verbose`，保存完整输出，用于判断 Termux 当前 Python 支持的 wheel tags。

此验证只检查原生渲染库能否在当前 Android Python 环境导入并完成最小 SVG→PNG 渲染，不代表完整 FSGSVG 的 Android 验收。
