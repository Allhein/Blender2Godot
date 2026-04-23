# ════════════════════════════════════════════════════════════════════
# B2G — prepare_armature.py
# Create a Godot-compatible game rig from a complex source rig.
# Inspired by GameRigTools' "Generate Game Rig" but tailored for Godot 4.
#
# Pipeline:
#   1. Duplicate armature → B2G_GAME_RIG collection
#   2. Fix Rigify hierarchy (DEF- bones → nearest deform ancestor)
#   3. Strip non-deform bones (conservative)
#   4. Classify NSFW bones → dedicated bone collection
#   5. Clean bone names (strip DEF-, Godot sanitize)
#   6. Ensure root bone
#   7. Constrain game rig → source rig (Copy Loc + Rot)
#   8. Rebind meshes to game rig
#   9. Optional: bake to NLA
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, ensure_object_mode, select_only, deselect_all
from .strip_clean import _sanitize_godot_name, determine_non_deform_keep_names
from .armature_ops import ensure_root, _bound_meshes_for_armature


# ────────────────────────────────────────────────────────────────
# NSFW bone detection
# ────────────────────────────────────────────────────────────────

NSFW_BONE_KEYWORDS = [
    "bust", "breast", "boob", "nipple", "tit",
    "butt", "buttock", "ass", "hip_adj",
    "genital", "groin_adj", "crotch",
    "vagina", "vulva", "labia", "clitoris",
    "penis", "shaft", "glans", "scrotum", "balls", "testicle",
    "anus", "nsfw", "naughty", "lewd",
    "pelvis_adj", "pubis",
]


def _is_nsfw_bone(name: str) -> bool:
    """Check if a bone name matches NSFW keywords."""
    low = name.lower()
    return any(kw in low for kw in NSFW_BONE_KEYWORDS)


# ────────────────────────────────────────────────────────────────
# Rigify hierarchy fix (from GameRigTools pattern)
# ────────────────────────────────────────────────────────────────

def _find_deform_equivalent(bone_name, edit_bones):
    """Find the DEF- equivalent of an ORG- or other bone."""
    candidate = bone_name.replace("ORG-", "DEF-")
    found = edit_bones.get(candidate)
    if found and found.use_deform:
        return found
    return None


def _fix_rigify_hierarchy(edit_bones):
    """
    For each deform bone whose parent is NOT a deform bone,
    walk up parent_recursive to find the nearest deform ancestor.
    This creates a clean deform-only hierarchy from Rigify's mixed one.
    """
    fixed = 0
    for bone in list(edit_bones):
        if not bone.use_deform:
            continue
        if not bone.parent:
            continue
        if bone.parent.use_deform:
            continue

        # Walk up to find nearest deform ancestor
        new_parent = None
        for ancestor in bone.parent_recursive:
            if ancestor.use_deform:
                new_parent = ancestor
                break
            # Also check DEF- equivalent
            equiv = _find_deform_equivalent(ancestor.name, edit_bones)
            if equiv and equiv.name != bone.name:
                new_parent = equiv
                break

        if new_parent and new_parent != bone.parent:
            bone.parent = new_parent
            fixed += 1

    return fixed


# ────────────────────────────────────────────────────────────────
# Core operator
# ────────────────────────────────────────────────────────────────

