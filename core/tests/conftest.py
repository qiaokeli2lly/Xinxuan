"""pytest 入口：把 core 目录加入 sys.path，让 tests/ 下的自测能 import 到业务模块。

注意：core/tests/ 里的自测是"直接 python 跑"的脚本（模块级执行 + print + exit code），
不是 pytest 函数。pytest 收集时会把模块当 import 执行一遍，所以
scripts/check.ps1 仍然按脚本逐个运行；pytest 仅作为可选的收集/调试入口。
"""

import os
import sys

CORE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
