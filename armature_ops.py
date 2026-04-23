# ════════════════════════════════════════════════════════════════════
# B2G — armature_ops.py
# Armature merging, root bone, bone renaming, pose baking, transforms.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, ensure_object_mode, select_only, deselect_all, _find_original_name
from .strip_clean import _sanitize_godot_name

try:
    from bpy_extras import anim_utils
except Exception:
    anim_utils = None


# ────────────────────────────────────────────────────────────────
# Armature merging
# ────────────────────────────────────────────────────────────────

def rebind_meshes_to_armature(meshes, old_arm, new_arm):
    for mesh in meshes:
        for mod in mesh.modifiers:
            if mod.type == 'ARMATURE' and mod.object == old_arm:
                mod.object = new_arm


def _count_deform_bones(arm):
    return sum(1 for b in arm.data.bones if b.use_deform)


def merge_armatures(armatures, meshes):
    if not armatures:
        return None
    if len(armatures) == 1:
        return armatures[0]
    main = max(armatures, key=_count_deform_bones)
    log(f"  Merge target: {main.name} ({_count_deform_bones(main)} deform)")
    for arm in [a for a in armatures if a is not main]:
        rebind_meshes_to_armature(meshes, arm, main)

        # Collect ALL child meshes of this armature BEFORE the join,
        # because after join the secondary armature object is destroyed
        # and Blender may not correctly reparent bone-parented children.
        children_to_reparent = []
        for mesh in meshes:
            if mesh.parent == arm:
                children_to_reparent.append({
                    'mesh': mesh,
                    'world_matrix': mesh.matrix_world.copy(),
                    'parent_type': mesh.parent_type,
                    'parent_bone': mesh.parent_bone,
                })

        arm_name = arm.name
        deselect_all()
        arm.select_set(True)
        main.select_set(True)
        bpy.context.view_layer.objects.active = main
        try:
            bpy.ops.object.join()
            log(f"  Merged {arm_name} → {main.name}")
        except Exception as e:
            log(f"  Merge failed ({arm_name}): {e}")
            continue

        # Explicitly reparent children to the merged armature
        merged_bone_names = {b.name for b in main.data.bones}
        for child_info in children_to_reparent:
            mesh = child_info['mesh']
            # Skip if Blender already reparented correctly
            if mesh.parent == main:
                continue

            world = child_info['world_matrix']
            old_bone = child_info['parent_bone']
            was_bone_parented = (
                child_info['parent_type'] == 'BONE' and old_bone
            )

            mesh.parent = main
            if was_bone_parented and old_bone in merged_bone_names:
                # Bone exists in merged armature — keep bone parenting
                mesh.parent_type = 'BONE'
                mesh.parent_bone = old_bone
            else:
                mesh.parent_type = 'OBJECT'
                mesh.parent_bone = ""
            mesh.matrix_world = world

            log(
                f"  Reparented {mesh.name} → {main.name}"
                f" (bone='{old_bone if was_bone_parented else 'OBJECT'}')"
            )

    return main


# ────────────────────────────────────────────────────────────────
# Root bone
# ────────────────────────────────────────────────────────────────

def ensure_root(arm):
    select_only(arm)
    bpy.ops.object.mode_set(mode='EDIT')
    if "root" not in arm.data.edit_bones:
        root = arm.data.edit_bones.new("root")
        root.head = (0, 0, 0)
        root.tail = (0, 0, 0.1)
        root.use_deform = False
        for bone in arm.data.edit_bones:
            if bone != root and bone.parent is None:
                bone.parent = root
        log("  Root bone created")
    bpy.ops.object.mode_set(mode='OBJECT')


# ────────────────────────────────────────────────────────────────
# Bone name sanitization
# ────────────────────────────────────────────────────────────────

