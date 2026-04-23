# ════════════════════════════════════════════════════════════════════
# B2G — strip_clean.py
# Constraint stripping, driver cleanup, rig cleaning, and
# vertex group / bone name normalization.
# ════════════════════════════════════════════════════════════════════

import bpy
import re
from .utils import log, ensure_object_mode, select_only


# ────────────────────────────────────────────────────────────────
# Constraint & driver stripping
# ────────────────────────────────────────────────────────────────

def strip_constraints(armatures):
    ensure_object_mode()
    for arm in armatures:
        if not select_only(arm):
            log(f"  Skipped strip constraints (not activable): {arm.name}")
            continue
        try:
            bpy.ops.object.mode_set(mode='POSE')
        except RuntimeError as e:
            log(f"  Skipped strip constraints (mode_set failed): {arm.name} ({e})")
            continue
        n = 0
        for pb in arm.pose.bones:
            for con in list(pb.constraints):
                pb.constraints.remove(con)
                n += 1
        bpy.ops.object.mode_set(mode='OBJECT')

        # Also strip object-level constraints
        for con in list(arm.constraints):
            arm.constraints.remove(con)

        log(f"  Stripped {n} bone constraints from {arm.name}")


def _clear_drivers(anim_data):
    for drv in list(anim_data.drivers):
        anim_data.drivers.remove(drv)


def strip_all_drivers(armatures, meshes):
    for obj in list(armatures) + list(meshes):
        if obj.animation_data:
            _clear_drivers(obj.animation_data)
        if obj.type == 'ARMATURE' and obj.data and obj.data.animation_data:
            _clear_drivers(obj.data.animation_data)
        if obj.type == 'MESH' and obj.data.shape_keys:
            sk = obj.data.shape_keys
            if sk.animation_data:
                _clear_drivers(sk.animation_data)
        if obj.type == 'MESH':
            for slot in obj.material_slots:
                mat = slot.material
                if mat and mat.node_tree and mat.node_tree.animation_data:
                    _clear_drivers(mat.node_tree.animation_data)
    log("  Drivers stripped")


# ────────────────────────────────────────────────────────────────
# Rig cleaning
# ────────────────────────────────────────────────────────────────

_POSE_BONE_FCURVE_RE = re.compile(r'^pose\.bones\["([^"]+)"\]\.')
HEEL_HELPER_BONE_TOKENS = (
    "foot", "toe", "heel", "ankle", "ball", "metatars", "sole",
    "shoe", "boot", "ik_foot", "ik_toe", "ik_heel",
)


def _collect_weighted_vertex_group_names(meshes, min_weight=1e-6):
    weighted = set()
    for mesh in meshes or []:
        if mesh.type != 'MESH' or not mesh.vertex_groups:
            continue
        idx_to_name = {vg.index: vg.name for vg in mesh.vertex_groups}
        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > min_weight:
                    name = idx_to_name.get(g.group)
                    if name:
                        weighted.add(name)
    return weighted


def _collect_animated_pose_bones(armature):
    names = set()
    ad = getattr(armature, "animation_data", None)
    if not ad:
        return names

    actions = []
    if ad.action:
        actions.append(ad.action)

    for track in ad.nla_tracks:
        for strip in track.strips:
            action = getattr(strip, "action", None)
            if action and action not in actions:
                actions.append(action)

    for action in actions:
        for fcu in action.fcurves:
            match = _POSE_BONE_FCURVE_RE.match(fcu.data_path)
            if match:
                names.add(match.group(1))

    return names


def determine_non_deform_keep_names(
    armature,
    bound_meshes=None,
    preserve_animated=True,
    preserve_weighted=True,
    preserve_heel_helpers=True,
    extra_keep_names=None,
):
    keep = set(extra_keep_names or [])

    if preserve_weighted:
        keep.update(_collect_weighted_vertex_group_names(bound_meshes))

    if preserve_animated:
        keep.update(_collect_animated_pose_bones(armature))

    for bone in armature.data.bones:
        if bone.use_deform:
            keep.add(bone.name)

    if preserve_heel_helpers:
        for bone in armature.data.bones:
            low = bone.name.lower()
            if any(token in low for token in HEEL_HELPER_BONE_TOKENS):
                keep.add(bone.name)
                for child in bone.children_recursive:
                    keep.add(child.name)

    for name in list(keep):
        bone = armature.data.bones.get(name)
        while bone and bone.parent:
            bone = bone.parent
            keep.add(bone.name)

    return keep


