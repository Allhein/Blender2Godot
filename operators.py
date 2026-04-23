# ════════════════════════════════════════════════════════════════════
# B2G — operators.py
# Analyse, Smart Export, and Preview Bake operators.
# ════════════════════════════════════════════════════════════════════

import bpy
import os
from .utils import log, ensure_object_mode, deselect_all, _summarize_names
from .context_state import (
    capture_context_state, restore_context_state,
    mute_dynamic_simulation, restore_dynamic_simulation,
    capture_constraint_mute_state, set_constraint_mute_state,
    restore_constraint_mute_state,
    mute_scene_drivers, restore_scene_drivers,
)
from .analysis import (
    analyse_selection, collect_pipeline_targets,
    collect_helper_objects, derive_export_armatures,
)
from .snapshot import (
    snapshot_visual_state, snapshot_shape_key_values,
    restore_shape_key_values, restore_visual_state,
)
from .duplicate import duplicate_to_export_collection
from .outfit_state import (
    OUTFIT_STATE_SOURCE_ITEMS, OUTFIT_TOKEN_PRESET_ITEMS,
    resolve_outfit_tokens, snapshot_outfit_toggle_state,
    build_outfit_token_state, include_hidden_token_meshes,
    apply_outfit_toggle_state, diagnose_outfit_visibility_conflicts,
    normalize_outfit_visibility_from_panel,
    ensure_collection_export_visibility,
)
from .strip_clean import (
    strip_constraints, strip_all_drivers,
    clean_rig, sanitize_armature_animation_for_export,
    freeze_shape_keys, normalize_skin_bindings,
    remove_unused_vertex_groups, delete_zero_weight_deform_bones,
)
from .armature_ops import (
    merge_armatures, ensure_root, sanitize_bone_names_godot4,
    apply_pose_as_rest, apply_transforms, apply_armature_to_meshes,
    bake_armatures_visual, bake_objects_visual, bake_shape_keys_animation,
    _bound_meshes_for_armature, ensure_armature_parent_for_skinned_meshes,
    freeze_bone_parented_transforms,
)
from .mesh_ops import apply_non_armature_modifiers, clean_mesh, apply_armature_modifier_safe
from .material_bake import bake_materials_for_object
from .export_glb import export_glb
from .presets import (
    EXPORT_PRESET_ITEMS, EXPORT_PRESET_VALUES, PRESET_OPTION_KEYS,
    _preset_summary_text, _on_export_preset_changed,
    _on_reset_to_preset, _on_save_as_custom,
)


# ────────────────────────────────────────────────────────────────
# Global analysis result
# ────────────────────────────────────────────────────────────────

_last_analysis = None

def get_last_analysis():
    return _last_analysis


# ────────────────────────────────────────────────────────────────
# Post-export cleanup (GPU crash mitigation) + B2G_REVIEW
# ────────────────────────────────────────────────────────────────

def _free_gpu_buffers_on_collection(col):
    """Free GPU texture buffers for all mesh objects in a collection."""
    freed = 0
    for obj in list(col.objects):
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or not mat.use_nodes or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    try:
                        node.image.buffers_free()
                        freed += 1
                    except Exception:
                        pass
    return freed


def _cleanup_export_collection(keep_review=False):
    """Clean up B2G_EXPORT after GLB export.

    If *keep_review* is True the objects are moved into a **B2G_REVIEW**
    collection instead of being deleted, so the user can inspect exactly
    what was exported without re-importing the .glb.  GPU image buffers
    are freed in both cases to prevent NVIDIA driver crashes.

    If *keep_review* is False (default) the objects are deleted entirely.
    """
    col = bpy.data.collections.get("B2G_EXPORT")
    if not col:
        return

    ensure_object_mode()
    deselect_all()

    freed_images = _free_gpu_buffers_on_collection(col)

    if keep_review:
        # ── Move objects to B2G_REVIEW ──
        # Remove previous review if exists
        old_review = bpy.data.collections.get("B2G_REVIEW")
        if old_review:
            for obj in list(old_review.objects):
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except Exception:
                    pass
            try:
                bpy.data.collections.remove(old_review)
            except Exception:
                pass

        review_col = bpy.data.collections.new("B2G_REVIEW")
        bpy.context.scene.collection.children.link(review_col)

        # Move objects from EXPORT → REVIEW
        moved = 0
        for obj in list(col.objects):
            try:
                review_col.objects.link(obj)
                col.objects.unlink(obj)
                moved += 1
            except Exception:
                pass

        # Hide the review collection from render (viewport only)
        try:
            review_col.hide_render = True
        except Exception:
            pass

        # Remove empty export collection
        try:
            bpy.data.collections.remove(col)
        except Exception:
            pass

        log(
            f"  B2G_REVIEW: {moved} objects kept for inspection, "
            f"freed {freed_images} GPU image buffers"
        )
    else:
        # ── Delete everything ──
        removed_objects = 0
        for obj in list(col.objects):
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
                removed_objects += 1
            except Exception:
                pass
        try:
            bpy.data.collections.remove(col)
        except Exception:
            pass
        if removed_objects or freed_images:
            log(
                f"  Cleanup: removed {removed_objects} objects, "
                f"freed {freed_images} GPU image buffers"
            )


# ════════════════════════════════════════════════════════════════════
# ANALYSE
# ════════════════════════════════════════════════════════════════════

class B2G_OT_analyse(bpy.types.Operator):
    bl_idname = "b2g.analyse"
    bl_label = "Analyse Model"
    bl_description = "Scan selected objects"

    def execute(self, context):
        global _last_analysis
        _last_analysis = analyse_selection()
        for line in _last_analysis.summary_lines():
            log(line)
        self.report({'INFO'}, "Analysis done — see B2G panel")
        return {'FINISHED'}


