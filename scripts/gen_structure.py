"""生成 README 的「代码结构」一节（不手写，避免文档与代码漂移）。

用法：python scripts/gen_structure.py          # 写入/更新 README.md 的标记区
      python scripts/gen_structure.py --check  # 只检查 README 是否最新（CI/自检用）

输出内容：core 各层模块清单 + 每个模块 docstring 的第一行（没有就标"（无说明）"）。
标记区：<!-- STRUCTURE:BEGIN --> ... <!-- STRUCTURE:END -->
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "core")
README = os.path.join(ROOT, "README.md")

BEGIN = "<!-- STRUCTURE:BEGIN -->"
END = "<!-- STRUCTURE:END -->"

LAYERS = [
    ("", "顶层：入口与基础设施"),
    ("services", "`services/`：业务编排"),
    ("integrations", "`integrations/`：外部系统集成"),
    ("routers", "`routers/`：HTTP 接口"),
    ("motion", "`motion/`：动作库与引擎"),
    ("tests", "`tests/`：自测脚本"),
]
SKIP_DIRS = {".venv", "__pycache__", "static"}


def first_doc_line(path: str) -> str:
    """只认模块级 docstring；没有就明说，避免把函数 docstring 或注释当成职责。"""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (SyntaxError, UnicodeDecodeError):
        return "（无法解析）"
    doc = ast.get_docstring(tree)
    if doc:
        return doc.strip().split("\n")[0].strip()
    return "（无模块 docstring，待补）"


def build() -> str:
    out = [BEGIN, ""]
    for sub, title in LAYERS:
        d = os.path.join(CORE, sub) if sub else CORE
        if not os.path.isdir(d):
            continue
        names = sorted(f for f in os.listdir(d)
                       if f.endswith(".py") and f != "__init__.py")
        if not names:
            continue
        out.append(f"### {title}")
        out.append("")
        out.append("| 模块 | 职责（取自模块 docstring 首行） |")
        out.append("|---|---|")
        for n in names:
            rel = f"{sub}/{n}" if sub else n
            desc = first_doc_line(os.path.join(d, n)).replace("|", "/")
            out.append(f"| `{rel}` | {desc} |")
        out.append("")
    out.append("> 本节由 `scripts/gen_structure.py` 生成，请勿手改；"
               "新增/搬动模块后重新运行即可。")
    out.append("")
    out.append(END)
    return "\n".join(out)


def main() -> int:
    block = build()
    with open(README, encoding="utf-8") as f:
        text = f.read()

    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        _, tail = rest.split(END, 1)
        new = head + block + tail
    else:
        anchor = "## 性能基线"
        section = ("## 代码结构\n\n"
                   "后端 `core/` 按「入口与基础设施 / 业务 / 集成 / 接口 / 动作 / 自测」"
                   "分层，导入统一为绝对导入（`core` 在 `sys.path` 上）。\n\n"
                   + block + "\n\n")
        if anchor in text:
            head, tail = text.split(anchor, 1)
            new = head + section + anchor + tail
        else:
            new = text.rstrip() + "\n\n" + section

    if "--check" in sys.argv:
        if new != text:
            print("README 的代码结构一节已过期，请运行 python scripts/gen_structure.py")
            return 1
        print("README 代码结构一节是最新的。")
        return 0

    if new != text:
        with open(README, "w", encoding="utf-8") as f:
            f.write(new)
        print("已更新 README.md 的代码结构一节。")
    else:
        print("README.md 已是最新，无需改动。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