def clean_rig(
    arm,
    bound_meshes=None,
    preserve_animated_non_deform=True,
    preserve_weighted_non_deform=True,
    preserve_heel_helpers=True,
    extra_keep_names=None,
):
    keep_names = determine_non_deform_keep_names(
        arm,
        bound_meshes=bound_meshes,
        preserve_animated=preserve_animated_non_deform,
        preserve_weighted=preserve_weighted_non_deform,
        preserve_heel_helpers=preserve_heel_helpers,
        extra_keep_names=extra_keep_names,
    )

    if not select_only(arm):
        log(f"  Skipped rig cleanup (not activable): {arm.name}")
        return 0, 0

    removed = 0
    bpy.ops.object.mode_set(mode='EDIT')
    for bone in list(arm.data.edit_bones):
        if bone.use_deform:
            continue
        if bone.name in keep_names:
            continue
        if bone.children:
            continue
        arm.data.edit_bones.remove(bone)
        removed += 1
    bpy.ops.object.mode_set(mode='OBJECT')

    renamed = 0
    for bone in arm.data.bones:
        if not bone.use_deform:
            continue
        new_name = bone.name.replace("DEF-", "").replace("DEF_", "")
        if new_name != bone.name:
            bone.name = new_name
            renamed += 1

    log(
        f"  Rig cleaned: {arm.name} "
        f"(removed non-deform: {removed}, protected: {len(keep_names)}, renamed deform: {renamed})"
    )
    return removed, renamed


# ────────────────────────────────────────────────────────────────
# Animation sanitization
# ────────────────────────────────────────────────────────────────

def _prune_invalid_fcurves(owner, action):
    if not owner or not action:
        return 0
    removed = 0
    for fcu in list(action.fcurves):
        try:
            owner.path_resolve(fcu.data_path)
        except Exception:
            action.fcurves.remove(fcu)
            removed += 1
    return removed


def sanitize_armature_animation_for_export(armature, keep_animation):
    ad = armature.animation_data
    if not ad:
        return 0, 0

    removed_tracks = 0
    removed_curves = 0

    for track in list(ad.nla_tracks):
        ad.nla_tracks.remove(track)
        removed_tracks += 1

    if keep_animation:
        removed_curves = _prune_invalid_fcurves(armature, ad.action)
    else:
        ad.action = None

    return removed_tracks, removed_curves


# ────────────────────────────────────────────────────────────────
# Shape key freezing
# ────────────────────────────────────────────────────────────────

def freeze_shape_keys(mesh):
    if not mesh.data.shape_keys:
        return
    log(f"  Freezing shape keys: {mesh.name}")
    select_only(mesh)
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
        with bpy.context.temp_override(active_object=mesh, object=mesh):
            if mesh.data.shape_keys:
                bpy.ops.object.shape_key_add(from_mix=True)
                skd = mesh.data.shape_keys
                while len(skd.key_blocks) > 1:
                    mesh.active_shape_key_index = 0
                    bpy.ops.object.shape_key_remove(all=False)
                if skd.key_blocks:
                    skd.key_blocks[0].name = "Basis"
                    mesh.active_shape_key_index = 0
    except Exception as e:
        log(f"  Shape key freeze failed ({mesh.name}): {e}")


# ────────────────────────────────────────────────────────────────
# Vertex groups & bone binding normalization
# ────────────────────────────────────────────────────────────────

GODOT_BONE_MAP = {
    # Core skeleton
    "hips": "Hips", "spine": "Spine", "spine1": "Spine1",
    "spine2": "Spine2", "chest": "Spine2", "neck": "Neck", "head": "Head",
    # Arms
    "left_arm": "LeftArm", "right_arm": "RightArm",
    "left_shoulder": "LeftShoulder", "right_shoulder": "RightShoulder",
    "left_forearm": "LeftForeArm", "right_forearm": "RightForeArm",
    "left_hand": "LeftHand", "right_hand": "RightHand",
    # Legs
    "left_up_leg": "LeftUpLeg", "right_up_leg": "RightUpLeg",
    "left_leg": "LeftLeg", "right_leg": "RightLeg",
    "left_foot": "LeftFoot", "right_foot": "RightFoot",
    "left_toe_base": "LeftToeBase", "right_toe_base": "RightToeBase",
    # Fingers — Left
    "left_thumb_proximal": "LeftThumbProximal",
    "left_thumb_intermediate": "LeftThumbIntermediate",
    "left_thumb_distal": "LeftThumbDistal",
    "left_index_proximal": "LeftIndexProximal",
    "left_index_intermediate": "LeftIndexIntermediate",
    "left_index_distal": "LeftIndexDistal",
    "left_middle_proximal": "LeftMiddleProximal",
    "left_middle_intermediate": "LeftMiddleIntermediate",
    "left_middle_distal": "LeftMiddleDistal",
    "left_ring_proximal": "LeftRingProximal",
    "left_ring_intermediate": "LeftRingIntermediate",
    "left_ring_distal": "LeftRingDistal",
    "left_little_proximal": "LeftLittleProximal",
    "left_little_intermediate": "LeftLittleIntermediate",
    "left_little_distal": "LeftLittleDistal",
    # Fingers — Right
    "right_thumb_proximal": "RightThumbProximal",
    "right_thumb_intermediate": "RightThumbIntermediate",
    "right_thumb_distal": "RightThumbDistal",
    "right_index_proximal": "RightIndexProximal",
    "right_index_intermediate": "RightIndexIntermediate",
    "right_index_distal": "RightIndexDistal",
    "right_middle_proximal": "RightMiddleProximal",
    "right_middle_intermediate": "RightMiddleIntermediate",
    "right_middle_distal": "RightMiddleDistal",
    "right_ring_proximal": "RightRingProximal",
    "right_ring_intermediate": "RightRingIntermediate",
    "right_ring_distal": "RightRingDistal",
    "right_little_proximal": "RightLittleProximal",
    "right_little_intermediate": "RightLittleIntermediate",
    "right_little_distal": "RightLittleDistal",
    # Face
    "left_eye": "LeftEye", "right_eye": "RightEye", "jaw": "Jaw",
}


