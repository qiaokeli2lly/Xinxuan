"""模型“户口本”探测器：读取画师模型真实支持的参数清单。

链路：
    .model3.json 的 FileReferences.DisplayInfo
        → 同目录下的 .cdi3.json
        → Parameters[] 里的 Id / Name
"""

from __future__ import annotations

import json
from pathlib import Path


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"JSON 顶层不是对象: {path}")
    return data


def extract_model_parameters(model_path: str) -> dict:
    """返回 {参数ID: 参数中文名}，例如 {"Param140": "脸红", "ParamAngleX": "头部左右"}。

    读取失败的原因（缺 DisplayInfo / cdi3 不存在 / JSON 损坏）都会抛出异常，
    由调用方决定是跳过还是中断，避免静默吞掉画师资源问题。
    """
    model = Path(model_path).expanduser().resolve()
    if not model.is_file():
        raise FileNotFoundError(f"模型文件不存在: {model}")
    if not model.name.endswith(".model3.json"):
        raise ValueError(f"不是 .model3.json: {model.name}")

    model3 = _read_json(model)
    file_refs = model3.get("FileReferences") or {}
    display_info = str(file_refs.get("DisplayInfo") or "").strip()
    if not display_info:
        raise ValueError(f"{model.name} 缺少 FileReferences.DisplayInfo")

    cdi_path = (model.parent / display_info).resolve()
    if not cdi_path.is_file():
        raise FileNotFoundError(f"{model.name} 指向的参数文件不存在: {cdi_path}")

    cdi = _read_json(cdi_path)
    parameters: dict[str, str] = {}
    for item in cdi.get("Parameters") or []:
        if not isinstance(item, dict):
            continue
        param_id = str(item.get("Id") or "").strip()
        if not param_id:
            continue
        parameters[param_id] = str(item.get("Name") or "").strip() or param_id
    return parameters


def find_display_info(model_path: str) -> str:
    """返回模型声明的 .cdi3.json 绝对路径（体检报告用）。"""
    model = Path(model_path).expanduser().resolve()
    file_refs = (_read_json(model).get("FileReferences") or {})
    display_info = str(file_refs.get("DisplayInfo") or "").strip()
    if not display_info:
        raise ValueError(f"{model.name} 缺少 FileReferences.DisplayInfo")
    return str((model.parent / display_info).resolve())
