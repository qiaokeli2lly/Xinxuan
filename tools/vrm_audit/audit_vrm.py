#!/usr/bin/env python3
"""Read-only metadata audit for local VRM models.

The script parses the GLB JSON chunk and reports Humanoid, expression,
spring-bone, constraint and license metadata. It never modifies model files.

Examples:
    python tools/vrm_audit/audit_vrm.py
    python tools/vrm_audit/audit_vrm.py --root D:\\models --out-dir tmp/vrm-audit
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import struct
import sys
from pathlib import Path
from typing import Any

GLB_MAGIC = 0x46546C67
JSON_CHUNK_TYPE = 0x4E4F534A

REQUIRED_HUMANOID_BONES = [
    "hips",
    "spine",
    "head",
    "leftUpperArm",
    "leftLowerArm",
    "leftHand",
    "rightUpperArm",
    "rightLowerArm",
    "rightHand",
    "leftUpperLeg",
    "leftLowerLeg",
    "leftFoot",
    "rightUpperLeg",
    "rightLowerLeg",
    "rightFoot",
]


def read_glb_json(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        header = handle.read(12)
        if len(header) != 12:
            raise ValueError("文件小于 GLB 头")
        magic, version, total_length = struct.unpack("<III", header)
        if magic != GLB_MAGIC:
            raise ValueError("不是 GLB/VRM 二进制文件")
        if version not in (1, 2):
            raise ValueError(f"不支持的 GLB 版本: {version}")
        if total_length > path.stat().st_size + 16:
            raise ValueError("GLB 声明长度异常")

        chunk_header = handle.read(8)
        if len(chunk_header) != 8:
            raise ValueError("缺少 GLB JSON chunk")
        chunk_length, chunk_type = struct.unpack("<II", chunk_header)
        if chunk_type != JSON_CHUNK_TYPE:
            raise ValueError("第一个 chunk 不是 JSON")
        raw = handle.read(chunk_length)

    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("GLB JSON 根节点不是对象")
    return data


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _mapping_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return {str(key) for key in value.keys()}
    if isinstance(value, list):
        keys: set[str] = set()
        for item in value:
            if isinstance(item, dict):
                key = item.get("bone") or item.get("humanBoneName") or item.get("name")
                if key:
                    keys.add(str(key))
        return keys
    return set()


def audit_vrm0(extension: dict[str, Any]) -> dict[str, Any]:
    meta = _as_dict(extension.get("meta"))
    humanoid = _as_dict(extension.get("humanoid"))
    secondary = _as_dict(extension.get("secondaryAnimation"))
    expressions = _as_list(
        _as_dict(extension.get("blendShapeMaster")).get("blendShapeGroups")
    )
    bone_groups = _as_list(secondary.get("boneGroups"))
    collider_groups = _as_list(secondary.get("colliderGroups"))

    mapped = _mapping_keys(humanoid.get("humanBones"))
    missing = [bone for bone in REQUIRED_HUMANOID_BONES if bone not in mapped]

    return {
        "spec": "VRM-0.x",
        "title": meta.get("title"),
        "version": meta.get("version"),
        "authors": [meta["author"]] if meta.get("author") else [],
        "license": {
            "licenseName": meta.get("licenseName"),
            "commercialUsage": meta.get("commercialUsageName"),
            "sexualUsage": meta.get("sexualUsageName"),
            "violentUsage": meta.get("violentUsageName"),
            "allowedUser": meta.get("allowedUserName"),
            "otherLicenseUrl": meta.get("otherLicenseUrl"),
        },
        "humanoid": {
            "mappedCount": len(mapped),
            "mappedBones": sorted(mapped),
            "missingRequired": missing,
        },
        "expressions": {
            "count": len(expressions),
            "names": [item.get("name") for item in expressions if isinstance(item, dict)],
        },
        "springBones": {
            "boneGroups": len(bone_groups),
            "colliderGroups": len(collider_groups),
            "joints": sum(len(_as_list(group.get("bones"))) for group in bone_groups),
        },
        "constraints": {"count": None, "note": "VRM0 约束可能由 MMD/Unity 组件表达，GLB 中不一定可统计"},
    }


def audit_vrm1(
    extension: dict[str, Any],
    gltf_extensions: dict[str, Any],
    nodes: list[Any],
) -> dict[str, Any]:
    meta = _as_dict(extension.get("meta"))
    humanoid = _as_dict(extension.get("humanoid"))
    expressions = _as_dict(extension.get("expressions"))
    # VRMC_springBone is a sibling extension of VRMC_vrm in glTF.extensions.
    spring = _as_dict(gltf_extensions.get("VRMC_springBone"))

    human_bones = humanoid.get("humanBones")
    mapped = _mapping_keys(human_bones)
    missing = [bone for bone in REQUIRED_HUMANOID_BONES if bone not in mapped]

    preset = _as_dict(expressions.get("preset"))
    custom = _as_dict(expressions.get("custom"))
    spring_count = sum(len(_as_list(item.get("joints"))) for item in _as_list(spring.get("springs")))
    collider_count = len(_as_list(spring.get("colliders")))

    constraint_count = 0
    constraint_types: dict[str, int] = {}
    for node in nodes:
        node_ext = _as_dict(_as_dict(node).get("extensions"))
        constraint = node_ext.get("VRMC_node_constraint")
        if isinstance(constraint, dict) and constraint.get("constraint"):
            constraint_count += 1
            constraint_data = _as_dict(constraint.get("constraint"))
            kind = str(constraint_data.get("type") or "unknown")
            constraint_types[kind] = constraint_types.get(kind, 0) + 1

    authors = meta.get("authors")
    if not isinstance(authors, list):
        authors = []

    return {
        "spec": "VRM-1.0",
        "title": meta.get("name"),
        "version": meta.get("version"),
        "authors": authors,
        "license": {
            "licenseUrl": meta.get("licenseUrl"),
            "avatarPermission": meta.get("avatarPermission"),
            "commercialUsage": meta.get("commercialUsage"),
            "creditNotation": meta.get("creditNotation"),
            "allowRedistribution": meta.get("allowRedistribution"),
            "allowModification": meta.get("allowModification"),
            "allowExcessivelyViolentUsage": meta.get("allowExcessivelyViolentUsage"),
            "allowExcessivelySexualUsage": meta.get("allowExcessivelySexualUsage"),
        },
        "humanoid": {
            "mappedCount": len(mapped),
            "mappedBones": sorted(mapped),
            "missingRequired": missing,
        },
        "expressions": {
            "presetCount": len(preset),
            "customCount": len(custom),
            "names": sorted([*preset.keys(), *custom.keys()]),
        },
        "springBones": {
            "springs": len(_as_list(spring.get("springs"))),
            "joints": spring_count,
            "colliders": collider_count,
        },
        "constraints": {
            "count": constraint_count,
            "types": constraint_types,
        },
    }


def read_sidecar(path: Path) -> dict[str, Any] | None:
    sidecar = path.with_suffix(".json")
    if not sidecar.is_file():
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"rawType": type(data).__name__}
    except Exception as exc:  # noqa: BLE001 - audit must continue with broken sidecar.
        return {"parseError": str(exc)}


def audit_model(path: Path, root: Path) -> dict[str, Any]:
    stat = path.stat()
    report: dict[str, Any] = {
        "file": path.name,
        "relativePath": str(path.relative_to(root)),
        "sizeMB": round(stat.st_size / 1048576, 2),
        "modifiedAt": dt.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "sidecar": read_sidecar(path),
    }

    try:
        gltf = read_glb_json(path)
        asset = _as_dict(gltf.get("asset"))
        extensions = _as_dict(gltf.get("extensions"))
        nodes = _as_list(gltf.get("nodes"))
        skins = _as_list(gltf.get("skins"))
        meshes = _as_list(gltf.get("meshes"))

        report["generator"] = asset.get("generator")
        report["gltfVersion"] = asset.get("version")
        report["counts"] = {
            "nodes": len(nodes),
            "meshes": len(meshes),
            "skins": len(skins),
            "animations": len(_as_list(gltf.get("animations"))),
            "materials": len(_as_list(gltf.get("materials"))),
        }

        if "VRMC_vrm" in extensions:
            report.update(
                audit_vrm1(_as_dict(extensions.get("VRMC_vrm")), extensions, nodes)
            )
        elif "VRM" in extensions:
            report.update(audit_vrm0(_as_dict(extensions.get("VRM"))))
        else:
            report["spec"] = "unknown"
            report["error"] = "未找到 VRM 扩展"

        sidecar = report.get("sidecar") or {}
        source_text = " ".join(
            str(sidecar.get(key, ""))
            for key in (
                "source",
                "sourceTool",
                "converter",
                "credit",
                "note",
                "preset",
                "displayName",
            )
        ).lower()
        relative_lower = report["relativePath"].lower()
        generator_lower = str(report.get("generator", "")).lower()
        converted_by_profile = (
            "本地转换" in source_text
            or "pmx" in source_text
            or "pmx" in relative_lower
            or "转换模型" in source_text
        )
        if converted_by_profile or "_needs-fix" in relative_lower:
            report["sourceHint"] = "pmx-converted-or-needs-fix"
        elif "vroid studio" in generator_lower:
            report["sourceHint"] = "vroid-generated"
        elif "vrm add-on for blender" in generator_lower:
            report["sourceHint"] = "blender-exported-derived-or-converted"
        else:
            report["sourceHint"] = "unknown"

        humanoid = report.get("humanoid") or {}
        report["auditOk"] = (
            report.get("spec") in ("VRM-0.x", "VRM-1.0")
            and not humanoid.get("missingRequired")
        )
    except Exception as exc:  # noqa: BLE001 - report per-file failure and continue batch.
        report["auditOk"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"

    return report


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# VRM 只读审计报告",
        "",
        f"- 生成时间：{report['generatedAt']}",
        f"- 根目录：`{report['root']}`",
        f"- 模型数：{report['count']}",
        "",
        "| 文件 | 来源提示 | 规格 | 生成器 | 骨骼 | 缺骨 | 表情 | 弹簧关节 | 约束 | MB | 结果 |",
        "| --- | --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in report["models"]:
        humanoid = _as_dict(item.get("humanoid"))
        expressions = _as_dict(item.get("expressions"))
        springs = _as_dict(item.get("springBones"))
        constraints = _as_dict(item.get("constraints"))
        missing = ",".join(humanoid.get("missingRequired") or []) or "-"
        expr_count = expressions.get("count")
        if expr_count is None:
            expr_count = (expressions.get("presetCount") or 0) + (expressions.get("customCount") or 0)
        lines.append(
            "| {file} | {source} | {spec} | {generator} | {bones} | {missing} | {expr} | {springs} | {constraints} | {size} | {ok} |".format(
                file=item.get("relativePath", item.get("file")),
                source=item.get("sourceHint", "-"),
                spec=item.get("spec", "-"),
                generator=str(item.get("generator") or "-").replace("|", "\\|"),
                bones=humanoid.get("mappedCount", "-"),
                missing=missing,
                expr=expr_count,
                springs=springs.get("joints", springs.get("boneGroups", "-")),
                constraints=constraints.get("count", "-"),
                size=item.get("sizeMB", "-"),
                ok="OK" if item.get("auditOk") else "CHECK",
            )
        )
        if item.get("error"):
            lines.append(f"| ↳ 错误 | {item['error']} | | | | | | | | | |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    default_root = Path.home() / "AppData" / "Roaming" / "xinxuan-pet-char" / "models"
    parser = argparse.ArgumentParser(description="只读审计本地 VRM 模型")
    parser.add_argument("--root", type=Path, default=default_root, help="模型目录，递归扫描")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("tmp") / "vrm-audit",
        help="JSON/Markdown 报告输出目录",
    )
    args = parser.parse_args()

    root = args.root.resolve()
    if not root.is_dir():
        print(f"模型目录不存在: {root}", file=sys.stderr)
        return 2

    files = sorted(path for path in root.rglob("*") if path.suffix.lower() in {".vrm", ".glb"})
    models = [audit_model(path, root) for path in files]
    report = {
        "generatedAt": dt.datetime.now().isoformat(timespec="seconds"),
        "root": str(root),
        "count": len(models),
        "summary": {
            "ok": sum(1 for item in models if item.get("auditOk")),
            "needsCheck": sum(1 for item in models if not item.get("auditOk")),
            "bySourceHint": {},
            "bySpec": {},
        },
        "models": models,
    }
    for item in models:
        source = item.get("sourceHint", "unknown")
        spec = item.get("spec", "unknown")
        report["summary"]["bySourceHint"][source] = report["summary"]["bySourceHint"].get(source, 0) + 1
        report["summary"]["bySpec"][spec] = report["summary"]["bySpec"].get(spec, 0) + 1

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "vrm-audit.json"
    md_path = out_dir / "vrm-audit.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")

    print(f"审计完成: {len(models)} 个模型")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")
    for item in models:
        status = "OK" if item.get("auditOk") else "CHECK"
        print(f"[{status}] {item.get('relativePath')} ({item.get('sourceHint')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