def sanitize_bone_names_godot4(arm, log_each=False, log_limit=24):
    rename_map = {}
    samples = []
    select_only(arm)
    bpy.ops.object.mode_set(mode='EDIT')

    bones = list(arm.data.edit_bones)
    original = {b: b.name for b in bones}

    # Temporary names prevent mid-rename collisions.
    for i, bone in enumerate(bones):
        bone.name = f"__B2G_TMP_{i}"

    used = set()
    for bone in bones:
        raw = original[bone]
        target = _sanitize_godot_name(raw)
        if not target:
            target = "_"
        unique = target
        n = 1
        while unique in used:
            unique = f"{target}_{n}"
            n += 1
        used.add(unique)

        if unique != raw and log_each and len(samples) < int(log_limit):
            samples.append((raw, unique))
        bone.name = unique
        rename_map[raw] = unique

    bpy.ops.object.mode_set(mode='OBJECT')
    if log_each and samples:
        for raw, unique in samples:
            log(f"    Bone: '{raw}' -> '{unique}'")
        if len(rename_map) > len(samples):
            log(
                f"    ... {len(rename_map) - len(samples)} additional bone renames hidden"
            )
    elif rename_map:
        log(f"  Bone names sanitized: {len(rename_map)}")
    return rename_map


# ────────────────────────────────────────────────────────────────
# Pose & transform operations
# ────────────────────────────────────────────────────────────────

def apply_pose_as_rest(arm):
    if not select_only(arm):
        log(f"  Skipped Pose -> REST (not activable): {arm.name}")
        return
    try:
        bpy.ops.object.mode_set(mode='POSE')
    except RuntimeError as e:
        log(f"  Skipped Pose -> REST (mode_set failed): {arm.name} ({e})")
        return
    bpy.ops.pose.select_all(action='SELECT')
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    log(f"  Pose → REST: {arm.name}")


def apply_transforms(obj):
    select_only(obj)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


def apply_armature_to_meshes(meshes):
    ensure_object_mode()
    for mesh in meshes:
        select_only(mesh)
        for mod in list(mesh.modifiers):
            if mod.type == 'ARMATURE':
                try:
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                    log(f"  Applied armature mod on {mesh.name}")
                except Exception as e:
                    log(f"  Could not apply on {mesh.name}: {e}")


def _has_weighted_bone_groups(mesh, bone_names):
    if not bone_names or not mesh.vertex_groups:
        return False

    weighted_group_indices = {
        vg.index for vg in mesh.vertex_groups
        if vg.name in bone_names
    }
    if not weighted_group_indices:
        return False

    for v in mesh.data.vertices:
        for g in v.groups:
            if g.group in weighted_group_indices and g.weight > 0.0:
                return True
    return False


def ensure_armature_parent_for_skinned_meshes(meshes, armature):
    """Ensure all skinned meshes are parented to their armature.

    IMPORTANT: If a mesh is bone-parented and the parent bone exists in the
    target armature, the bone parenting is PRESERVED (this is critical for
    hair/accessories that follow a specific bone).  Only meshes whose parent
    bone is missing or who aren't parented at all get converted to plain
    OBJECT parenting.
    """
    fixed = 0
    remapped = 0
    added_modifiers = 0
    bone_names = {b.name for b in armature.data.bones} if armature else set()

    for mesh in meshes:
        arm_mods = [
            mod for mod in mesh.modifiers
            if mod.type == 'ARMATURE' and mod.object
        ]
        target_arm = armature if armature else (arm_mods[0].object if arm_mods else None)
        if not arm_mods and target_arm and _has_weighted_bone_groups(mesh, bone_names):
            try:
                created = mesh.modifiers.new(name="Armature", type='ARMATURE')
                created.object = target_arm
                arm_mods = [created]
                added_modifiers += 1
            except Exception as e:
                log(f"  Failed to add Armature modifier on {mesh.name}: {e}")

        if not arm_mods:
            continue

        if armature:
            for mod in arm_mods:
                if mod.object != armature:
                    mod.object = armature
                    remapped += 1

        # Check if mesh is bone-parented and the bone exists in the target
        is_bone_parented = (
            mesh.parent_type == 'BONE'
            and mesh.parent_bone
        )
        target_bone_exists = (
            is_bone_parented
            and target_arm
            and mesh.parent_bone in {b.name for b in target_arm.data.bones}
        )

        if is_bone_parented and target_bone_exists and mesh.parent == target_arm:
            # Bone parenting is valid — keep it intact (e.g. hair on head bone)
            continue

        if is_bone_parented and target_bone_exists and mesh.parent != target_arm:
            # Bone exists in target but parent is wrong armature — rebind
            world = mesh.matrix_world.copy()
            mesh.parent = target_arm
            # Keep bone parenting
            mesh.matrix_world = world
            fixed += 1
            log(f"  Rebind bone-parented mesh: {mesh.name} -> {target_arm.name} (bone='{mesh.parent_bone}')")
            continue

        # Standard case: no bone parenting, or bone doesn't exist
        already_parented = (
            mesh.parent == target_arm
            and mesh.parent_type == 'OBJECT'
            and not mesh.parent_bone
        )
        if already_parented:
            continue

        world = mesh.matrix_world.copy()
        mesh.parent = target_arm
        mesh.parent_type = 'OBJECT'
        mesh.parent_bone = ""
        mesh.matrix_world = world
        fixed += 1
    if added_modifiers:
        log(f"  Added missing Armature modifiers: {added_modifiers}")
    if remapped:
        log(f"  Skinned armature modifiers remapped: {remapped}")
    return fixed


