# ling | Modular Experiment Repository

This repository hosts personal experiments across multiple fields. The current main line is the FSG unified resource and multimedia description system: each media module has its own description language, and they share one resource index and locator.

See [工程现状](./工程现状.md) (current status) and [工程计划](./工程计划.md) (design and history), both in Chinese.

## Command line

```bash
python /path/to/ling/main.py -帮助
python /path/to/ling/main.py sound analyze input.wav
python /path/to/ling/main.py resources --source commons --type audio --query "birds"
```

## Structure

```text
ling/
├── main.py        # Unified CLI entry
├── 资源体系/      # Resource index, locating, importing, open-asset discovery
├── 共同构架/      # External tools, media probing, time base and timeline
├── 声音模块/      # Sound analysis, UDSR, FSGSound
├── 图像模块/      # FSGSVG description and rendering
├── 视频模块/      # FSGVideo description and rendering
└── 旧/            # Archived legacy designs and code
```

## Module principles

- Each module owns its code, dependencies, data and documentation.
- Shared resource and media capabilities live in `资源体系/` and `共同构架/`.
- Existing work under `旧/` is kept as an archive.
- Record methods, inputs, parameters, results and unresolved questions separately.
