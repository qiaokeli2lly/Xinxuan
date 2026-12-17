"""对照诊断 PMX -> VRM 的姿势/约束变形。

在 Blender 中对同一个 PMX 分别渲染：
- current：MMD 导入后的当前姿势与约束；
- rest：直接使用骨架 Rest Pose；
- auto：VRM Add-on 自动估计 T-pose；
- auto_muted：先静音全部 Pose Constraint，再执行自动 T-pose；
- rest_muted：静音约束后切到 Rest Pose。

脚本只读取源 PMX，并在输出目录写 PNG/JSON，不修改原始模型。

示例：
  & "E:\\3DAPP\\blender-4.5\\blender.exe" --background --python `
    "D:\\Xinxuan\\xinxuan\\tools\\pmx_to_vrm\\diagnose_pmx_rig.py" -- `
    --pmx "X:\\model.pmx" --out-dir "D:\\tmp\\rig-diag\\ruanmei" `
    --label ruanmei
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import convert_pmx_to_vrm as converter  # noqa: E402

HELPER_MMD_TYPES = converter.HELPER_MMD_TYPES
HUMAN_ARM_BONES = {
    "leftUpperArm",
    "leftLowerArm",
    "leftHand",
    "rightUpperArm",
    "rightLowerArm",
    "rightHand",
}


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return str(value)


def _find_real_meshes():
    import bpy

    return [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and str(getattr(obj, "mmd_type", "")) not in HELPER_MMD_TYPES
        and len(obj.data.vertices) > 0
    ]


def _world_bbox(objects):
    import mathutils

    corners = []
    for obj in objects:
        for corner in obj.bound_box:
            corners.append(obj.matrix_world @ mathutils.Vector(corner))
    if not corners:
        center = mathutils.Vector((0, 0.8, 0))
        return center, 1.8

    mins = mathutils.Vector((
        min(v.x for v in corners),
        min(v.y for v in corners),
        min(v.z for v in corners),
    ))
    maxs = mathutils.Vector((
        max(v.x for v in corners),
        max(v.y for v in corners),
        max(v.z for v in corners),
    ))
    center = (mins + maxs) * 0.5
    height = max(0.5, maxs.z - mins.z)
    return center, height


def _setup_camera(center, height, side: bool = False):
    import bpy
    import mathutils

    camera_data = bpy.data.cameras.new("DiagnosticCamera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = height * 1.18
    camera_data.clip_start = 0.01
    camera_data.clip_end = 100
    camera = bpy.data.objects.new("DiagnosticCamera", camera_data)
    bpy.context.scene.collection.objects.link(camera)

    distance = height * 2.4
    if side:
        camera.location = center + mathutils.Vector((distance, 0, height * 0.04))
        direction = mathutils.Vector((-1, 0, 0))
    else:
        # MMD/Blender 正面通常朝 -Y；若模型朝向相反，背面图仍可用于检查骨骼撕裂。
        camera.location = center + mathutils.Vector((0, -distance, height * 0.04))
        direction = mathutils.Vector((0, 1, 0))
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = camera
    return camera


def _setup_lights_and_world():
    import bpy

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = 560
    scene.render.resolution_y = 800
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False

    world = bpy.data.worlds.get("DiagnosticWorld") or bpy.data.worlds.new("DiagnosticWorld")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    if background:
        background.inputs["Color"].default_value = (1, 1, 1, 1)
        background.inputs["Strength"].default_value = 1.0

    for name, location, energy in (
        ("DiagnosticKey", (2.5, -3.0, 4.0), 3.0),
        ("DiagnosticFill", (-2.5, -2.0, 2.2), 1.4),
        ("DiagnosticRim", (0.0, 2.5, 3.0), 1.8),
    ):
        light_data = bpy.data.lights.new(name, type="AREA")
        light_data.energy = energy
        light_data.shape = "DISK"
        light_data.size = 3.0
        light = bpy.data.objects.new(name, light_data)
        light.location = location
        bpy.context.scene.collection.objects.link(light)


def _collect_rig_report(armature, human_map):
    constraints = []
    mmd_bones = []
    for pose_bone in armature.pose.bones:
        for constraint in pose_bone.constraints:
            constraints.append({
                "bone": pose_bone.name,
                "name": constraint.name,
                "type": constraint.type,
                "mute": bool(getattr(constraint, "mute", False)),
                "influence": float(getattr(constraint, "influence", 1.0)),
                "target": getattr(getattr(constraint, "target", None), "name", ""),
                "subtarget": str(getattr(constraint, "subtarget", "") or ""),
                "chain_count": int(getattr(constraint, "chain_count", 0) or 0),
            })

        mmd_bone = getattr(pose_bone, "mmd_bone", None)
        if mmd_bone is None:
            continue
        additional_bone = str(getattr(mmd_bone, "additional_transform_bone", "") or "")
        has_rotation = bool(getattr(mmd_bone, "has_additional_rotation", False))
        has_location = bool(getattr(mmd_bone, "has_additional_location", False))
        influence = float(getattr(mmd_bone, "additional_transform_influence", 0.0) or 0.0)
        if additional_bone and (has_rotation or has_location or abs(influence) > 1e-6):
            mmd_bones.append({
                "bone": pose_bone.name,
                "target": additional_bone,
                "influence": influence,
                "rotation": has_rotation,
                "location": has_location,
            })

    mapped = {}
    for name, group in human_map.items():
        bone_name = getattr(getattr(group, "node", None), "bone_name", "")
        if bone_name:
            mapped[getattr(name, "value", str(name))] = bone_name
    arm_bone_names = {mapped[name] for name in HUMAN_ARM_BONES if mapped.get(name)}
    arm_constraints = [c for c in constraints if c["bone"] in arm_bone_names]
    arm_mmd = [b for b in mmd_bones if b["bone"] in arm_bone_names or b["target"] in arm_bone_names]

    hierarchy = {}
    relevant_names = {c["bone"] for c in constraints} | {b["bone"] for b in mmd_bones}
    relevant_names |= {b["target"] for b in mmd_bones if b.get("target")}
    relevant_names |= {c.get("subtarget", "") for c in constraints if c.get("subtarget")}
    for bone_name in sorted(n for n in relevant_names if n):
        bone = armature.data.bones.get(bone_name)
        if bone is None:
            continue
        hierarchy[bone_name] = {
            "parent": bone.parent.name if bone.parent else "",
            "children": [child.name for child in bone.children],
            "head": [round(float(v), 4) for v in bone.head_local],
            "tail": [round(float(v), 4) for v in bone.tail_local],
        }

    return {
        "pose_position": armature.data.pose_position,
        "bone_count": len(armature.data.bones),
        "humanoid_assigned": len(mapped),
        "humanoid_map": mapped,
        "humanoid_arms": {name: mapped.get(name, "") for name in sorted(HUMAN_ARM_BONES)},
        "constraint_count": len(constraints),
        "constraints_by_type": _count_by(constraints, "type"),
        "constraints": constraints,
        "arm_constraints": arm_constraints,
        "additional_transform_count": len(mmd_bones),
        "additional_transforms": mmd_bones,
        "arm_additional_transforms": arm_mmd,
        "ik_constraints": [c for c in constraints if c["type"] == "IK"],
        "hierarchy": hierarchy,
    }


def _count_by(items, key):
    result: dict[str, int] = {}
    for item in items:
        value = str(item.get(key, ""))
        result[value] = result.get(value, 0) + 1
    return result


def _mute_all_constraints(armature):
    count = 0
    for pose_bone in armature.pose.bones:
        for constraint in pose_bone.constraints:
            if not getattr(constraint, "mute", False):
                constraint.mute = True
                count += 1
    return count


def _apply_mode(armature, mode: str):
    import bpy

    ext = armature.data.vrm_addon_extension
    humanoid = ext.vrm1.humanoid

    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature

    muted = 0
    if mode.endswith("_muted"):
        muted = _mute_all_constraints(armature)

    if mode.startswith("rest"):
        armature.data.pose_position = "REST"
    elif mode.startswith("auto"):
        armature.data.pose_position = "POSE"
        humanoid.pose = humanoid.POSE_AUTO_POSE.identifier
        result = bpy.ops.vrm.apply_humanoid_t_pose(armature_object_name=armature.name)
        bpy.context.view_layer.update()
        return {"operator": str(result), "muted_constraints": muted}
    else:
        armature.data.pose_position = "POSE"

    bpy.context.view_layer.update()
    return {"muted_constraints": muted}


def _render(out_dir: Path, label: str, mode: str, view: str, center, height):
    import bpy

    camera = _setup_camera(center, height, side=(view == "side"))
    try:
        path = out_dir / f"{label}_{mode}_{view}.png"
        bpy.context.scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        return str(path)
    finally:
        bpy.data.objects.remove(camera, do_unlink=True)


def diagnose(pmx: Path, out_dir: Path, label: str, modes: list[str], views: list[str]) -> dict:
    import bpy

    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "pmx": str(pmx),
        "label": label,
        "extensions": converter.enable_extensions(),
        "modes": {},
    }

    for mode in modes:
        converter.clear_scene()
        bpy.ops.mmd_tools.import_model(
            filepath=str(pmx),
            scale=0.08,
            types={"MESH", "ARMATURE", "PHYSICS", "DISPLAY", "MORPHS"},
            clean_model=True,
            fix_bone_order=True,
            rename_bones=True,
        )
        bpy.context.view_layer.update()

        armature = converter.find_armature()
        ext = armature.data.vrm_addon_extension
        ext.spec_version = "1.0"
        bpy.ops.object.select_all(action="DESELECT")
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically(
            armature_object_name=armature.name
        )
        bpy.context.view_layer.update()

        human_map = ext.vrm1.humanoid.human_bones.human_bone_name_to_human_bone()
        rig = _collect_rig_report(armature, human_map)

        real_meshes = _find_real_meshes()
        for obj in bpy.data.objects:
            if obj.type == "MESH" and obj not in real_meshes:
                obj.hide_render = True
        center, height = _world_bbox(real_meshes)
        _setup_lights_and_world()

        action_info = _apply_mode(armature, mode)
        images = []
        for view in views:
            images.append(_render(out_dir, label, mode, view, center, height))

        report["modes"][mode] = {
            "rig": rig,
            "action": action_info,
            "images": images,
        }

    report_path = out_dir / f"{label}_rig_report.json"
    report_path.write_text(json.dumps(_jsonable(report), ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_path"] = str(report_path)
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pmx", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument(
        "--modes",
        default="current,rest,auto,auto_muted",
        help="逗号分隔：current/rest/auto/auto_muted/rest_muted",
    )
    parser.add_argument("--views", default="front", help="逗号分隔：front,side")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])

    try:
        report = diagnose(
            Path(args.pmx).resolve(),
            Path(args.out_dir).resolve(),
            args.label,
            [m.strip() for m in args.modes.split(",") if m.strip()],
            [v.strip() for v in args.views.split(",") if v.strip()],
        )
        print(f"[rig-diag] ok report={report['report_path']}")
        return 0
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        error_path = Path(args.out_dir).resolve() / f"{args.label}_error.json"
        error_path.parent.mkdir(parents=True, exist_ok=True)
        error_path.write_text(json.dumps({
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
