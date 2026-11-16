"""扫描 assets/live2d/ 下的 .model3.json，生成 models_config.json。

用法（在 shell 目录下）：
    python .\tools\scan_live2d.py
或直接运行：
    python -c "import pathlib,json; ..." (见下方 main 函数)
"""

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent / "assets" / "live2d"


def scan() -> list[dict]:
    models = []
    for json_path in sorted(ROOT.rglob("*.model3.json")):
        try:
            rel = json_path.relative_to(ROOT).as_posix()
        except ValueError:
            continue
        # name 取相对路径的第一段（最外层文件夹），长离/长离带水印/长离.model3.json → name=长离
        top_folder = rel.split("/", 1)[0]
        models.append({"name": top_folder, "path": rel})
    return models


def main() -> None:
    models = scan()
    active = "薇薇安/薇薇安.model3.json" if any(
        m["path"] == "薇薇安/薇薇安.model3.json" for m in models
    ) else (models[0]["path"] if models else "")
    config = {"active_model": active, "models": models}
    out = ROOT / "models_config.json"
    out.write_text(json.dumps(config, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"写入 {out}（共 {len(models)} 个模型）")
    for m in models:
        print(f"  - {m['name']}: {m['path']}")


if __name__ == "__main__":
    main()
