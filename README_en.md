# ling | Modular Experiment Repository

This repository hosts personal experiments across multiple fields. Each research area is organized as an independent module.

## Structure

```text
ling/
├── README.md
├── README_en.md
├── 旧/                 # Preserved legacy designs and code
├── 声音模块/           # Sound representation, analysis, fitting and reconstruction
│   └── UDSR/
└── 图像模块/           # Image, SVG and related representation experiments
```

## Module principles

- **Isolation:** Each module owns its code, dependencies, data, results and documentation.
- **Clear boundaries:** Modules are decoupled by default.
- **Preservation:** Existing work is retained under `旧/`; this migration does not refactor or delete it.
- **Incremental development:** Establish a clear structure before adding implementations.
- **Reproducibility:** Record methods, inputs, parameters, results and unresolved questions separately.

## Current modules

- **Sound module:** UDSR experiments on discrete samples, piecewise-function fitting, parameterized representations and reconstruction. See [声音模块/UDSR](./声音模块/UDSR/README.md).
- **Image module:** Reserved for image and SVG experiments. It currently contains placeholders only.

Previous neural-network, agent-architecture, digital-worm, quine, virtual-machine and related files are preserved under [旧](./旧/).
