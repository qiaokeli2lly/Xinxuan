"""静态导入守卫：core 内部导入必须能解析到真实文件，且必须是绝对导入。

为什么需要：
  2026-12-30 把 core 从"包模式 / 脚本模式双兼容"统一成绝对导入、并按
  基础设施 / 业务 / 集成 / 接口 / 动作分层归位之后，任何一次模块搬动都可能
  留下悬空导入——而悬空导入只在真正执行到那条语句时才炸（尤其是函数里的懒加载），
  编译检查和现有自测都抓不到。这个脚本用 ast 静态扫一遍，秒级发现。

检查三件事：
  1. 不允许相对导入（from . / from ..）。
  2. core 内部导入必须能解析到真实文件 / 包。
  3. 分层方向：routers → services / integrations / 基础设施；
     services → services / integrations / 基础设施 / motion；
     integrations 只能依赖 integrations 与基础设施；
     motion 只能依赖 motion 与基础设施。

用法：python scripts/check_imports.py
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "core")

SKIP_DIRS = {".venv", "__pycache__", "static"}
NON_PACKAGE_DIRS = {"tests"}
INFRA = {"config", "db", "llm_provider", "embedder", "vector_store",
         "qdrant_manager", "metrics", "main", "backup_data"}
LAYER_ALLOWED = {
    # 入口（main.py / backup_data.py）负责把各层装配起来，允许依赖所有层
    "entry": {"services", "integrations", "motion", "routers", "infra"},
    "routers": {"services", "integrations", "motion", "infra"},
    "services": {"services", "integrations", "motion", "infra"},
    "integrations": {"integrations", "infra"},
    "motion": {"motion", "infra"},
    "infra": {"infra"},
}
ENTRY_MODULES = {"main", "backup_data"}


def top_modules():
    return {f[:-3] for f in os.listdir(CORE)
            if f.endswith(".py") and f != "__init__.py"}


def packages():
    out = set()
    for d in os.listdir(CORE):
        p = os.path.join(CORE, d)
        if os.path.isdir(p) and d not in SKIP_DIRS and d not in NON_PACKAGE_DIRS \
                and not d.startswith("."):
            if any(f.endswith(".py") for f in os.listdir(p)):
                out.add(d)
    return out


TOP = top_modules()
PKGS = packages()


def exists(dotted: str) -> bool:
    path = os.path.join(CORE, *dotted.split("."))
    return os.path.isfile(path + ".py") or os.path.isdir(path)


def init_exports(pkg: str) -> set[str]:
    path = os.path.join(CORE, pkg, "__init__.py")
    if not os.path.isfile(path):
        return set()
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def layer_of(rel_dir: str) -> str:
    if rel_dir == "":
        return "infra"
    return rel_dir.split(os.sep)[0].split("/")[0]


def target_layer(dotted: str) -> str | None:
    first = dotted.split(".")[0]
    if first in PKGS:
        return first
    if first in TOP:
        return "infra"
    return None  # 外部库


def main() -> int:
    errors: list[str] = []
    checked = 0
    for root, dirs, files in os.walk(CORE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, CORE)
            rel_dir = os.path.dirname(rel)
            if rel_dir == "" and name[:-3] in ENTRY_MODULES:
                layer = "entry"
            else:
                layer = layer_of(rel_dir)
            with open(path, encoding="utf-8") as f:
                try:
                    tree = ast.parse(f.read())
                except SyntaxError as e:
                    errors.append(f"{rel}: 语法错误 {e}")
                    continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level > 0:
                    errors.append(f"{rel}:{node.lineno} 相对导入 "
                                  f"(level={node.level} module={node.module})")
                    continue
                targets = []
                if isinstance(node, ast.Import):
                    targets = [(a.name, None) for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    targets = [(mod, a.name) for a in node.names]
                for mod, attr in targets:
                    if not mod:
                        continue
                    tl = target_layer(mod)
                    if tl is None:
                        continue  # 外部库
                    checked += 1
                    if not exists(mod):
                        errors.append(f"{rel}:{node.lineno} 悬空导入 {mod}")
                        continue
                    if attr and os.path.isdir(os.path.join(CORE, *mod.split("."))):
                        if not exists(f"{mod}.{attr}") and \
                                attr not in init_exports(mod):
                            errors.append(
                                f"{rel}:{node.lineno} {mod} 里没有子模块/导出 {attr}")
                    allowed = LAYER_ALLOWED.get(layer)
                    if allowed and tl not in allowed:
                        errors.append(
                            f"{rel}:{node.lineno} 分层越界：{layer} -> {tl} ({mod})")

    if errors:
        print(f"导入检查失败（{len(errors)} 处）：")
        for e in errors:
            print("  -", e)
        return 1
    print(f"导入检查通过：{checked} 条内部导入全部可解析，无相对导入，无分层越界。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
