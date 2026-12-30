#!/usr/bin/env python
"""备份 CLI 入口：把 core 目录加入 sys.path 后调用 services.backup_service。

用法（在项目根目录）：
    core\\.venv\\Scripts\\python.exe core\\backup_data.py
    core\\.venv\\Scripts\\python.exe core\\backup_data.py --media
或双击 backup_data.bat。
"""

import sys
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from integrations.backup_service import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