# ════════════════════════════════════════════════════════════════════
# SMART EXPORT
# ════════════════════════════════════════════════════════════════════

class B2G_OT_export(bpy.types.Operator):
    bl_idname = "b2g.export"
    bl_label = "Smart Export → Godot 4"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")

    # ── Preset ──
    opt_export_preset: bpy.props.EnumProperty(
        name="Export Preset",
        description="Apply a ready-to-use export profile",
        items=EXPORT_PRESET_ITEMS,
        default='GODOT_GAME_RIG',
        update=_on_export_preset_changed,
    )
    opt_show_advanced: bpy.props.BoolProperty(
        name="Show Advanced Options",
        description="Display full manual controls",
        default=False,
    )
    opt_last_applied_preset: bpy.props.StringProperty(
        default="", options={'HIDDEN', 'SKIP_SAVE'},
    )
    opt_reset_to_preset: bpy.props.BoolProperty(
        name="Reset To Preset",
        description="Re-apply selected preset values",
        default=False,
        update=_on_reset_to_preset,
        options={'SKIP_SAVE'},
    )
    opt_save_as_custom: bpy.props.BoolProperty(
        name="Save As Custom",
        description="Save current controls as Custom Saved preset (session)",
        default=False,
        update=_on_save_as_custom,
        options={'SKIP_SAVE'},
    )

    # ── Animation / Pose ──
    opt_bake_animation: bpy.props.BoolProperty(
        name="Bake Animation (full range)",
        description="Bake visual animation from scene start/end (OFF = bake current frame as rest pose)",
        default=True,
    )
    opt_use_rest_pose_armature: bpy.props.BoolProperty(
        name="Use Rest Pose (Armature)",
        description="Export armatures in rest pose (glTF exporter option)",
        default=False,
    )
    opt_export_apply_modifiers: bpy.props.BoolProperty(
        name="Apply Modifiers (glTF)",
        description="Apply mesh modifiers in glTF export",
        default=False,
    )
    opt_export_yup: bpy.props.BoolProperty(
        name="+Y Up", description="Export with +Y as up axis", default=True,
    )
    opt_export_animations: bpy.props.BoolProperty(
        name="Export Animations",
        description="Include animation data in GLB",
        default=True,
    )
    opt_export_skins: bpy.props.BoolProperty(
        name="Export Skins",
        description="Include armature skinning data",
        default=True,
    )
    opt_export_force_sampling: bpy.props.BoolProperty(
        name="Force Sampling",
        description="Sample animation curves for compatibility",
        default=True,
    )
    opt_export_morph: bpy.props.BoolProperty(
        name="Export Shape Keys (Morph)",
        description="Include morph targets / shape keys",
        default=True,
    )
    opt_export_morph_normal: bpy.props.BoolProperty(
        name="Export Morph Normals",
        description="Include normal deltas for morph targets",
        default=False,
    )
    opt_export_morph_tangent: bpy.props.BoolProperty(
        name="Export Morph Tangents",
        description="Include tangent deltas for morph targets",
        default=False,
    )
    opt_force_active_actions: bpy.props.BoolProperty(
        name="Use Active Actions Mode",
        description="Force export_animation_mode=ACTIVE_ACTIONS when available",
        default=True,
    )
    opt_export_nla_strips: bpy.props.BoolProperty(
        name="Export NLA Strips",
        description="Include NLA strips in animation export",
        default=False,
    )
    opt_export_nla_merged_name: bpy.props.StringProperty(
        name="NLA Merged Name",
        description="Merged animation name when NLA strips are used",
        default="Animation",
    )
    opt_unmute_constraints_for_bake: bpy.props.BoolProperty(
        name="Unmute Constraints For Bake",
        description="Temporarily unmute constraints on duplicate armatures before visual bake",
        default=False,
    )
    opt_use_anim_utils_bake: bpy.props.BoolProperty(
        name="Use anim_utils Bake Backend",
        description="Prefer anim_utils.bake_action_objects for robust complex rig baking (fallback to nla.bake)",
        default=True,
    )

    # ── Materials ──
    opt_bake_materials: bpy.props.BoolProperty(
        name="Bake Materials (PBR)", default=True,
        description="Convert all materials to baked PBR textures (BaseColor, ORM, Normal)",
    )

    # ── Rig ──
    opt_clean_rig: bpy.props.BoolProperty(
        name="Remove Control Bones", default=True,
        description="Remove non-deform bones",
    )
    opt_preserve_animated_non_deform: bpy.props.BoolProperty(
        name="Keep Animated Non-Deform Bones",
        default=True,
        description="Preserve non-deform bones referenced by animation to avoid bake drift on complex rigs",
    )
    opt_preserve_heel_helpers: bpy.props.BoolProperty(
        name="Keep Heel/Foot Helpers",
        default=True,
        description="Protect heel/foot helper chains (boot/high-heel setups) during rig cleanup",
    )
    opt_merge_armatures: bpy.props.BoolProperty(
        name="Merge Armatures", default=True,
        description="Join all armatures into one Skeleton3D",
    )
    opt_apply_armature: bpy.props.BoolProperty(
        name="Apply Armature Modifier", default=False,
        description="Freeze mesh deformation",
    )
    opt_godot_bone_names: bpy.props.BoolProperty(
        name="Sanitize Bone Names", default=True,
        description="Rename bones for Godot 4 Skeleton3D",
    )

    # ── Mesh ──
    opt_keep_review_copy: bpy.props.BoolProperty(
        name="Keep Review Copy",
        description=(
            "After export, keep the processed objects in a B2G_REVIEW collection "
            "for quick visual inspection without importing the .glb"
        ),
        default=True,
    )
    opt_apply_non_armature_mods: bpy.props.BoolProperty(
        name="Apply Non-Armature Modifiers", default=True,
        description="Apply Shrinkwrap, Lattice, SurfaceDeform, etc. before export (fixes SmutBase deformations)",
    )
    opt_freeze_shape_keys: bpy.props.BoolProperty(
        name="Freeze Shape Keys", default=False,
        description="Collapse shape keys to current values",
    )
    opt_remove_unused_vgroups: bpy.props.BoolProperty(
        name="Remove Unused Vertex Groups", default=True,
        description="Delete vertex groups with no weight from export meshes",
    )
    opt_remove_zero_weight_bones: bpy.props.BoolProperty(
        name="Delete Zero-Weight Deform Bones", default=False,
        description="Delete deform bones with no weighted vertices",
    )
    opt_preserve_blend_shapes: bpy.props.BoolProperty(
        name="Preserve Blend Shapes", default=True,
        description="Keep shape keys safe during cleanup and force morph export",
    )
    opt_outfit_state_source: bpy.props.EnumProperty(
        name="Outfit State Source",
        description="Choose whether outfit state comes from panel properties or manual visibility",
        items=OUTFIT_STATE_SOURCE_ITEMS,
        default='PANEL',
    )
    opt_outfit_token_preset: bpy.props.EnumProperty(
        name="Outfit Token Preset",
        description="Token profile used to detect outfit-related properties and meshes",
        items=OUTFIT_TOKEN_PRESET_ITEMS,
        default='SMUTBASE',
    )
    opt_outfit_custom_tokens: bpy.props.StringProperty(
        name="Custom Outfit Tokens",
        description="Comma-separated tokens when preset is Custom",
        default="",
    )

    def _apply_selected_preset(self):
        values = EXPORT_PRESET_VALUES.get(self.opt_export_preset, {})
        for key, value in values.items():
            if hasattr(self, key):
                setattr(self, key, value)

    def _capture_current_preset_values(self):
        captured = {}
        for key in PRESET_OPTION_KEYS:
            if hasattr(self, key):
                captured[key] = getattr(self, key)
        return captured

    def _normalize_conflicting_options(self):
        notes = []

        if self.opt_preserve_blend_shapes and self.opt_freeze_shape_keys:
            self.opt_freeze_shape_keys = False
            notes.append("Preserve Blend Shapes overrides Freeze Shape Keys")

        if self.opt_preserve_blend_shapes and self.opt_apply_armature:
            self.opt_apply_armature = False
            notes.append("Preserve Blend Shapes disabled Apply Armature Modifier")

        if self.opt_export_nla_strips and self.opt_force_active_actions:
            self.opt_force_active_actions = False
            notes.append("Export NLA Strips disabled Active Actions mode")

        if not self.opt_export_animations and self.opt_bake_animation:
            self.opt_bake_animation = False
            notes.append("Export Animations OFF disabled Bake Animation")

        if not self.opt_export_animations and self.opt_export_nla_strips:
            self.opt_export_nla_strips = False
            notes.append("Export Animations OFF disabled Export NLA Strips")

        if self.opt_apply_armature and self.opt_export_skins:
            self.opt_export_skins = False
            notes.append("Apply Armature Modifier disabled Export Skins")

        if not self.opt_export_morph:
            if self.opt_export_morph_normal:
                self.opt_export_morph_normal = False
                notes.append("Export Morph OFF disabled Morph Normals")
            if self.opt_export_morph_tangent:
                self.opt_export_morph_tangent = False
                notes.append("Export Morph OFF disabled Morph Tangents")

        return notes

    def execute(self, context):
        state = capture_context_state(context)
        muted_state = []
        constraint_state = []
        driver_state = []
        try:
            ensure_object_mode()
            scene = context.scene

            if self.opt_last_applied_preset != self.opt_export_preset:
                self._apply_selected_preset()
                self.opt_last_applied_preset = self.opt_export_preset

            for note in self._normalize_conflicting_options():
                log(f"  Option normalized: {note}")

            if hasattr(scene, "b2g_outfit_state_source"):
                scene.b2g_outfit_state_source = self.opt_outfit_state_source
            if hasattr(scene, "b2g_outfit_token_preset"):
                scene.b2g_outfit_token_preset = self.opt_outfit_token_preset
            if hasattr(scene, "b2g_outfit_custom_tokens"):
                scene.b2g_outfit_custom_tokens = self.opt_outfit_custom_tokens

            log(f"  Export preset: {self.opt_export_preset}")

            orig_armatures, orig_meshes = collect_pipeline_targets(
                context.selected_objects
            )
            if not orig_armatures and not orig_meshes:
                self.report({'WARNING'}, "Nothing selected!")
                return {'CANCELLED'}

            sel_armatures = [
                o for o in context.selected_objects if o.type == 'ARMATURE'
            ]
            sel_meshes = [
                o for o in context.selected_objects if o.type == 'MESH'
            ]
            add_arms = len(orig_armatures) - len(sel_armatures)
            add_meshes = len(orig_meshes) - len(sel_meshes)
            if add_arms > 0 or add_meshes > 0:
                log(
                    f"  Auto-included dependencies: +{max(add_arms, 0)} armatures, "
                    f"+{max(add_meshes, 0)} meshes"
                )

            outfit_tokens = resolve_outfit_tokens(
                self.opt_outfit_token_preset,
                self.opt_outfit_custom_tokens,
            )
            outfit_snap = {}
            token_state = {t: False for t in outfit_tokens}
            if self.opt_outfit_state_source == 'PANEL':
                outfit_snap = snapshot_outfit_toggle_state(
                    orig_armatures + orig_meshes,
                    outfit_tokens,
                )
                token_state = build_outfit_token_state(outfit_snap, outfit_tokens)
                if outfit_snap:
                    added_hidden = include_hidden_token_meshes(
                        orig_meshes,
                        orig_armatures,
                        token_state,
                    )
                    if added_hidden:
                        log(
                            f"  PANEL mode included hidden token meshes: +{len(added_hidden)}"
                        )
                    warnings = diagnose_outfit_visibility_conflicts(
                        orig_armatures + orig_meshes,
                        token_state,
                    )
                    for msg in warnings:
                        log(f"  WARNING: {msg}")
                else:
                    log("  PANEL mode: no matching outfit properties found")
            else:
                log("  MANUAL_VISIBILITY mode: panel-driven outfit normalization disabled")

            export_orig_arms = derive_export_armatures(
                orig_armatures, orig_meshes, sel_armatures
            )
            eval_only_orig_arms = [
                a for a in orig_armatures if a not in set(export_orig_arms)
            ]
            if eval_only_orig_arms:
                log(
                    f"  Eval-only armatures: {len(eval_only_orig_arms)} "
                    f"[{_summarize_names(eval_only_orig_arms)}]"
                )

            orig_helpers = collect_helper_objects(orig_armatures, orig_meshes)
            if orig_helpers:
                log(
                    f"  Eval-only helpers: {len(orig_helpers)} "
                    f"[{_summarize_names(orig_helpers)}]"
                )

            current_frame = int(scene.frame_current)
            if self.opt_bake_animation:
                bake_start = int(scene.frame_start)
                bake_end = int(scene.frame_end)
            else:
                bake_start = current_frame
                bake_end = current_frame

            bake_dir = os.path.dirname(self.filepath)

            export_morph_effective = bool(self.opt_export_morph)
            if self.opt_preserve_blend_shapes and not export_morph_effective:
                export_morph_effective = True
                log("  Preserve Blend Shapes enabled: forcing Export Shape Keys ON")

            freeze_shape_keys_effective = bool(self.opt_freeze_shape_keys)
            if self.opt_preserve_blend_shapes and freeze_shape_keys_effective:
                freeze_shape_keys_effective = False
                log("  Preserve Blend Shapes enabled: Freeze Shape Keys ignored")

            if self.opt_preserve_blend_shapes and self.opt_apply_armature:
                log("  WARNING: Apply Armature Modifier may reduce Blend Shape fidelity")

            # ══════════════════════════════════════════════════════
            # PHASE 0 — Snapshot shape keys on ORIGINALS
            # ══════════════════════════════════════════════════════
            log("=== PHASE 0: Snapshot shape keys (originals) ===")
            shape_snap = (
                snapshot_shape_key_values(orig_meshes)
                if not self.opt_bake_animation
                else {}
            )

            muted_state = mute_dynamic_simulation(
                list(set(orig_armatures + orig_meshes + orig_helpers))
            )
            driver_state = mute_scene_drivers(
                scene,
                objects=list(set(orig_armatures + orig_meshes + orig_helpers)),
            )

            # ══════════════════════════════════════════════════════
            # PHASE 1 — Duplicate
            # ══════════════════════════════════════════════════════
            log("=== PHASE 1: Duplicate to B2G_EXPORT ===")
            armatures, meshes, helpers, col, orig_to_dup = (
                duplicate_to_export_collection(
                    orig_armatures, orig_meshes, orig_helpers
                )
            )
            export_arms = [
                orig_to_dup[a] for a in export_orig_arms if a in orig_to_dup
            ]

            fixed_export_col = ensure_collection_export_visibility(col)
            if fixed_export_col:
                log(
                    f"  Export collection visibility normalized: {fixed_export_col} flags"
                )

            if self.opt_outfit_state_source == 'PANEL' and outfit_snap:
                dup_toggle_snap = {
                    dup.name: outfit_snap.get(orig.name, {})
                    for orig, dup in orig_to_dup.items()
                }
                applied_toggles = apply_outfit_toggle_state(
                    armatures + meshes,
                    dup_toggle_snap,
                )
                if applied_toggles:
                    log(
                        f"  Outfit toggles normalized on duplicates: {applied_toggles} values"
                    )

                dup_token_state = build_outfit_token_state(
                    dup_toggle_snap,
                    outfit_tokens,
                )
                fixed_objs, fixed_flags = normalize_outfit_visibility_from_panel(
                    armatures + meshes,
                    dup_token_state,
                )
                if fixed_objs or fixed_flags:
                    log(
                        f"  PANEL visibility normalized on duplicates: {fixed_objs} objects, {fixed_flags} flags"
                    )

            # ══════════════════════════════════════════════════════
            # PHASE 2 — Visual bake armatures
            # ══════════════════════════════════════════════════════
            log("=== PHASE 2: Visual bake armatures ===")
            baked_arms = 0
            if armatures:
                if self.opt_unmute_constraints_for_bake:
                    constraint_state = capture_constraint_mute_state(armatures)
                    unmuted = set_constraint_mute_state(armatures, False)
                    if unmuted:
                        log(f"  Constraints unmuted for bake: {unmuted}")

                baked_arms = bake_armatures_visual(
                    armatures,
                    frame_start=bake_start,
                    frame_end=bake_end,
                    clear_constraints=False,
                    use_anim_utils_backend=self.opt_use_anim_utils_bake,
                )
                if baked_arms == 0:
                    self.report(
                        {'WARNING'},
                        "Visual armature bake failed on all armatures",
                    )
                    return {'CANCELLED'}

            constrained_objects = [
                obj for obj in (meshes + helpers)
                if getattr(obj, "constraints", None) and len(obj.constraints) > 0
            ]
            if constrained_objects:
                baked_objects = bake_objects_visual(
                    constrained_objects,
                    frame_start=bake_start,
                    frame_end=bake_end,
                    clear_constraints=True,
                )
                if baked_objects:
                    log(f"  Visual baked OBJECT transforms: {baked_objects}")

            # ── Freeze bone-parented meshes (hair, accessories) ──
            if armatures and meshes:
                frozen_count = freeze_bone_parented_transforms(meshes, armatures)
                if frozen_count:
                    log(f"  Froze {frozen_count} bone-parented mesh transforms (hair/accessories)")

            if armatures:
                strip_constraints(armatures)
                constraint_state = []

            # ══════════════════════════════════════════════════════
            # PHASE 3 — Driver cleanup + shape key restore/bake
            # ══════════════════════════════════════════════════════
            log("=== PHASE 3: Cleanup drivers + shape keys ===")
            strip_all_drivers(armatures, meshes)

            if self.opt_bake_animation:
                baked_sk = bake_shape_keys_animation(
                    orig_meshes, meshes, bake_start, bake_end
                )
                log(f"  Shape-key animation baked on {baked_sk} meshes")
                scene.frame_set(current_frame)
            else:
                restore_shape_key_values(meshes, shape_snap)

            # ══════════════════════════════════════════════════════
            # PHASE 4 — Apply pose as REST (static mode only)
            # ══════════════════════════════════════════════════════
            if export_arms and not self.opt_bake_animation:
                log("=== PHASE 4: Apply pose as REST ===")
                # 4A. Safely bake current armature pose into mesh vertices first
                # (Rebuilds shape keys perfectly without double transforms)
                for orig_mesh in list(meshes):
                    bound_arms = [mod.object for mod in orig_mesh.modifiers if mod.type == 'ARMATURE' and mod.object in export_arms]
                    if bound_arms:
                        new_mesh = apply_armature_modifier_safe(context, orig_mesh, bound_arms[0])
                        if new_mesh != orig_mesh:
                            meshes.remove(orig_mesh)
                            meshes.append(new_mesh)
                
                # 4B. Apply pose as rest on the armature, matching the newly baked meshes perfectly
                for arm in export_arms:
                    apply_pose_as_rest(arm)
                 
                 # The copied armature modifier will now exert 0 deformation, preventing breaks

            # ══════════════════════════════════════════════════════
            # PHASE 5 — Apply armature modifier (optional)
            # ══════════════════════════════════════════════════════
            if self.opt_apply_armature and meshes:
                log("=== PHASE 5: Apply armature modifier ===")
                apply_armature_to_meshes(meshes)

            # ══════════════════════════════════════════════════════
            # PHASE 5b — Apply non-armature modifiers (SmutBase fix)
            # ══════════════════════════════════════════════════════
            if self.opt_apply_non_armature_mods and meshes:
                log("=== PHASE 5b: Apply non-armature modifiers ===")
                for mesh in meshes:
                    apply_non_armature_modifiers(context, mesh)

            # ══════════════════════════════════════════════════════
            # PHASE 6 — Freeze shape keys (optional)
            # ══════════════════════════════════════════════════════
            if freeze_shape_keys_effective and meshes:
                log("=== PHASE 6: Freeze shape keys ===")
                for mesh in meshes:
                    freeze_shape_keys(mesh)

            # ══════════════════════════════════════════════════════
            # PHASE 7-8 — Rig cleanup and merge
            # ══════════════════════════════════════════════════════
            final_export_arms = []
            if export_arms:
                if self.opt_clean_rig:
                    log("=== PHASE 7: Clean control bones ===")
                    for arm in export_arms:
                        bound_for_clean = _bound_meshes_for_armature(meshes, arm)
                        clean_rig(
                            arm,
                            bound_meshes=bound_for_clean,
                            preserve_animated_non_deform=self.opt_preserve_animated_non_deform,
                            preserve_weighted_non_deform=True,
                            preserve_heel_helpers=self.opt_preserve_heel_helpers,
                            extra_keep_names={"root"},
                        )

                if self.opt_merge_armatures and len(export_arms) > 1:
                    log("=== PHASE 8: Merge armatures ===")
                    main_arm = merge_armatures(export_arms, meshes)
                    if main_arm:
                        final_export_arms = [main_arm]
                else:
                    final_export_arms = list(export_arms)

                for arm in final_export_arms:
                    pre_parent_fixes = ensure_armature_parent_for_skinned_meshes(
                        meshes, arm
                    )
                    if pre_parent_fixes:
                        log(
                            f"  Pre-transform skin parent fix: {arm.name} "
                            f"({pre_parent_fixes})"
                        )

                    apply_transforms(arm)
                    log("=== PHASE 8b: Root bone ===")
                    ensure_root(arm)
                    rename_map = {}
                    if self.opt_godot_bone_names:
                        log("=== PHASE 8c: Bone names ===")
                        rename_map = sanitize_bone_names_godot4(arm)

                    renamed_groups, fixed_mods, fixed_parents = (
                        normalize_skin_bindings(meshes, arm, rename_map=rename_map)
                    )
                    if renamed_groups or fixed_mods or fixed_parents:
                        log(
                            f"  Skin normalized: {arm.name} "
                            f"(vgroups: {renamed_groups}, modifiers: {fixed_mods}, "
                            f"parents: {fixed_parents})"
                        )

                    bound_meshes = _bound_meshes_for_armature(meshes, arm)
                    if self.opt_remove_unused_vgroups and bound_meshes:
                        removed_groups = remove_unused_vertex_groups(bound_meshes)
                        if removed_groups:
                            log(f"  Removed unused vertex groups: {removed_groups}")

                    if self.opt_remove_zero_weight_bones and bound_meshes:
                        removed_bones, removed_groups = (
                            delete_zero_weight_deform_bones(
                                arm, bound_meshes, keep_names={"root"},
                            )
                        )
                        if removed_bones or removed_groups:
                            log(
                                f"  Removed zero-weight data: {arm.name} "
                                f"(bones: {removed_bones}, vgroups: {removed_groups})"
                            )

                log("=== PHASE 8d: Validate animation targets ===")
                for arm in final_export_arms:
                    removed_tracks, removed_curves = (
                        sanitize_armature_animation_for_export(
                            arm, keep_animation=self.opt_bake_animation,
                        )
                    )
                    if removed_tracks or removed_curves:
                        log(
                            f"  Animation sanitized: {arm.name} "
                            f"(tracks: {removed_tracks}, fcurves: {removed_curves})"
                        )

                if len(final_export_arms) == 1:
                    _, fixed_mods, fixed_parents = normalize_skin_bindings(
                        meshes, final_export_arms[0]
                    )
                    if fixed_mods or fixed_parents:
                        log(
                            f"  Final skin bind fix: {final_export_arms[0].name} "
                            f"(modifiers: {fixed_mods}, parents: {fixed_parents})"
                        )

                parent_fixes = 0
                if len(final_export_arms) == 1:
                    parent_fixes += ensure_armature_parent_for_skinned_meshes(
                        meshes, final_export_arms[0]
                    )
                elif len(final_export_arms) > 1:
                    parent_fixes += ensure_armature_parent_for_skinned_meshes(
                        meshes, None
                    )
                if parent_fixes:
                    log(
                        f"  Armature parent normalized for skinned meshes: {parent_fixes}"
                    )

            # ══════════════════════════════════════════════════════
            # PHASE 9 — Bake materials (PBR per-channel)
            # ══════════════════════════════════════════════════════
            if self.opt_bake_materials and meshes:
                log("=== PHASE 9: Material bake (PBR) ===")
                for mesh in meshes:
                    bake_materials_for_object(mesh, bake_dir)

            # ══════════════════════════════════════════════════════
            # PHASE 10 — Clean meshes
            # ══════════════════════════════════════════════════════
            log("=== PHASE 10: Clean meshes ===")
            for mesh in meshes:
                clean_mesh(mesh, preserve_shape_keys=self.opt_preserve_blend_shapes)

            # ══════════════════════════════════════════════════════
            # PHASE 11 — Export GLB
            # ══════════════════════════════════════════════════════
            log("=== PHASE 11: Export GLB ===")
            deselect_all()
            all_export = list(meshes) + list(final_export_arms)
            if not all_export:
                self.report({'WARNING'}, "Nothing exportable after bake")
                return {'CANCELLED'}
            for obj in all_export:
                try:
                    obj.select_set(True)
                except Exception:
                    pass

            # Final guard: ensure glTF sees skinned meshes parented to their skin armature.
            pre_export_parent_fixes = 0
            if len(final_export_arms) == 1:
                pre_export_parent_fixes = ensure_armature_parent_for_skinned_meshes(
                    meshes, final_export_arms[0]
                )
            elif len(final_export_arms) > 1:
                pre_export_parent_fixes = ensure_armature_parent_for_skinned_meshes(
                    meshes, None
                )
            if pre_export_parent_fixes:
                log(
                    f"  Pre-export armature parent fix: {pre_export_parent_fixes}"
                )

            export_nla_effective = bool(self.opt_export_nla_strips)
            force_active_effective = bool(self.opt_force_active_actions)
            export_animation_mode = None
            if self.opt_export_animations:
                if export_nla_effective:
                    nla_count = 0
                    for arm in final_export_arms:
                        ad = getattr(arm, "animation_data", None)
                        nla_count += len(ad.nla_tracks) if ad else 0
                    if nla_count == 0:
                        export_nla_effective = False
                        force_active_effective = True
                        log(
                            "  Export NLA Strips requested but no NLA tracks found; falling back to ACTIVE_ACTIONS"
                        )

                if export_nla_effective:
                    export_animation_mode = 'NLA_TRACKS'
                elif force_active_effective:
                    export_animation_mode = 'ACTIVE_ACTIONS'

            export_glb(
                self.filepath,
                use_rest_pose_armature=self.opt_use_rest_pose_armature,
                export_apply_modifiers=self.opt_export_apply_modifiers,
                export_yup=self.opt_export_yup,
                export_animations=self.opt_export_animations,
                export_skins=self.opt_export_skins,
                export_force_sampling=self.opt_export_force_sampling,
                export_morph=export_morph_effective,
                export_morph_normal=self.opt_export_morph_normal,
                export_morph_tangent=self.opt_export_morph_tangent,
                force_active_actions=force_active_effective,
                export_nla_strips=export_nla_effective,
                export_nla_strips_merged_animation_name=self.opt_export_nla_merged_name,
                export_animation_mode=export_animation_mode,
            )
            self.report(
                {'INFO'},
                f"B2G 0.22.0 Export complete "
                f"({len(final_export_arms)} armatures, {len(meshes)} meshes)",
            )
            log("=== DONE ===")

            # Clean up B2G_EXPORT to free GPU VRAM before viewport redraw
            log("=== POST-EXPORT: Cleanup ===")
            _cleanup_export_collection(keep_review=self.opt_keep_review_copy)

            return {'FINISHED'}
        except Exception as e:
            log(f"  ERROR during export: {e}")
            self.report({'ERROR'}, f"B2G failed: {e}")
            return {'CANCELLED'}
        finally:
            # Safety net: clean up even on error to prevent GPU crashes
            _cleanup_export_collection(keep_review=getattr(self, 'opt_keep_review_copy', False))
            restore_constraint_mute_state(constraint_state)
            restore_dynamic_simulation(muted_state)
            restore_scene_drivers(driver_state)
            restore_context_state(context, state)

    def invoke(self, context, event):
        if self.opt_last_applied_preset != self.opt_export_preset:
            self._apply_selected_preset()
            self.opt_last_applied_preset = self.opt_export_preset

        scene = context.scene
        if hasattr(scene, "b2g_outfit_state_source"):
            self.opt_outfit_state_source = scene.b2g_outfit_state_source
        if hasattr(scene, "b2g_outfit_token_preset"):
            self.opt_outfit_token_preset = scene.b2g_outfit_token_preset
        if hasattr(scene, "b2g_outfit_custom_tokens"):
            self.opt_outfit_custom_tokens = scene.b2g_outfit_custom_tokens

        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        layout = self.layout

        preset_box = layout.box()
        preset_box.label(text="Preset", icon='PRESET')
        preset_box.prop(self, "opt_export_preset")
        preset_box.prop(self, "opt_show_advanced")
        row = preset_box.row(align=True)
        row.prop(self, "opt_reset_to_preset", text="Reset", icon='FILE_REFRESH')
        row.prop(self, "opt_save_as_custom", text="Save As Custom", icon='BOOKMARKS')
        preset_box.label(
            text=_preset_summary_text(self.opt_export_preset), icon='INFO',
        )
        if self.opt_export_preset == 'CUSTOM_SAVED':
            preset_box.label(
                text="Custom Saved exists only in this Blender session.",
                icon='INFO',
            )

        if not self.opt_show_advanced:
            quick = layout.box()
            quick.label(text="Quick Controls", icon='TOOL_SETTINGS')
            quick.prop(self, "opt_outfit_state_source")
            if self.opt_outfit_state_source == 'PANEL':
                quick.prop(self, "opt_outfit_token_preset")
                if self.opt_outfit_token_preset == 'CUSTOM':
                    quick.prop(self, "opt_outfit_custom_tokens")
            quick.prop(self, "opt_bake_animation")
            quick.prop(self, "opt_bake_materials")
            quick.prop(self, "opt_preserve_blend_shapes")
            quick.prop(self, "opt_apply_non_armature_mods")
            quick.prop(self, "opt_keep_review_copy")
            quick.prop(self, "opt_use_rest_pose_armature")
            quick.prop(self, "opt_export_animations")
            quick.prop(self, "opt_export_morph")
            quick.prop(self, "opt_unmute_constraints_for_bake")
            quick.prop(self, "opt_use_anim_utils_bake")
            quick.label(
                text="Enable Advanced Options for full manual control.",
                icon='INFO',
            )
            return

        box = layout.box()
        box.label(text="Animation / Pose", icon='ANIM')
        box.prop(self, "opt_bake_animation")
        box.prop(self, "opt_use_rest_pose_armature")
        box.prop(self, "opt_export_animations")
        if self.opt_export_animations:
            box.prop(self, "opt_force_active_actions")
            box.prop(self, "opt_export_nla_strips")
            if self.opt_export_nla_strips:
                box.prop(self, "opt_export_nla_merged_name")
        box.prop(self, "opt_unmute_constraints_for_bake")
        box.prop(self, "opt_use_anim_utils_bake")
        if not self.opt_bake_animation:
            box.label(
                text="Static: visual bake current frame -> rest pose", icon='INFO',
            )
        else:
            box.label(
                text="Animation: visual bake scene frame range", icon='INFO',
            )

        layout.separator()
        box_outfit = layout.box()
        box_outfit.label(text="Outfit Visibility", icon='HIDE_OFF')
        box_outfit.prop(self, "opt_outfit_state_source")
        box_outfit.prop(self, "opt_outfit_token_preset")
        if self.opt_outfit_token_preset == 'CUSTOM':
            box_outfit.prop(self, "opt_outfit_custom_tokens")

        layout.separator()
        box2 = layout.box()
        box2.label(text="Rig", icon='ARMATURE_DATA')
        box2.prop(self, "opt_clean_rig")
        sub = box2.column(align=True)
        sub.enabled = self.opt_clean_rig
        sub.prop(self, "opt_preserve_animated_non_deform")
        sub.prop(self, "opt_preserve_heel_helpers")
        box2.prop(self, "opt_merge_armatures")
        box2.prop(self, "opt_apply_armature")
        box2.prop(self, "opt_godot_bone_names")

        layout.separator()
        box3 = layout.box()
        box3.label(text="Mesh / Shape Keys", icon='MESH_DATA')
        box3.prop(self, "opt_apply_non_armature_mods")
        box3.prop(self, "opt_preserve_blend_shapes")
        box3.prop(self, "opt_freeze_shape_keys")
        box3.prop(self, "opt_remove_unused_vgroups")
        box3.prop(self, "opt_remove_zero_weight_bones")

        layout.separator()
        box4 = layout.box()
        box4.label(text="Materials", icon='MATERIAL')
        box4.prop(self, "opt_bake_materials")

        layout.separator()
        box5 = layout.box()
        box5.label(text="glTF Export", icon='EXPORT')
        box5.prop(self, "opt_export_apply_modifiers")
        box5.prop(self, "opt_export_yup")
        box5.prop(self, "opt_export_skins")
        box5.prop(self, "opt_export_force_sampling")
        box5.prop(self, "opt_export_morph")
        if self.opt_export_morph:
            box5.prop(self, "opt_export_morph_normal")
            box5.prop(self, "opt_export_morph_tangent")

        layout.separator()
        box6 = layout.box()
        box6.label(text="Review", icon='VIEWZOOM')
        box6.prop(self, "opt_keep_review_copy")


