# -*- coding: utf-8 -*-
"""在 Android/Termux 上验证 resvg_py 的导入与最小 PNG 渲染。"""
import platform
import sys
import sysconfig

import resvg_py


def main():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'width="2" height="2" viewBox="0 0 2 2">'
        '<rect x="0" y="0" width="2" height="2" fill="#336699"/>'
        '</svg>'
    )
    png = resvg_py.svg_to_bytes(svg_string=svg, max_depth=64)
    valid = png.startswith(b"\x89PNG\r\n\x1a\n")
    print(f"Python: {sys.version.split()[0]}")
    print(f"Platform: {sys.platform} / {sysconfig.get_platform()}")
    print(f"Machine: {platform.machine()}")
    print(f"resvg_py: {getattr(resvg_py, '__version__', 'version attribute unavailable')}")
    print(f"PNG bytes: {len(png)}")
    print(f"PNG signature valid: {valid}")
    if not valid:
        raise SystemExit("resvg_py did not return a valid PNG")


if __name__ == "__main__":
    main()
