"""跨平台一键启动入口（Windows / macOS / Linux）。

实际启动逻辑在 tools/run_local_demo.py；这里只保证从仓库根目录直接运行：

    python start-psyche.py
    python start-psyche.py --check
    python start-psyche.py --no-creds --no-open

Windows 可双击 start-psyche.cmd，macOS 可双击 start-psyche.command。
"""

from __future__ import annotations

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
runpy.run_path(str(ROOT / "tools" / "run_local_demo.py"), run_name="__main__")
