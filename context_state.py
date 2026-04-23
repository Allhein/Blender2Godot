# ════════════════════════════════════════════════════════════════════
# B2G — context_state.py
# State capture/restore for non-destructive pipeline execution.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, ensure_object_mode, deselect_all, _is_in_view_layer


def capture_context_state(context):
    active = context.view_layer.objects.active
    mode = 'OBJECT'
    if context.object:
        mode = context.object.mode
    return {
        'frame': int(context.scene.frame_current),
        'selected': list(context.selected_objects),
        'active': active,
        'mode': mode,
        'autokey': bool(context.scene.tool_settings.use_keyframe_insert_auto),
    }


def restore_context_state(context, state):
    try:
        context.scene.tool_settings.use_keyframe_insert_auto = state.get('autokey', False)
    except Exception:
        pass

    frame = state.get('frame')
    if frame is not None:
        try:
            context.scene.frame_set(int(frame))
        except Exception:
            pass

    try:
        ensure_object_mode()
    except Exception:
        pass

    try:
        deselect_all()
    except Exception:
        pass

    for obj in state.get('selected', []):
        if _is_in_view_layer(obj):
            try:
                obj.select_set(True)
            except Exception:
                pass

    active = state.get('active')
    if active and _is_in_view_layer(active):
        try:
            context.view_layer.objects.active = active
        except Exception:
            pass

    mode = state.get('mode', 'OBJECT')
    if mode != 'OBJECT' and context.view_layer.objects.active is not None:
        try:
            bpy.ops.object.mode_set(mode=mode)
        except Exception:
            pass


# ────────────────────────────────────────────────────────────────
# Dynamic simulation muting
# ────────────────────────────────────────────────────────────────

def mute_dynamic_simulation(objects):
    """Temporarily mute dynamic modifiers for deterministic visual bake."""
    dynamic_types = {
        'CLOTH', 'SOFT_BODY', 'PARTICLE_SYSTEM',
        'DYNAMIC_PAINT', 'FLUID', 'OCEAN',
    }
    state = []
    for obj in objects:
        for mod in obj.modifiers:
            if mod.type in dynamic_types:
                state.append((mod, mod.show_viewport))
                mod.show_viewport = False
    if state:
        log(f"  Temporarily muted {len(state)} dynamic modifiers")
    return state


def restore_dynamic_simulation(state):
    for mod, show in state:
        try:
            mod.show_viewport = show
        except Exception:
            pass


# ────────────────────────────────────────────────────────────────
# Constraint muting
# ────────────────────────────────────────────────────────────────

def capture_constraint_mute_state(armatures):
    state = []
    for arm in armatures:
        arm_name = arm.name
        for con in arm.constraints:
            state.append((arm_name, None, con.name, con.mute))
        for pb in arm.pose.bones:
            pb_name = pb.name
            for con in pb.constraints:
                state.append((arm_name, pb_name, con.name, con.mute))
    return state


def set_constraint_mute_state(armatures, mute):
    changed = 0
    for arm in armatures:
        for con in arm.constraints:
            if con.mute != mute:
                con.mute = mute
                changed += 1
        for pb in arm.pose.bones:
            for con in pb.constraints:
                if con.mute != mute:
                    con.mute = mute
                    changed += 1
    return changed


def restore_constraint_mute_state(state):
    for arm_name, pose_bone_name, constraint_name, mute in state:
        try:
            arm = bpy.data.objects.get(arm_name)
            if not arm or arm.type != 'ARMATURE':
                continue

            if pose_bone_name is None:
                con = arm.constraints.get(constraint_name)
            else:
                pb = arm.pose.bones.get(pose_bone_name)
                if not pb:
                    continue
                con = pb.constraints.get(constraint_name)

            if con is None:
                continue

            con.mute = mute
        except Exception:
            pass


# ────────────────────────────────────────────────────────────────
# Driver muting
# ────────────────────────────────────────────────────────────────

def mute_scene_drivers(scene, objects=None):
    """Mute drivers temporarily to avoid broken-scripted-driver spam during export."""
    state = []

    def _mute_anim_data(anim_data):
        if not anim_data:
            return
        for drv in anim_data.drivers:
            state.append((drv, drv.mute))
            drv.mute = True

    if objects is None:
        obj_iter = scene.objects
    else:
        obj_iter = list({obj for obj in objects if obj is not None})

    for obj in obj_iter:
        _mute_anim_data(getattr(obj, "animation_data", None))
        if obj.type == 'MESH' and obj.data and obj.data.shape_keys:
            _mute_anim_data(obj.data.shape_keys.animation_data)
        if obj.type == 'ARMATURE' and obj.data:
            _mute_anim_data(obj.data.animation_data)
        for slot in obj.material_slots:
            mat = slot.material
            if mat and mat.node_tree:
                _mute_anim_data(mat.node_tree.animation_data)

    if state:
        log(f"  Temporarily muted {len(state)} drivers")
    return state


def restore_scene_drivers(state):
    for drv, mute in state:
        try:
            drv.mute = mute
        except Exception:
            pass
