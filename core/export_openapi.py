import json
import os

try:
    from .main import app
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from main import app

out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "..", "shell", "openapi.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(app.openapi(), f, ensure_ascii=False, indent=2)
print("已导出 shell/openapi.json")
