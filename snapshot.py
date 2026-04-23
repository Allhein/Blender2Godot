# ════════════════════════════════════════════════════════════════════
# B2G — snapshot.py
# Non-destructive visual state capture from originals.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, ensure_object_mode, select_only, _find_original_name


def snapshot_visual_state(armatures, meshes):
    """
    NON-DESTRUCTIVELY capture the full visual state from originals.
    Uses visual_transform_apply() which internally calls
    BKE_armature_mat_pose_to_bone() — the ONLY correct way to convert
    an evaluated pose matrix to bone-local loc/rot/scale.

    Returns {'poses': {arm_name: {bone: channels}},
             'shape_keys': {mesh_name: {key: value}}}
    """
    ensure_object_mode()
    snap = {'poses': {}, 'shape_keys': {}}

    # ── Bone poses via visual_transform_apply ──
    for arm in armatures:
        log(f"  Snapshotting pose: {arm.name}")
        if not select_only(arm):
            log(f"    Skipped snapshot (not activable): {arm.name}")
            continue
        try:
            bpy.ops.object.mode_set(mode='POSE')
        except RuntimeError as e:
            log(f"    Skipped snapshot (mode_set failed): {arm.name} ({e})")
            continue

        # Unhide all bones so select_all can reach them
        hidden_bones = []
        for pb in arm.pose.bones:
            if pb.bone.hide:
                hidden_bones.append(pb.bone)
                pb.bone.hide = False

        bpy.ops.pose.select_all(action='SELECT')

        # 1) Save current channel values
        saved = {}
        for pb in arm.pose.bones:
            saved[pb.name] = (
                pb.location.copy(),
                pb.rotation_mode,
                pb.rotation_quaternion.copy(),
                pb.rotation_euler.copy(),
                pb.scale.copy(),
            )

        # 2) visual_transform_apply
        bpy.ops.pose.visual_transform_apply()

        # 3) Read the decomposed result
        visual = {}
        for pb in arm.pose.bones:
            visual[pb.name] = (
                pb.location.copy(),
                pb.rotation_mode,
                pb.rotation_quaternion.copy(),
                pb.rotation_euler.copy(),
                pb.scale.copy(),
            )

        # 4) Restore original channels (non-destructive)
        for pb in arm.pose.bones:
            loc, rmode, rquat, reuler, scl = saved[pb.name]
            pb.location = loc
            pb.rotation_mode = rmode
            pb.rotation_quaternion = rquat
            pb.rotation_euler = reuler
            pb.scale = scl

        # Restore hidden state
        for bone in hidden_bones:
            bone.hide = True

        bpy.ops.object.mode_set(mode='OBJECT')
        snap['poses'][arm.name] = visual
        log(f"    {len(visual)} bones captured")

    # ── Shape key values from evaluated depsgraph ──
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    for mesh in meshes:
        eval_mesh = mesh.evaluated_get(depsgraph)
        if eval_mesh.data.shape_keys:
            values = {}
            for kb in eval_mesh.data.shape_keys.key_blocks:
                values[kb.name] = kb.value
            snap['shape_keys'][mesh.name] = values
            non_zero = sum(1 for v in values.values() if abs(v) > 0.001)
            log(f"  Snap shape keys: {mesh.name} → {non_zero} active keys")

    return snap


def snapshot_shape_key_values(meshes):
    """
    Capture evaluated shape key values from originals at current frame.
    Returns {mesh_name: {key_name: value}}
    """
    snap = {}
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    for mesh in meshes:
        eval_mesh = mesh.evaluated_get(depsgraph)
        if not eval_mesh.data.shape_keys:
            continue
        values = {}
        for kb in eval_mesh.data.shape_keys.key_blocks:
            values[kb.name] = kb.value
        snap[mesh.name] = values
        non_zero = sum(1 for v in values.values() if abs(v) > 0.001)
        log(f"  Snap shape keys: {mesh.name} -> {non_zero} active keys")
    return snap


def restore_shape_key_values(meshes, snap_values):
    for mesh in meshes:
        if not mesh.data.shape_keys:
            continue
        key = _find_original_name(mesh.name, snap_values)
        if not key:
            continue
        values = snap_values[key]
        for kb in mesh.data.shape_keys.key_blocks:
            if kb.name in values:
                kb.value = values[kb.name]


def restore_visual_state(armatures, meshes, snap):
    """Apply captured visual channels to clean (no constraints/drivers) duplicates."""
    # ── Bone channels ──
    for arm in armatures:
        key = _find_original_name(arm.name, snap['poses'])
        if not key:
            log(f"  WARNING: no pose snapshot for '{arm.name}'")
            continue
        visual = snap['poses'][key]
        if not select_only(arm):
            log(f"  Skipped restore (not activable): {arm.name}")
            continue
        try:
            bpy.ops.object.mode_set(mode='POSE')
        except RuntimeError as e:
            log(f"  Skipped restore (mode_set failed): {arm.name} ({e})")
            continue

        applied = 0
        for pb in arm.pose.bones:
            if pb.name in visual:
                loc, rmode, rquat, reuler, scl = visual[pb.name]
                pb.location = loc
                pb.rotation_mode = rmode
                pb.rotation_quaternion = rquat
                pb.rotation_euler = reuler
                pb.scale = scl
                applied += 1

        bpy.context.view_layer.update()
        bpy.ops.object.mode_set(mode='OBJECT')
        log(f"  Restored {applied} bone channels on {arm.name}")

    # ── Shape key values ──
    for mesh in meshes:
        if not mesh.data.shape_keys:
            continue
        key = _find_original_name(mesh.name, snap['shape_keys'])
        if not key:
            continue
        values = snap['shape_keys'][key]
        for kb in mesh.data.shape_keys.key_blocks:
            if kb.name in values:
                kb.value = values[kb.name]
                if abs(values[kb.name]) > 0.001 and kb.name != "Basis":
                    log(f"    SK '{kb.name}' = {values[kb.name]:.4f} on {mesh.name}")
