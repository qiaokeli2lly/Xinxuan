"""把标准 MMD PMX 模型转换为玄宝可用的 VRM 1.0（本机个人使用）。

设计要点：
- MMD 组 morph（あ/い/う/え/お/眨眼/情绪）不是普通 mesh shape key，VRM 导出器
  不能直接识别；本脚本按 group_morphs 的 factor 把它们烘焙成 vrm_* shape key，
  再绑定到 VRM1 表情预设。
- Humanoid / SpringBone 优先使用 VRM Add-on 自带自动识别。
- 不复制、不分发原模型；输出路径由调用方指定。

示例：
  & "E:\\3DAPP\\blender-4.5\\blender.exe" --background --python `
    "D:\\Xinxuan\\xinxuan\\tools\\pmx_to_vrm\\convert_pmx_to_vrm.py" -- `
    --pmx "X:\\model.pmx" --output "X:\\model.vrm" `
    --save-blend "X:\\model.blend" --report "X:\\convert.json"
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

BAKED_PREFIX = "vrm_baked_"

# VRM1 预设 -> 一个或多个 MMD 组 morph。多个组会按权重叠加烘焙。
EXPRESSION_SOURCES: dict[str, list[tuple[str, float]]] = {
    "aa": [("あ", 1.0)],
    "ih": [("い", 1.0)],
    "ou": [("う", 1.0)],
    "ee": [("え", 1.0)],
    "oh": [("お", 1.0)],
    "blink": [("まばたき", 1.0)],
    "blinkLeft": [("ウィンク", 1.0)],
    "blinkRight": [("ウィンク右", 1.0)],
    "happy": [("笑い", 1.0), ("にっこり", 1.0)],
    "relaxed": [("にっこり", 0.8)],
    "angry": [("怒り", 1.0)],
    "sad": [("! 切ない", 1.0), ("口角下げ", 0.8)],
    "surprised": [("! あせり", 0.8), ("[M] Surprised", 1.0), ("[B] Surprised", 0.8)],
}

HELPER_MMD_TYPES = {
    "RIGID_BODY",
    "JOINT",
    "RIGID_GRP_OBJ",
    "JOINT_GRP_OBJ",
}


def enable_extensions() -> dict:
    import addon_utils

    result = {}
    for module_name in (
        "bl_ext.user_default.mmd_tools",
        "bl_ext.user_default.vrm",
    ):
        try:
            module = addon_utils.enable(module_name, default_set=True, persistent=True)
            result[module_name] = "enabled" if module else "none"
        except Exception as exc:  # noqa: BLE001
            result[module_name] = f"error: {exc}"
    return result


def clear_scene() -> None:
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


def find_root():
    import bpy

    roots = [
        obj
        for obj in bpy.data.objects
        if getattr(obj, "mmd_root", None) is not None
        and len(getattr(obj.mmd_root, "group_morphs", []) or []) > 0
    ]
    if roots:
        return roots[0]
    return next(
        (obj for obj in bpy.data.objects if getattr(obj, "mmd_type", "") == "ROOT"),
        None,
    )


def find_armature():
    import bpy

    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    if not armatures:
        raise RuntimeError("PMX 导入后没有骨架")
    return max(armatures, key=lambda obj: len(obj.data.bones))


def collect_group_vertex_weights(root, group_name: str, factor: float,
                                 weights: dict[str, float],
                                 missing: list[str],
                                 visited: set[tuple[str, str]]) -> None:
    """递归展开 MMD group morph，只收集顶点 morph；材质/骨骼/UV morph 不进 VRM 表情。"""
    key = (group_name, f"{factor:.4f}")
    if key in visited:
        return
    visited.add(key)

    group = root.mmd_root.group_morphs.get(group_name)
    if group is None:
        missing.append(group_name)
        return

    for element in getattr(group, "data", []) or []:
        element_name = getattr(element, "name", "") or ""
        morph_type = str(getattr(element, "morph_type", ""))
        element_factor = float(getattr(element, "factor", 1.0)) * factor
        if abs(element_factor) < 1e-6:
            continue
        if morph_type == "vertex_morphs":
            weights[element_name] = weights.get(element_name, 0.0) + element_factor
        elif morph_type == "group_morphs":
            collect_group_vertex_weights(
                root, element_name, element_factor, weights, missing, visited
            )


def bake_vertex_combination(mesh, preset: str, weights: dict[str, float]) -> dict:
    """把若干 MMD 顶点 shape key 的加权差量烘焙成一个独立 shape key。"""
    import numpy as np

    shape_keys = mesh.data.shape_keys
    if shape_keys is None or not shape_keys.key_blocks:
        return {"baked": False, "reason": "no_shape_keys"}

    blocks = shape_keys.key_blocks
    basis = blocks[0]
    used = []
    missing = []

    basis_co = np.empty(len(mesh.data.vertices) * 3, dtype=np.float32)
    basis.data.foreach_get("co", basis_co)

    delta = np.zeros_like(basis_co)
    for morph_name, weight in weights.items():
        block = blocks.get(morph_name)
        if block is None:
            missing.append(morph_name)
            continue
        coords = np.empty_like(basis_co)
        block.data.foreach_get("co", coords)
        delta += float(weight) * (coords - basis_co)
        used.append({"name": morph_name, "weight": round(float(weight), 4)})

    if not used:
        return {"baked": False, "missing": missing, "reason": "no_used_vertex_morph"}

    baked_name = f"{BAKED_PREFIX}{preset}"
    old = blocks.get(baked_name)
    if old is not None:
        blocks.remove(old)

    baked = mesh.shape_key_add(name=baked_name, from_mix=False)
    baked.data.foreach_set("co", basis_co + delta)
    try:
        baked.slider_min = 0.0
        baked.slider_max = 1.0
    except Exception:  # noqa: BLE001
        pass

    return {
        "baked": True,
        "shape_key": baked_name,
        "used": used,
        "missing": missing,
        "vertices": len(mesh.data.vertices),
    }


def assign_expression(armature, preset: str, mesh_name: str, shape_key_name: str) -> None:
    import bpy

    expressions = armature.data.vrm_addon_extension.vrm1.expressions
    expression = expressions.preset.name_to_expression_dict().get(preset)
    if expression is None:
        raise RuntimeError(f"VRM 表情预设不存在: {preset}")

    # 烘焙形态是该预设的完整替代组合；清掉自动识别或上次执行留下的 morph 绑定，
    # 避免同一个 VRM 表情同时驱动原始整脸 morph 和烘焙 morph，造成权重叠加。
    for index in range(len(expression.morph_target_binds) - 1, -1, -1):
        expression.morph_target_binds.remove(index)

    bind = expression.morph_target_binds.add()
    bind.node.mesh_object_name = mesh_name
    bind.index = shape_key_name
    bind.weight = 1.0


def collect_vrm_bound_shape_names(armature, mesh_name: str) -> set[str]:
    """收集 VRM1 表情/视线当前引用的 shape key 名。

    自动识别会直接绑定标准 MMD morph（例如 あ/まばたき/笑い/上）。裁剪未使用
    morph 前必须保留这些引用，不能只保留脚本自己烘焙的 vrm_baked_*。
    """
    import bpy

    names: set[str] = set()
    try:
        expressions = armature.data.vrm_addon_extension.vrm1.expressions
        expr_dict = expressions.all_name_to_expression_dict()
    except Exception:  # noqa: BLE001
        return names

    for expression in expr_dict.values():
        for bind in getattr(expression, "morph_target_binds", []) or []:
            node = getattr(bind, "node", None)
            bound_mesh = getattr(node, "mesh_object_name", "") if node else ""
            if bound_mesh and bound_mesh != mesh_name:
                continue
            index = str(getattr(bind, "index", "") or "")
            if index:
                names.add(index)
    return names


def has_any_group_source(root) -> bool:
    groups = getattr(getattr(root, "mmd_root", None), "group_morphs", None)
    if groups is None:
        return False
    for sources in EXPRESSION_SOURCES.values():
        for group_name, _factor in sources:
            if groups.get(group_name) is not None:
                return True
    return False


def prune_unused_shape_keys(mesh_obj, keep_names: set[str]) -> dict:
    """删除未绑定到 VRM 表情的 MMD 原始 shape key，避免 GLB 体积爆炸。

    烘焙出的 vrm_baked_* 已经是独立坐标数据，删除源 key 不影响它们。
    Blender 删除 shape key 必须用 Object.shape_key_remove，不能直接删集合元素。
    """
    shape_keys = mesh_obj.data.shape_keys
    if shape_keys is None:
        return {"removed": 0, "kept": []}

    blocks = shape_keys.key_blocks
    kept = []
    removed = 0
    errors = []
    for block in list(blocks):
        if block.name == "Basis" or block.name in keep_names:
            kept.append(block.name)
            continue
        try:
            mesh_obj.shape_key_remove(block)
            removed += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{block.name}: {exc}")
    return {"removed": removed, "kept": kept, "errors": errors[:5]}


def configure_meta(armature, model_name: str, author_note: str, license_note: str) -> None:
    meta = armature.data.vrm_addon_extension.vrm1.meta
    meta.vrm_name = model_name
    meta.version = "1.0.0-local"
    if not meta.authors:
        meta.authors.add()
    meta.authors[0].value = author_note
    meta.copyright_information = license_note
    meta.third_party_licenses = license_note
    try:
        meta.avatar_permission = "onlySeparatelyLicensedPerson"
        meta.commercial_usage = "personalNonProfit"
        meta.credit_notation = "required"
        meta.allow_redistribution = False
        # 源 readme 未明确授予修改/再分发权；元数据采用最保守标记，产物仅本机自用。
        meta.modification = "prohibited"
    except Exception:  # noqa: BLE001
        pass


HUMANOID_POSE_PROPERTIES = {
    "auto": "POSE_AUTO_POSE",
    "rest": "POSE_REST_POSITION_POSE",
    "current": "POSE_CURRENT_POSE",
}


def apply_humanoid_pose(armature, humanoid, pose_mode: str, report: dict) -> None:
    """选择 VRM 导出时使用的 Humanoid 姿势。

    auto 适合标准 T-pose 网格；部分 MMD 模型的宽袖/飘带是独立骨，自动 T-pose
    只旋转 Humanoid 骨时会造成服饰与手臂分离，这些模型应保留源 Rest/Current。
    """
    property_name = HUMANOID_POSE_PROPERTIES.get(pose_mode, "POSE_AUTO_POSE")
    pose_property = getattr(humanoid, property_name, None)
    if pose_property is not None:
        humanoid.pose = pose_property.identifier
        report["requested"] = pose_mode
        report["vrmPose"] = humanoid.pose
    else:
        humanoid.pose = humanoid.POSE_AUTO_POSE.identifier
        report["requested"] = pose_mode
        report["vrmPose"] = humanoid.pose
        report["poseFallback"] = f"{property_name} unavailable"

    if pose_mode == "rest":
        armature.data.pose_position = "REST"
    else:
        armature.data.pose_position = "POSE"
    bpy_context_update()
    report["posePosition"] = armature.data.pose_position


def bpy_context_update() -> None:
    import bpy

    bpy.context.view_layer.update()


def convert(pmx: Path, output: Path, save_blend: Path | None,
            model_name: str, author_note: str, license_note: str,
            humanoid_pose: str = "auto") -> dict:
    import bpy

    report: dict = {
        "pmx": str(pmx),
        "output": str(output),
        "extensions": enable_extensions(),
    }
    clear_scene()

    import_result = bpy.ops.mmd_tools.import_model(
        filepath=str(pmx),
        scale=0.08,
        types={"MESH", "ARMATURE", "PHYSICS", "DISPLAY", "MORPHS"},
        clean_model=True,
        fix_bone_order=True,
        rename_bones=True,
    )
    bpy.context.view_layer.update()
    report["import_result"] = str(import_result)

    root = find_root()
    armature = find_armature()
    report["armature"] = armature.name
    report["bone_count"] = len(armature.data.bones)

    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature

    ext = armature.data.vrm_addon_extension
    ext.spec_version = "1.0"
    pose_report: dict = {}
    apply_humanoid_pose(armature, ext.vrm1.humanoid, humanoid_pose, pose_report)

    human_result = bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically(
        armature_object_name=armature.name
    )
    expr_result = bpy.ops.vrm.assign_vrm1_expressions_automatically(
        armature_object_name=armature.name
    )
    spring_result = bpy.ops.vrm.assign_spring_bone1_automatically(
        armature_object_name=armature.name
    )
    # 自动映射/弹簧骨操作可能切换姿势上下文，导出前再次锁定目标姿势。
    apply_humanoid_pose(armature, ext.vrm1.humanoid, humanoid_pose, pose_report)

    human_map = ext.vrm1.humanoid.human_bones.human_bone_name_to_human_bone()
    assigned_human = {
        str(name): getattr(getattr(group, "node", None), "bone_name", "")
        for name, group in human_map.items()
        if getattr(getattr(group, "node", None), "bone_name", "")
    }
    report["humanoid"] = {
        "result": str(human_result),
        "assigned": len(assigned_human),
        **pose_report,
        "runtimeBasePosePreset": "zero_arm_for_source_pose" if humanoid_pose in {"rest", "current"} else "default_t_pose_compensation",
    }

    # 选择真正的角色网格（排除 MMD 刚体/关节可视化辅助物）。
    real_meshes = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and str(getattr(obj, "mmd_type", "")) not in HELPER_MMD_TYPES
        and len(obj.data.vertices) > 0
    ]
    if not real_meshes:
        raise RuntimeError("没有可导出的角色网格")

    # 表情烘焙到“带 shape key 且顶点最多”的网格；长风只有一个主网格。
    face_mesh = max(
        (obj for obj in real_meshes if obj.data.shape_keys),
        key=lambda obj: len(obj.data.vertices),
        default=max(real_meshes, key=lambda obj: len(obj.data.vertices)),
    )
    report["face_mesh"] = face_mesh.name
    report["mesh_count"] = len(real_meshes)

    expression_report: dict = {}
    group_mode = root is not None and has_any_group_source(root)
    report["expression_mode"] = "baked_group_morphs" if group_mode else "vrm_auto_direct_morphs"

    if group_mode:
        for preset, sources in EXPRESSION_SOURCES.items():
            weights: dict[str, float] = {}
            missing_groups: list[str] = []
            visited: set[tuple[str, str]] = set()
            for group_name, factor in sources:
                collect_group_vertex_weights(
                    root, group_name, factor, weights, missing_groups, visited
                )

            bake_info = bake_vertex_combination(face_mesh, preset, weights)
            bake_info["missing_groups"] = sorted(set(missing_groups))
            if bake_info.get("baked"):
                assign_expression(armature, preset, face_mesh.name, bake_info["shape_key"])
                bake_info["bound"] = True
            expression_report[preset] = bake_info
    else:
        # 陈千语/优香/甘雨等模型直接提供 あ/まばたき/笑い 等 vertex morph，
        # VRM Add-on 已完成标准绑定；这里不做整脸组合，避免重复叠加。
        expression_report["mode"] = "auto"
        expression_report["note"] = (
            "No supported MMD group-morph preset was found; keep VRM automatic bindings."
        )

    report["expressions"] = expression_report

    baked_names = {
        info["shape_key"]
        for info in expression_report.values()
        if isinstance(info, dict) and info.get("baked") and info.get("shape_key")
    }

    # 裁剪前同时保护脚本烘焙形态和 VRM 自动绑定形态（含视线 morph）。
    protected_names = set(baked_names)
    protected_names |= collect_vrm_bound_shape_names(armature, face_mesh.name)
    report["protected_shape_keys"] = sorted(protected_names)

    prune_report = {}
    shape_key_count = len(face_mesh.data.shape_keys.key_blocks) if face_mesh.data.shape_keys else 0
    if shape_key_count and (baked_names or len(protected_names) >= 8):
        prune_report[face_mesh.name] = prune_unused_shape_keys(face_mesh, protected_names)
        bpy.context.view_layer.update()
    elif shape_key_count:
        prune_report[face_mesh.name] = {
            "removed": 0,
            "kept": [],
            "skipped": True,
            "reason": "protected binding count is too small; refuse to prune",
            "shapeKeyCount": shape_key_count,
            "protectedCount": len(protected_names),
        }
    report["pruned_shape_keys"] = prune_report

    report["auto_expression_result"] = str(expr_result)
    report["spring"] = {
        "result": str(spring_result),
        "springs": len(ext.spring_bone1.springs),
        "colliders": len(ext.spring_bone1.colliders),
    }

    configure_meta(armature, model_name, author_note, license_note)

    # 只导出骨架和真实网格，避免把 187 个刚体辅助立方体带进 VRM。
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    for mesh in real_meshes:
        mesh.select_set(True)
    bpy.context.view_layer.objects.active = armature

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    export_result = bpy.ops.export_scene.vrm(
        filepath=str(output),
        export_only_selections=True,
        export_invisibles=False,
        export_lights=False,
        export_gltf_animations=False,
        export_all_influences=False,
        ignore_warning=True,
    )
    report["export_result"] = str(export_result)
    report["output_bytes"] = output.stat().st_size if output.exists() else 0

    if save_blend:
        save_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(save_blend))
        report["saved_blend"] = str(save_blend)

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pmx", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--save-blend")
    parser.add_argument(
        "--humanoid-pose",
        choices=sorted(HUMANOID_POSE_PROPERTIES),
        default="auto",
        help="auto=自动 T-pose；rest=保留 PMX 建模姿势；current=保留当前姿势与约束",
    )
    parser.add_argument("--name", default="Changfeng Local")
    parser.add_argument(
        "--author-note",
        default="凉诚（改模）；ChangFeng 长风_8022（底盘）。仅本机个人使用。",
    )
    parser.add_argument(
        "--license-note",
        default=(
            "禁止商用、禁止二次配布或恶意用途；使用作品请注明原模型与改模借物。"
            "本 VRM 仅为个人本地运行格式转换，不公开分发。"
        ),
    )
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])

    pmx = Path(args.pmx).resolve()
    output = Path(args.output).resolve()
    report_path = Path(args.report).resolve()
    save_blend = Path(args.save_blend).resolve() if args.save_blend else None
    report_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        report = convert(
            pmx,
            output,
            save_blend,
            args.name,
            args.author_note,
            args.license_note,
            args.humanoid_pose,
        )
        report["ok"] = report.get("output_bytes", 0) > 1024
    except Exception as exc:  # noqa: BLE001
        report = {
            "ok": False,
            "pmx": str(pmx),
            "output": str(output),
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }

    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"[pmx-convert] ok={report.get('ok')} output={output}")
    if not report.get("ok"):
        print(report.get("traceback", report.get("error")))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