def _bound_meshes_for_armature(meshes, armature):
    bound = []
    for mesh in meshes:
        linked = any(
            mod.type == 'ARMATURE' and mod.object == armature
            for mod in mesh.modifiers
        )
        if linked or mesh.parent == armature:
            bound.append(mesh)
    return bound


# ────────────────────────────────────────────────────────────────
# Visual baking (animation)
# ────────────────────────────────────────────────────────────────

def _bake_armature_visual_anim_utils(armature, frame_start, frame_end, clear_constraints=False):
    if anim_utils is None:
        return False

    frames = [f for f in range(int(frame_start), int(frame_end) + 1)]
    if not frames:
        return False

    try:
        baked = anim_utils.bake_action_objects(
            [[armature, None]],
            frames=frames,
            bake_options=anim_utils.BakeOptions(
                only_selected=False,
                do_pose=True,
                do_object=True,
                do_visual_keying=True,
                do_constraint_clear=clear_constraints,
                do_parents_clear=False,
                do_clean=False,
                do_location=True,
                do_rotation=True,
                do_scale=True,
                do_bbone=True,
                do_custom_props=True,
            ),
        )
        return bool(baked and baked[0])
    except Exception as e:
        log(f"  anim_utils bake failed ({armature.name}): {e}")
        return False


def bake_armatures_visual(
    armatures,
    frame_start,
    frame_end,
    clear_constraints=False,
    use_anim_utils_backend=True,
):
    """
    Bake evaluated armature pose to keyframes.
    Blender resolves constraints/IK into explicit channels.
    """
    ensure_object_mode()
    baked = 0
    for arm in armatures:
        if not select_only(arm):
            log(f"  Skipped visual bake (not activable): {arm.name}")
            continue

        baked_ok = False
        backend = "nla.bake"

        if use_anim_utils_backend:
            baked_ok = _bake_armature_visual_anim_utils(
                arm,
                frame_start=frame_start,
                frame_end=frame_end,
                clear_constraints=clear_constraints,
            )
            if baked_ok:
                backend = "anim_utils.bake_action_objects"

        if baked_ok:
            baked += 1
            log(
                f"  Visual baked: {arm.name} "
                f"[{int(frame_start)}-{int(frame_end)}] via {backend}"
            )
            continue

        try:
            bpy.ops.object.mode_set(mode='POSE')
            bpy.ops.pose.select_all(action='SELECT')
            bpy.ops.nla.bake(
                frame_start=int(frame_start),
                frame_end=int(frame_end),
                step=1,
                only_selected=False,
                visual_keying=True,
                clear_constraints=clear_constraints,
                clear_parents=False,
                use_current_action=False,
                clean_curves=False,
                bake_types={'POSE', 'OBJECT'},
            )
            baked += 1
            log(
                f"  Visual baked: {arm.name} "
                f"[{int(frame_start)}-{int(frame_end)}] via {backend}"
            )
        except Exception as e:
            log(f"  Visual bake failed ({arm.name}): {e}")
        finally:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
    return baked


def bake_objects_visual(
    objects,
    frame_start,
    frame_end,
    clear_constraints=True,
):
    """Bake evaluated OBJECT transforms for constrained export objects."""
    ensure_object_mode()
    baked = 0
    for obj in objects:
        if not getattr(obj, "constraints", None):
            continue
        if len(obj.constraints) == 0:
            continue
        if not select_only(obj):
            log(f"  Skipped object bake (not activable): {obj.name}")
            continue

        try:
            bpy.ops.nla.bake(
                frame_start=int(frame_start),
                frame_end=int(frame_end),
                step=1,
                only_selected=False,
                visual_keying=True,
                clear_constraints=bool(clear_constraints),
                clear_parents=False,
                use_current_action=False,
                clean_curves=False,
                bake_types={'OBJECT'},
            )
            baked += 1
            log(
                f"  Object baked: {obj.name} "
                f"[{int(frame_start)}-{int(frame_end)}]"
            )
        except Exception as e:
            log(f"  Object bake failed ({obj.name}): {e}")

    return baked


