"""在 Blender 4.5 + MMD Tools + VRM Add-on 中检查 PMX 模型。

用法（PowerShell）：
  & "E:\\3DAPP\\blender-4.5\\blender.exe" --background --python `
    "D:\\Xinxuan\\xinxuan\\tools\\pmx_to_vrm\\inspect_pmx.py" -- `
    --pmx "X:\\model.pmx" --report "X:\\report.json" --save-blend "X:\\model.blend"

只读取/导入模型并在临时 blend 中尝试自动映射，不修改原始 PMX。
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path


def _enable_extensions() -> dict:
    import addon_utils

    result = {}
    for module_name in (
        "bl_ext.user_default.mmd_tools",
        "bl_ext.user_default.vrm",
    ):
        try:
            module = addon_utils.enable(module_name, default_set=True, persistent=True)
            result[module_name] = "enabled" if module else "enable_returned_none"
        except Exception as exc:  # noqa: BLE001 - 报告给调用方
            result[module_name] = f"error: {exc}"
    return result


def _clear_scene() -> None:
    import bpy

    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for collection in (
        bpy.data.meshes,
        bpy.data.armatures,
        bpy.data.materials,
        bpy.data.images,
        bpy.data.curves,
    ):
        for block in list(collection):
            if block.users == 0:
                collection.remove(block)


def _shape_keys(obj) -> list[str]:
    data = getattr(obj, "data", None)
    keys = getattr(data, "shape_keys", None)
    if not keys or not getattr(keys, "key_blocks", None):
        return []
    return [block.name for block in keys.key_blocks]


def _image_info(material) -> list[dict]:
    images = []
    try:
        node_tree = material.node_tree
        if not node_tree:
            return images
        for node in node_tree.nodes:
            image = getattr(node, "image", None)
            if image is None:
                continue
            images.append(
                {
                    "name": image.name,
                    "filepath": image.filepath,
                    "size": list(image.size),
                }
            )
    except Exception:  # noqa: BLE001
        pass
    return images


def _mmd_morphs(obj) -> dict:
    root = getattr(obj, "mmd_root", None)
    if root is None:
        return {}
    output: dict = {"collection_properties": []}
    try:
        property_names = list(root.bl_rna.properties.keys())
        output["properties"] = [
            name for name in property_names if "morph" in name.lower()
        ]
    except Exception:  # noqa: BLE001
        pass

    # 不同版本 mmd_tools 的集合名略有差异，直接枚举所有集合属性。
    for prop in getattr(getattr(root, "bl_rna", None), "properties", []):
        if getattr(prop, "type", "") != "COLLECTION":
            continue
        group_name = prop.identifier
        try:
            group = getattr(root, group_name)
            names = [getattr(item, "name", str(item)) for item in group]
            if group_name == "group_morphs":
                details = []
                for item in group:
                    elements = []
                    for element in getattr(item, "data", []) or []:
                        elements.append(
                            {
                                "name": getattr(element, "name", ""),
                                "morph_type": str(getattr(element, "morph_type", "")),
                                "factor": float(getattr(element, "factor", 0.0)),
                            }
                        )
                    details.append(
                        {
                            "name": item.name,
                            "name_en": getattr(item, "name_e", ""),
                            "category": str(getattr(item, "category", "")),
                            "elements": elements,
                        }
                    )
                output["group_morph_details"] = details
        except Exception:  # noqa: BLE001
            continue
        if names:
            output[group_name] = names
            output["collection_properties"].append(group_name)
    return output


def _world_bbox(obj) -> dict | None:
    try:
        import mathutils

        corners = [obj.matrix_world @ mathutils.Vector(corner) for corner in obj.bound_box]
        mins = [min(v[i] for v in corners) for i in range(3)]
        maxs = [max(v[i] for v in corners) for i in range(3)]
        return {
            "min": [round(v, 4) for v in mins],
            "max": [round(v, 4) for v in maxs],
            "size": [round(maxs[i] - mins[i], 4) for i in range(3)],
        }
    except Exception:  # noqa: BLE001
        return None


def _vrm1_report(armature) -> dict:
    import bpy

    report: dict = {"spec_version": None, "human_bones": {}, "expressions": [], "spring": {}}
    try:
        ext = armature.data.vrm_addon_extension
        report["spec_version"] = getattr(ext, "spec_version", None)
        if report["spec_version"] != "1.0":
            ext.spec_version = "1.0"
            report["spec_version"] = ext.spec_version

        bpy.ops.object.select_all(action="DESELECT")
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature

        humanoid = ext.vrm1.humanoid
        assign_result = bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically(
            armature_object_name=armature.name
        )
        report["auto_humanoid_result"] = str(assign_result)

        bone_map = {}
        mapping = humanoid.human_bones.human_bone_name_to_human_bone()
        for vrm_name, bone_group in mapping.items():
            node = getattr(bone_group, "node", None)
            bone_name = getattr(node, "bone_name", "") if node else ""
            if bone_name:
                bone_map[str(vrm_name)] = bone_name
        report["human_bones"] = bone_map

        expr_result = bpy.ops.vrm.assign_vrm1_expressions_automatically(
            armature_object_name=armature.name
        )
        report["auto_expression_result"] = str(expr_result)
        expressions = ext.vrm1.expressions
        expr_dict = expressions.all_name_to_expression_dict()
        for name, expression in expr_dict.items():
            binds = []
            for bind in getattr(expression, "morph_target_binds", []) or []:
                binds.append(
                    {
                        "mesh": getattr(getattr(bind, "node", None), "mesh_object_name", ""),
                        "index": getattr(bind, "index", ""),
                        "weight": getattr(bind, "weight", None),
                    }
                )
            report["expressions"].append(
                {"name": name, "morph_binds": len(binds), "sample": binds[:5]}
            )

        spring_result = bpy.ops.vrm.assign_spring_bone1_automatically(
            armature_object_name=armature.name
        )
        report["auto_spring_result"] = str(spring_result)
        spring = ext.spring_bone1
        report["spring"] = {
            "joints": len(getattr(spring, "springs", []) or []),
            "colliders": len(getattr(spring, "colliders", []) or []),
        }
    except Exception as exc:  # noqa: BLE001
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc(limit=8)
    return report


def inspect(pmx_path: Path, save_blend: Path | None) -> dict:
    import bpy

    report: dict = {
        "pmx": str(pmx_path),
        "exists": pmx_path.exists(),
        "extensions": _enable_extensions(),
    }
    if not pmx_path.exists():
        raise FileNotFoundError(pmx_path)

    _clear_scene()
    import_result = bpy.ops.mmd_tools.import_model(
        filepath=str(pmx_path),
        scale=0.08,
        types={"MESH", "ARMATURE", "PHYSICS", "DISPLAY", "MORPHS"},
        clean_model=True,
        fix_bone_order=True,
        rename_bones=True,
    )
    bpy.context.view_layer.update()
    report["import_result"] = str(import_result)

    objects = []
    armatures = []
    for obj in bpy.data.objects:
        item = {
            "name": obj.name,
            "type": obj.type,
            "mmd_type": getattr(obj, "mmd_type", ""),
            "dimensions": [round(float(v), 4) for v in obj.dimensions],
            "bbox": _world_bbox(obj),
        }
        if obj.type == "MESH":
            item.update(
                {
                    "vertices": len(obj.data.vertices),
                    "polygons": len(obj.data.polygons),
                    "materials": [m.name if m else "" for m in obj.data.materials],
                    "shape_keys": _shape_keys(obj),
                    "images": [
                        image
                        for material in obj.data.materials
                        if material
                        for image in _image_info(material)
                    ],
                }
            )
        mmd_info = _mmd_morphs(obj)
        if mmd_info:
            item["mmd_root"] = mmd_info
        if obj.type == "ARMATURE":
            armatures.append(obj)
            item.update(
                {
                    "bones": len(obj.data.bones),
                    "bone_names": [bone.name for bone in obj.data.bones],
                }
            )
        objects.append(item)

    report["object_count"] = len(objects)
    report["objects"] = objects
    report["armature_count"] = len(armatures)

    rigid_count = sum(1 for obj in bpy.data.objects if getattr(obj, "mmd_type", "") == "RIGID_BODY")
    joint_count = sum(1 for obj in bpy.data.objects if getattr(obj, "mmd_type", "") == "JOINT")
    report["mmd_physics"] = {"rigid_bodies": rigid_count, "joints": joint_count}

    if armatures:
        # MMD 模型通常只有一个骨架；若有多个，优先骨骼最多者。
        armature = max(armatures, key=lambda o: len(o.data.bones))
        report["selected_armature"] = armature.name
        report["vrm1"] = _vrm1_report(armature)

    if save_blend:
        save_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(save_blend))
        report["saved_blend"] = str(save_blend)

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pmx", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--save-blend")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])

    pmx_path = Path(args.pmx).resolve()
    report_path = Path(args.report).resolve()
    save_blend = Path(args.save_blend).resolve() if args.save_blend else None
    report_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        report = inspect(pmx_path, save_blend)
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report = {
            "ok": False,
            "pmx": str(pmx_path),
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }

    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"[pmx-inspect] ok={report.get('ok')} report={report_path}")
    if not report.get("ok"):
        print(report.get("traceback", report.get("error")))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