# ════════════════════════════════════════════════════════════════════
# BAKE POSE (preview, non-destructive)
# ════════════════════════════════════════════════════════════════════

class B2G_OT_bake_pose(bpy.types.Operator):
    bl_idname = "b2g.bake_pose"
    bl_label = "Preview Pose Bake"
    bl_description = (
        "Non-destructive: visual bake current frame to B2G_EXPORT duplicates"
    )

    def execute(self, context):
        state = capture_context_state(context)
        muted_state = []
        driver_state = []
        try:
            ensure_object_mode()
            armatures, meshes = collect_pipeline_targets(
                context.selected_objects
            )
            if not armatures:
                self.report({'WARNING'}, "No armatures selected!")
                return {'CANCELLED'}

            sel_armatures = [
                o for o in context.selected_objects if o.type == 'ARMATURE'
            ]
            sel_meshes = [
                o for o in context.selected_objects if o.type == 'MESH'
            ]
            add_arms = len(armatures) - len(sel_armatures)
            add_meshes = len(meshes) - len(sel_meshes)
            if add_arms > 0 or add_meshes > 0:
                log(
                    f"  Auto-included dependencies: +{max(add_arms, 0)} armatures, "
                    f"+{max(add_meshes, 0)} meshes"
                )

            export_orig_arms = derive_export_armatures(
                armatures, meshes, sel_armatures
            )
            eval_only_orig_arms = [
                a for a in armatures if a not in set(export_orig_arms)
            ]
            if eval_only_orig_arms:
                log(
                    f"  Eval-only armatures: {len(eval_only_orig_arms)} "
                    f"[{_summarize_names(eval_only_orig_arms)}]"
                )

            orig_helpers = collect_helper_objects(armatures, meshes)
            if orig_helpers:
                log(
                    f"  Eval-only helpers: {len(orig_helpers)} "
                    f"[{_summarize_names(orig_helpers)}]"
                )

            current_frame = int(context.scene.frame_current)
            shape_snap = snapshot_shape_key_values(meshes)
            muted_state = mute_dynamic_simulation(
                list(set(armatures + meshes + orig_helpers))
            )
            driver_state = mute_scene_drivers(
                context.scene,
                objects=list(set(armatures + meshes + orig_helpers)),
            )

            dup_arms, dup_meshes, dup_helpers, col, orig_to_dup = (
                duplicate_to_export_collection(armatures, meshes, orig_helpers)
            )
            dup_export_arms = [
                orig_to_dup[a] for a in export_orig_arms if a in orig_to_dup
            ]

            fixed_export_col = ensure_collection_export_visibility(col)
            if fixed_export_col:
                log(
                    f"  Export collection visibility normalized: {fixed_export_col} flags"
                )

            baked_arms = bake_armatures_visual(
                dup_arms,
                frame_start=current_frame,
                frame_end=current_frame,
                clear_constraints=False,
                use_anim_utils_backend=True,
            )
            if baked_arms == 0:
                self.report(
                    {'WARNING'},
                    "Visual armature bake failed on all armatures",
                )
                return {'CANCELLED'}

            # Freeze bone-parented meshes (hair, accessories)
            frozen_count = freeze_bone_parented_transforms(dup_meshes, dup_arms)
            if frozen_count:
                log(f"  Froze {frozen_count} bone-parented mesh transforms (hair/accessories)")

            strip_constraints(dup_arms)
            strip_all_drivers(dup_arms, dup_meshes)
            restore_shape_key_values(dup_meshes, shape_snap)
            
            for orig_mesh in list(dup_meshes):
                bound_arms = [mod.object for mod in orig_mesh.modifiers if mod.type == 'ARMATURE' and mod.object in dup_export_arms]
                if bound_arms:
                    new_mesh = apply_armature_modifier_safe(context, orig_mesh, bound_arms[0])
                    if new_mesh != orig_mesh:
                        dup_meshes.remove(orig_mesh)
                        dup_meshes.append(new_mesh)
                        
            for arm in dup_export_arms:
                apply_pose_as_rest(arm)
                sanitize_armature_animation_for_export(arm, keep_animation=False)

            self.report(
                {'INFO'},
                f"Pose previewed -> B2G_EXPORT "
                f"({len(dup_export_arms)} export, {len(dup_arms)} eval, "
                f"{len(dup_meshes)} meshes)",
            )
            return {'FINISHED'}
        except Exception as e:
            log(f"  ERROR during preview bake: {e}")
            self.report({'ERROR'}, f"Preview failed: {e}")
            return {'CANCELLED'}
        finally:
            restore_dynamic_simulation(muted_state)
            restore_scene_drivers(driver_state)
            restore_context_state(context, state)