def freeze_bone_parented_transforms(meshes, armatures):
    """Freeze world-space transforms for RIGID bone-parented meshes only.

    Some meshes (e.g. rigid earrings, glasses) are bone-parented to follow
    a bone (like 'head') but have NO Armature modifier — they are rigid
    accessories.  After the armature bake changes bone channels and rest
    pose is applied, these rigid meshes drift because the bone matrix they
    depended on changed.

    IMPORTANT: Skinned meshes (those with an Armature modifier) that are
    ALSO bone-parented (e.g. hair parented to 'head' bone) must NOT be
    touched here.  For skinned meshes, the glTF exporter correctly
    combines bone-parenting with skinning.  Detaching them from bone
    parenting would break the vertex deformation and cause floating/dents.

    Must be called AFTER armature visual bake but BEFORE constraint
    stripping or rest-pose application.
    """
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    armature_set = set(armatures)
    frozen = 0

    for mesh in meshes:
        if not mesh.parent or mesh.parent.type != 'ARMATURE':
            continue
        if mesh.parent not in armature_set:
            continue

        is_bone_parented = (
            mesh.parent_type == 'BONE' and mesh.parent_bone
        )
        if not is_bone_parented:
            continue

        # Check if this mesh is skinned (has an Armature modifier)
        has_armature_mod = any(
            mod.type == 'ARMATURE'
            for mod in mesh.modifiers
        )

        if has_armature_mod:
            # Skinned mesh (like hair): leave bone parenting intact.
            # The glTF exporter handles bone-parented skinned meshes
            # correctly by combining the bone offset with vertex skinning.
            log(
                f"  Kept bone-parenting for skinned mesh: {mesh.name} "
                f"(bone='{mesh.parent_bone}', has Armature modifier)"
            )
            continue

        # Rigid accessory: freeze its world-space position
        eval_obj = mesh.evaluated_get(depsgraph)
        real_world_matrix = eval_obj.matrix_world.copy()
        old_bone = mesh.parent_bone

        mesh.parent_type = 'OBJECT'
        mesh.parent_bone = ""
        mesh.matrix_world = real_world_matrix

        log(
            f"  Froze rigid bone-parented transform: {mesh.name} "
            f"(was bone-parented to '{old_bone}')"
        )
        frozen += 1

    return frozen


def bake_shape_keys_animation(orig_meshes, dup_meshes, frame_start, frame_end):
    """
    Bake evaluated shape-key values (including driven values) from originals
    onto duplicate meshes as explicit keyframes.
    """
    orig_by_name = {m.name: m for m in orig_meshes}
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    old_frame = scene.frame_current

    baked_meshes = 0
    for dup in dup_meshes:
        if not dup.data.shape_keys:
            continue
        key = _find_original_name(dup.name, orig_by_name)
        if not key:
            continue
        orig = orig_by_name[key]
        if not orig.data.shape_keys:
            continue

        # Clear previous fcurves
        skd = dup.data.shape_keys
        if skd.animation_data and skd.animation_data.action:
            skd.animation_data.action = None

        for frame in range(int(frame_start), int(frame_end) + 1):
            scene.frame_set(frame)
            depsgraph.update()
            eval_mesh = orig.evaluated_get(depsgraph)
            if not eval_mesh.data.shape_keys:
                continue
            eval_values = {
                kb.name: kb.value
                for kb in eval_mesh.data.shape_keys.key_blocks
            }
            for kb in dup.data.shape_keys.key_blocks:
                if kb.name in eval_values:
                    kb.value = eval_values[kb.name]
                    kb.keyframe_insert(data_path="value", frame=frame)

        baked_meshes += 1
        log(f"  ShapeKey baked: {dup.name} [{int(frame_start)}-{int(frame_end)}]")

    scene.frame_set(old_frame)
    depsgraph.update()
    return baked_meshes