def _sanitize_godot_name(raw):
    clean = re.sub(r'[^A-Za-z0-9_]', '_', raw)
    if clean and clean[0].isdigit():
        clean = "_" + clean
    mapped = GODOT_BONE_MAP.get(clean.lower())
    if mapped:
        clean = mapped
    return clean


def _merge_vertex_group_weights(mesh, src_name, dst_name):
    src = mesh.vertex_groups.get(src_name)
    dst = mesh.vertex_groups.get(dst_name)
    if not src or not dst or src == dst:
        return 0

    src_idx = src.index
    moved = 0
    for v in mesh.data.vertices:
        for g in v.groups:
            if g.group == src_idx and g.weight > 0.0:
                dst.add([v.index], g.weight, 'ADD')
                moved += 1
                break

    mesh.vertex_groups.remove(src)
    return moved


def normalize_skin_bindings(meshes, armature, rename_map=None):
    if not armature:
        return 0, 0, 0

    renamed_groups = 0
    fixed_modifiers = 0
    fixed_parents = 0
    bone_names = {b.name for b in armature.data.bones}

    for mesh in meshes:
        arm_mods = [m for m in mesh.modifiers if m.type == 'ARMATURE']
        if not arm_mods and mesh.parent != armature:
            continue

        for mod in arm_mods:
            if mod.object != armature:
                mod.object = armature
                fixed_modifiers += 1

        # Update parent_bone if it was renamed
        if (
            rename_map
            and mesh.parent_type == 'BONE'
            and mesh.parent_bone
            and mesh.parent_bone in rename_map
        ):
            old_bone = mesh.parent_bone
            mesh.parent_bone = rename_map[mesh.parent_bone]
            log(
                f"  Updated parent_bone: {mesh.name} "
                f"'{old_bone}' -> '{mesh.parent_bone}'"
            )

        # Fix parent if needed — but PRESERVE bone parenting when valid
        if arm_mods and mesh.parent != armature:
            is_bone_parented = (
                mesh.parent_type == 'BONE' and mesh.parent_bone
            )
            bone_exists = (
                is_bone_parented and mesh.parent_bone in bone_names
            )

            world = mesh.matrix_world.copy()
            mesh.parent = armature
            if not bone_exists:
                # Bone doesn't exist or not bone-parented — use OBJECT
                mesh.parent_type = 'OBJECT'
                mesh.parent_bone = ""
            # else: keep bone parenting intact
            mesh.matrix_world = world
            fixed_parents += 1

        # Rename vertex groups to match sanitized bone names
        for vg in list(mesh.vertex_groups):
            target = None
            if rename_map and vg.name in rename_map:
                target = rename_map[vg.name]
            elif vg.name not in bone_names:
                candidate = _sanitize_godot_name(vg.name)
                if candidate in bone_names:
                    target = candidate

            if not target or target == vg.name:
                continue

            existing = mesh.vertex_groups.get(target)
            if existing:
                _merge_vertex_group_weights(mesh, vg.name, target)
            else:
                vg.name = target
            renamed_groups += 1

    return renamed_groups, fixed_modifiers, fixed_parents


def remove_unused_vertex_groups(meshes):
    removed = 0
    for mesh in meshes:
        if not mesh.vertex_groups:
            continue

        used = {i: False for i, _ in enumerate(mesh.vertex_groups)}
        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > 0.0:
                    used[g.group] = True

        for i, is_used in sorted(used.items(), reverse=True):
            if not is_used:
                mesh.vertex_groups.remove(mesh.vertex_groups[i])
                removed += 1
    return removed


def delete_zero_weight_deform_bones(armature, meshes, keep_names=None):
    keep_names = set(keep_names or [])
    weighted_names = set()

    for mesh in meshes:
        idx_to_name = {vg.index: vg.name for vg in mesh.vertex_groups}
        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > 0.0:
                    name = idx_to_name.get(g.group)
                    if name:
                        weighted_names.add(name)

    if not select_only(armature):
        return 0, 0

    removed_bones = []
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        for eb in list(armature.data.edit_bones):
            if not eb.use_deform:
                continue
            if eb.name in keep_names:
                continue
            if eb.name in weighted_names:
                continue

            if any(child.name in weighted_names for child in eb.children_recursive):
                continue

            removed_bones.append(eb.name)
            armature.data.edit_bones.remove(eb)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')

    removed_groups = 0
    if removed_bones:
        removed_set = set(removed_bones)
        for mesh in meshes:
            for vg in list(mesh.vertex_groups):
                if vg.name in removed_set:
                    mesh.vertex_groups.remove(vg)
                    removed_groups += 1

    return len(removed_bones), removed_groups