class B2G_OT_prepare_armature(bpy.types.Operator):
    """Create a Godot-compatible game rig from the selected armature"""
    bl_idname = "b2g.prepare_armature"
    bl_label = "Prepare Armature (Godot)"
    bl_description = (
        "Duplicate the selected armature, strip non-deform bones, "
        "fix hierarchy, sanitize names, classify NSFW bones, "
        "and constrain to source for real-time preview"
    )
    bl_options = {'REGISTER', 'UNDO'}

    opt_rigify_hierarchy_fix: bpy.props.BoolProperty(
        name="Rigify Hierarchy Fix",
        description="Fix DEF- bone parenting for Rigify rigs",
        default=True,
    )
    opt_bind_meshes: bpy.props.BoolProperty(
        name="Rebind Meshes",
        description="Update armature modifiers on bound meshes to point to the game rig",
        default=True,
    )
    opt_parent_meshes: bpy.props.BoolProperty(
        name="Parent Meshes to Game Rig",
        description="Re-parent bound meshes to the new game rig",
        default=True,
    )
    opt_bake_to_nla: bpy.props.BoolProperty(
        name="Bake Current Action to NLA",
        description="Bake the current action as an NLA strip on the game rig",
        default=False,
    )
    opt_nsfw_collection_name: bpy.props.StringProperty(
        name="NSFW Collection Name",
        description="Name for the bone collection containing NSFW bones",
        default="NSFW",
    )
    opt_game_rig_name: bpy.props.StringProperty(
        name="Game Rig Name",
        description="Name for the generated game rig armature",
        default="",
    )
    opt_disconnect_bones: bpy.props.BoolProperty(
        name="Disconnect Bones",
        description="Disconnect all bones (important for Godot compatibility)",
        default=True,
    )
    opt_preserve_animated_non_deform: bpy.props.BoolProperty(
        name="Keep Animated Non-Deform",
        description="Preserve non-deform bones referenced by animation data",
        default=True,
    )
    opt_preserve_heel_helpers: bpy.props.BoolProperty(
        name="Keep Heel/Foot Helpers",
        description="Preserve helper chains used by boots/high-heel style rigs",
        default=True,
    )

    def invoke(self, context, event):
        # Auto-fill game rig name from selected armature
        if context.active_object and context.active_object.type == 'ARMATURE':
            self.opt_game_rig_name = context.active_object.name + "_game"
        return context.window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="Game Rig Settings", icon='ARMATURE_DATA')
        box.prop(self, "opt_game_rig_name", text="Name")
        box.prop(self, "opt_rigify_hierarchy_fix")
        box.prop(self, "opt_disconnect_bones")
        box.prop(self, "opt_preserve_animated_non_deform")
        box.prop(self, "opt_preserve_heel_helpers")

        box2 = layout.box()
        box2.label(text="Binding", icon='CONSTRAINT_BONE')
        box2.prop(self, "opt_bind_meshes")
        if self.opt_bind_meshes:
            box2.prop(self, "opt_parent_meshes")

        box3 = layout.box()
        box3.label(text="Animation", icon='ACTION')
        box3.prop(self, "opt_bake_to_nla")

        box4 = layout.box()
        box4.label(text="NSFW Classification", icon='HIDE_OFF')
        box4.prop(self, "opt_nsfw_collection_name", text="Collection")

    def execute(self, context):
        source_arm = context.active_object
        if not source_arm or source_arm.type != 'ARMATURE':
            self.report({'WARNING'}, "Select an armature first")
            return {'CANCELLED'}

        try:
            game_rig = self._prepare(context, source_arm)
            self.report(
                {'INFO'},
                f"Game rig created: {game_rig.name} "
                f"({len(game_rig.data.bones)} bones)"
            )
            return {'FINISHED'}
        except Exception as e:
            log(f"  ERROR in Prepare Armature: {e}")
            self.report({'ERROR'}, f"Prepare Armature failed: {e}")
            return {'CANCELLED'}

    def _prepare(self, context, source_arm):
        """Main pipeline."""
        ensure_object_mode()
        scene = context.scene

        # Collect bound meshes BEFORE duplication
        all_meshes = [o for o in scene.objects if o.type == 'MESH']
        bound_meshes = _bound_meshes_for_armature(all_meshes, source_arm)
        log(f"  Source: {source_arm.name} | Bound meshes: {len(bound_meshes)}")

        # ══════════════════════════════════════════════════════
        # STEP 1: Duplicate armature
        # ══════════════════════════════════════════════════════
        log("=== STEP 1: Duplicate armature ===")
        game_rig = self._duplicate_armature(context, source_arm)

        # ══════════════════════════════════════════════════════
        # STEP 2: Rigify hierarchy fix
        # ══════════════════════════════════════════════════════
        if self.opt_rigify_hierarchy_fix:
            log("=== STEP 2: Rigify hierarchy fix ===")
            select_only(game_rig)
            bpy.ops.object.mode_set(mode='EDIT')
            fixed = _fix_rigify_hierarchy(game_rig.data.edit_bones)
            bpy.ops.object.mode_set(mode='OBJECT')
            log(f"  Fixed {fixed} bone parent relationships")

        # ══════════════════════════════════════════════════════
        # STEP 3: Strip non-deform bones
        # ══════════════════════════════════════════════════════
        log("=== STEP 3: Strip non-deform bones ===")
        stripped, protected = self._strip_non_deform(game_rig, bound_meshes)
        log(
            f"  Stripped {stripped} non-deform bones "
            f"(protected: {protected})"
        )

        # ══════════════════════════════════════════════════════
        # STEP 4: Classify NSFW bones
        # ══════════════════════════════════════════════════════
        log("=== STEP 4: Classify NSFW bones ===")
        nsfw_count = self._classify_nsfw_bones(game_rig)
        log(f"  NSFW bones classified: {nsfw_count}")

        # ══════════════════════════════════════════════════════
        # STEP 5: Clean bone names
        # ══════════════════════════════════════════════════════
        log("=== STEP 5: Clean bone names ===")
        rename_map = self._clean_bone_names(game_rig)
        log(f"  Renamed {len(rename_map)} bones")

        # ══════════════════════════════════════════════════════
        # STEP 6: Disconnect bones + set bone properties
        # ══════════════════════════════════════════════════════
        if self.opt_disconnect_bones:
            log("=== STEP 6: Disconnect bones ===")
            self._disconnect_and_clean_bones(game_rig)

        # ══════════════════════════════════════════════════════
        # STEP 7: Ensure root bone
        # ══════════════════════════════════════════════════════
        log("=== STEP 7: Ensure root bone ===")
        ensure_root(game_rig)

        # ══════════════════════════════════════════════════════
        # STEP 8: Constrain game rig → source rig
        # ══════════════════════════════════════════════════════
        log("=== STEP 8: Constrain to source ===")
        constrained = self._constrain_to_source(game_rig, source_arm, rename_map)
        log(f"  Constrained {constrained} bones")

        # ══════════════════════════════════════════════════════
        # STEP 9: Rebind meshes
        # ══════════════════════════════════════════════════════
        if self.opt_bind_meshes and bound_meshes:
            log("=== STEP 9: Rebind meshes ===")
            rebound = self._rebind_meshes(
                bound_meshes, source_arm, game_rig, rename_map
            )
            log(f"  Rebound {rebound} meshes")

        # ══════════════════════════════════════════════════════
        # STEP 10: Bake to NLA (optional)
        # ══════════════════════════════════════════════════════
        if self.opt_bake_to_nla:
            log("=== STEP 10: Bake to NLA ===")
            self._bake_to_nla(context, game_rig)

        # Clean up animation data from source copy
        game_rig.animation_data_clear()
        game_rig.data.animation_data_clear()

        ensure_object_mode()
        deselect_all()
        game_rig.select_set(True)
        context.view_layer.objects.active = game_rig

        log("=== Prepare Armature DONE ===")
        return game_rig

    # ────────────────────────────────────────────────────────────
    # Step implementations
    # ────────────────────────────────────────────────────────────

    def _duplicate_armature(self, context, source_arm):
        """Duplicate armature into B2G_GAME_RIG collection."""
        scene = context.scene
        col = bpy.data.collections.get("B2G_GAME_RIG")
        if not col:
            col = bpy.data.collections.new("B2G_GAME_RIG")
        if scene.collection.children.get(col.name) is None:
            scene.collection.children.link(col)

        # Remove previous game rig if it exists
        name = self.opt_game_rig_name or (source_arm.name + "_game")
        existing = bpy.data.objects.get(name)
        if existing:
            bpy.data.objects.remove(existing, do_unlink=True)

        game_rig = source_arm.copy()
        game_rig.data = source_arm.data.copy()
        game_rig.name = name
        game_rig.data.name = name + "_data"
        game_rig.display_type = 'SOLID'
        game_rig.show_in_front = True

        col.objects.link(game_rig)
        log(f"  Created: {game_rig.name} in {col.name}")
        return game_rig

    def _strip_non_deform(self, game_rig, bound_meshes=None):
        """Remove non-deform bones conservatively."""
        keep_names = determine_non_deform_keep_names(
            game_rig,
            bound_meshes=bound_meshes,
            preserve_animated=self.opt_preserve_animated_non_deform,
            preserve_weighted=True,
            preserve_heel_helpers=self.opt_preserve_heel_helpers,
            extra_keep_names={"root"},
        )

        select_only(game_rig)
        bpy.ops.object.mode_set(mode='EDIT')
        count = 0
        for bone in list(game_rig.data.edit_bones):
            if bone.use_deform:
                continue
            if bone.name in keep_names:
                continue
            if bone.children:
                continue
            game_rig.data.edit_bones.remove(bone)
            count += 1
        bpy.ops.object.mode_set(mode='OBJECT')
        return count, len(keep_names)

    def _classify_nsfw_bones(self, game_rig):
        """Move NSFW bones to a dedicated bone collection."""
        col_name = self.opt_nsfw_collection_name or "NSFW"

        select_only(game_rig)
        bpy.ops.object.mode_set(mode='EDIT')

        # Clear existing bone collections and create organized ones
        deform_col = game_rig.data.collections.get("Deform")
        if not deform_col:
            deform_col = game_rig.data.collections.new("Deform")
        deform_col.is_visible = True

        nsfw_col = game_rig.data.collections.get(col_name)
        if not nsfw_col:
            nsfw_col = game_rig.data.collections.new(col_name)
        nsfw_col.is_visible = True

        nsfw_count = 0
        for bone in game_rig.data.edit_bones:
            if _is_nsfw_bone(bone.name):
                nsfw_col.assign(bone)
                nsfw_count += 1
            else:
                deform_col.assign(bone)

        bpy.ops.object.mode_set(mode='OBJECT')
        return nsfw_count

    def _clean_bone_names(self, game_rig):
        """Strip DEF- prefix and sanitize for Godot."""
        rename_map = {}  # old_name → new_name

        select_only(game_rig)
        bpy.ops.object.mode_set(mode='EDIT')

        bones = list(game_rig.data.edit_bones)
        original_names = {b: b.name for b in bones}

        # Phase 1: temp names to avoid collisions
        for i, bone in enumerate(bones):
            bone.name = f"__B2G_PREP_{i}"

        # Phase 2: assign final names
        used = set()
        for bone in bones:
            raw = original_names[bone]

            # Strip Rigify DEF- prefix
            clean = raw
            if clean.startswith("DEF-"):
                clean = clean[4:]
            elif clean.startswith("DEF_"):
                clean = clean[4:]

            # Godot sanitize
            clean = _sanitize_godot_name(clean)
            if not clean:
                clean = "_"

            # Deduplicate
            unique = clean
            n = 1
            while unique in used:
                unique = f"{clean}_{n}"
                n += 1
            used.add(unique)

            bone.name = unique
            if unique != raw:
                rename_map[raw] = unique

        bpy.ops.object.mode_set(mode='OBJECT')
        return rename_map

    def _disconnect_and_clean_bones(self, game_rig):
        """Disconnect all bones and set clean properties for game export."""
        select_only(game_rig)
        bpy.ops.object.mode_set(mode='EDIT')

        for bone in game_rig.data.edit_bones:
            bone.use_connect = False
            bone.bbone_segments = 1
            bone.use_inherit_rotation = True
            bone.use_local_location = True
            bone.inherit_scale = 'FULL'
            # Clear custom properties
            bone.id_properties_clear()

        bpy.ops.object.mode_set(mode='POSE')

        for pbone in game_rig.pose.bones:
            pbone.custom_shape = None
            # Unlock transforms
            pbone.lock_location = (False, False, False)
            pbone.lock_rotation = (False, False, False)
            pbone.lock_rotation_w = False
            pbone.lock_scale = (False, False, False)
            # Remove existing constraints
            for con in list(pbone.constraints):
                pbone.constraints.remove(con)

        bpy.ops.object.mode_set(mode='OBJECT')

        # Clear object-level custom properties
        game_rig.id_properties_clear()
        game_rig.data.id_properties_clear()

    def _constrain_to_source(self, game_rig, source_arm, rename_map):
        """Add Copy Location + Copy Rotation constraints to source rig."""
        # Build reverse map: new_name → old_name
        reverse_map = {v: k for k, v in rename_map.items()}

        select_only(game_rig)
        bpy.ops.object.mode_set(mode='POSE')

        constrained = 0
        source_bone_names = {b.name for b in source_arm.data.bones}

        for pbone in game_rig.pose.bones:
            # Find matching source bone
            source_name = reverse_map.get(pbone.name, pbone.name)

            # Try with DEF- prefix if not found
            if source_name not in source_bone_names:
                candidate = f"DEF-{source_name}"
                if candidate in source_bone_names:
                    source_name = candidate

            if source_name not in source_bone_names:
                continue

            # Skip root (no source equivalent)
            if pbone.name == "root":
                continue

            # Copy Location
            con_loc = pbone.constraints.new('COPY_LOCATION')
            con_loc.name = "B2G_CopyLoc"
            con_loc.target = source_arm
            con_loc.subtarget = source_name

            # Copy Rotation
            con_rot = pbone.constraints.new('COPY_ROTATION')
            con_rot.name = "B2G_CopyRot"
            con_rot.target = source_arm
            con_rot.subtarget = source_name

            constrained += 1

        bpy.ops.object.mode_set(mode='OBJECT')
        return constrained

    def _rebind_meshes(self, meshes, source_arm, game_rig, rename_map):
        """Rebind meshes to the game rig and rename vertex groups."""
        rebound = 0
        for mesh in meshes:
            # Update armature modifiers
            for mod in mesh.modifiers:
                if mod.type == 'ARMATURE' and mod.object == source_arm:
                    mod.object = game_rig
                    rebound += 1

            # Re-parent mesh
            if self.opt_parent_meshes:
                world = mesh.matrix_world.copy()
                mesh.parent = game_rig
                mesh.parent_type = 'OBJECT'
                mesh.parent_bone = ""
                mesh.matrix_world = world

            # Rename vertex groups to match new bone names
            for vg in mesh.vertex_groups:
                if vg.name in rename_map:
                    vg.name = rename_map[vg.name]

        return rebound

    def _bake_to_nla(self, context, game_rig):
        """Bake current animation to NLA strip."""
        select_only(game_rig)
        try:
            bpy.ops.object.mode_set(mode='POSE')
            bpy.ops.pose.select_all(action='SELECT')

            frame_start = int(context.scene.frame_start)
            frame_end = int(context.scene.frame_end)

            bpy.ops.nla.bake(
                frame_start=frame_start,
                frame_end=frame_end,
                step=1,
                only_selected=False,
                visual_keying=True,
                clear_constraints=False,
                clear_parents=False,
                use_current_action=True,
                clean_curves=True,
                bake_types={'POSE'},
            )
            log(f"  NLA baked: [{frame_start}-{frame_end}]")
        except Exception as e:
            log(f"  NLA bake failed: {e}")
        finally:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
