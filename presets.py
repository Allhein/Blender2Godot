# ════════════════════════════════════════════════════════════════════
# B2G — presets.py
# Export preset definitions and callbacks.
# ════════════════════════════════════════════════════════════════════


EXPORT_PRESET_ITEMS = [
    (
        'GODOT_GAME_RIG',
        'Godot Game Rig (Optimized)',
        'Balanced default for complex game rigs in Godot',
    ),
    (
        'VRCHAT_AVATAR',
        'VRChat Avatar (Blend Shape Safe)',
        'Preserve blend shapes and avoid destructive rig changes',
    ),
    (
        'CINEMATIC_PROP',
        'Cinematic/Prop (Static + Heavy Bake)',
        'Static-oriented output with aggressive bake/cleanup',
    ),
    (
        'MULTI_CLIP_LIBRARY',
        'Multi-Clip Library (NLA/Actions)',
        'Animation-library export with NLA strips support',
    ),
    (
        'RAW_EXPORT',
        'Raw Export (Minimal Intervention)',
        'Keep source rig/data as untouched as possible',
    ),
    (
        'CUSTOM_SAVED',
        'Custom Saved (Session)',
        'Current controls snapshot saved for this Blender session',
    ),
]

EXPORT_PRESET_VALUES = {
    'GODOT_GAME_RIG': {
        'opt_bake_animation': True,
        'opt_use_rest_pose_armature': False,
        'opt_export_apply_modifiers': False,
        'opt_export_yup': True,
        'opt_export_animations': True,
        'opt_export_skins': True,
        'opt_export_force_sampling': True,
        'opt_export_morph': True,
        'opt_export_morph_normal': False,
        'opt_export_morph_tangent': False,
        'opt_force_active_actions': True,
        'opt_export_nla_strips': False,
        'opt_export_nla_merged_name': 'Animation',
        'opt_unmute_constraints_for_bake': True,
        'opt_use_anim_utils_bake': True,
        'opt_bake_materials': True,
        'opt_clean_rig': True,
        'opt_preserve_animated_non_deform': True,
        'opt_preserve_heel_helpers': True,
        'opt_merge_armatures': True,
        'opt_apply_armature': False,
        'opt_freeze_shape_keys': False,
        'opt_godot_bone_names': True,
        'opt_remove_unused_vgroups': True,
        'opt_remove_zero_weight_bones': False,
        'opt_preserve_blend_shapes': True,
        'opt_apply_non_armature_mods': True,
        'opt_keep_review_copy': True,
        'opt_outfit_state_source': 'PANEL',
        'opt_outfit_token_preset': 'SMUTBASE',
        'opt_outfit_custom_tokens': '',
    },
    'VRCHAT_AVATAR': {
        'opt_bake_animation': True,
        'opt_use_rest_pose_armature': False,
        'opt_export_apply_modifiers': False,
        'opt_export_yup': True,
        'opt_export_animations': True,
        'opt_export_skins': True,
        'opt_export_force_sampling': True,
        'opt_export_morph': True,
        'opt_export_morph_normal': True,
        'opt_export_morph_tangent': False,
        'opt_force_active_actions': True,
        'opt_export_nla_strips': False,
        'opt_export_nla_merged_name': 'Animation',
        'opt_unmute_constraints_for_bake': True,
        'opt_use_anim_utils_bake': True,
        'opt_bake_materials': False,
        'opt_clean_rig': True,
        'opt_preserve_animated_non_deform': True,
        'opt_preserve_heel_helpers': True,
        'opt_merge_armatures': True,
        'opt_apply_armature': False,
        'opt_freeze_shape_keys': False,
        'opt_godot_bone_names': False,
        'opt_remove_unused_vgroups': False,
        'opt_remove_zero_weight_bones': False,
        'opt_preserve_blend_shapes': True,
        'opt_apply_non_armature_mods': True,
        'opt_keep_review_copy': True,
        'opt_outfit_state_source': 'PANEL',
        'opt_outfit_token_preset': 'SMUTBASE',
        'opt_outfit_custom_tokens': '',
    },
    'CINEMATIC_PROP': {
        'opt_bake_animation': False,
        'opt_use_rest_pose_armature': True,
        'opt_export_apply_modifiers': True,
        'opt_export_yup': True,
        'opt_export_animations': False,
        'opt_export_skins': False,
        'opt_export_force_sampling': False,
        'opt_export_morph': False,
        'opt_export_morph_normal': False,
        'opt_export_morph_tangent': False,
        'opt_force_active_actions': False,
        'opt_export_nla_strips': False,
        'opt_export_nla_merged_name': 'Animation',
        'opt_unmute_constraints_for_bake': False,
        'opt_use_anim_utils_bake': True,
        'opt_bake_materials': True,
        'opt_clean_rig': True,
        'opt_preserve_animated_non_deform': False,
        'opt_preserve_heel_helpers': False,
        'opt_merge_armatures': True,
        'opt_apply_armature': True,
        'opt_freeze_shape_keys': True,
        'opt_godot_bone_names': True,
        'opt_remove_unused_vgroups': True,
        'opt_remove_zero_weight_bones': True,
        'opt_preserve_blend_shapes': False,
        'opt_apply_non_armature_mods': True,
        'opt_keep_review_copy': True,
        'opt_outfit_state_source': 'MANUAL_VISIBILITY',
        'opt_outfit_token_preset': 'GENERIC',
        'opt_outfit_custom_tokens': '',
    },
    'MULTI_CLIP_LIBRARY': {
        'opt_bake_animation': True,
        'opt_use_rest_pose_armature': False,
        'opt_export_apply_modifiers': False,
        'opt_export_yup': True,
        'opt_export_animations': True,
        'opt_export_skins': True,
        'opt_export_force_sampling': True,
        'opt_export_morph': True,
        'opt_export_morph_normal': False,
        'opt_export_morph_tangent': False,
        'opt_force_active_actions': False,
        'opt_export_nla_strips': True,
        'opt_export_nla_merged_name': 'LibraryClip',
        'opt_unmute_constraints_for_bake': True,
        'opt_use_anim_utils_bake': True,
        'opt_bake_materials': False,
        'opt_clean_rig': False,
        'opt_preserve_animated_non_deform': True,
        'opt_preserve_heel_helpers': True,
        'opt_merge_armatures': False,
        'opt_apply_armature': False,
        'opt_freeze_shape_keys': False,
        'opt_godot_bone_names': False,
        'opt_remove_unused_vgroups': False,
        'opt_remove_zero_weight_bones': False,
        'opt_preserve_blend_shapes': True,
        'opt_apply_non_armature_mods': False,
        'opt_keep_review_copy': True,
        'opt_outfit_state_source': 'PANEL',
        'opt_outfit_token_preset': 'RIGIFY',
        'opt_outfit_custom_tokens': '',
    },
    'RAW_EXPORT': {
        'opt_bake_animation': False,
        'opt_use_rest_pose_armature': False,
        'opt_export_apply_modifiers': False,
        'opt_export_yup': True,
        'opt_export_animations': True,
        'opt_export_skins': True,
        'opt_export_force_sampling': False,
        'opt_export_morph': True,
        'opt_export_morph_normal': False,
        'opt_export_morph_tangent': False,
        'opt_force_active_actions': False,
        'opt_export_nla_strips': True,
        'opt_export_nla_merged_name': 'Animation',
        'opt_unmute_constraints_for_bake': False,
        'opt_use_anim_utils_bake': True,
        'opt_bake_materials': False,
        'opt_clean_rig': False,
        'opt_preserve_animated_non_deform': True,
        'opt_preserve_heel_helpers': True,
        'opt_merge_armatures': False,
        'opt_apply_armature': False,
        'opt_freeze_shape_keys': False,
        'opt_godot_bone_names': False,
        'opt_remove_unused_vgroups': False,
        'opt_remove_zero_weight_bones': False,
        'opt_preserve_blend_shapes': True,
        'opt_apply_non_armature_mods': False,
        'opt_keep_review_copy': False,
        'opt_outfit_state_source': 'MANUAL_VISIBILITY',
        'opt_outfit_token_preset': 'GENERIC',
        'opt_outfit_custom_tokens': '',
    },
}

EXPORT_PRESET_VALUES['CUSTOM_SAVED'] = dict(EXPORT_PRESET_VALUES['GODOT_GAME_RIG'])
PRESET_OPTION_KEYS = tuple(EXPORT_PRESET_VALUES['GODOT_GAME_RIG'].keys())


def _preset_summary_text(preset_key):
    summaries = {
        'GODOT_GAME_RIG': 'Default: balanced quality, cleanup, and Godot compatibility.',
        'VRCHAT_AVATAR': 'Blend-shape-safe export with conservative rig processing.',
        'CINEMATIC_PROP': 'Static output with aggressive bake and cleanup.',
        'MULTI_CLIP_LIBRARY': 'Animation library mode with NLA-focused export.',
        'RAW_EXPORT': 'Minimal B2G intervention for troubleshooting/source fidelity.',
        'CUSTOM_SAVED': 'Session preset created from current controls.',
    }
    return summaries.get(preset_key, 'Custom preset')


def _on_export_preset_changed(self, context):
    apply_fn = getattr(self, '_apply_selected_preset', None)
    if callable(apply_fn):
        try:
            apply_fn()
            self.opt_last_applied_preset = self.opt_export_preset
        except Exception:
            pass


def _on_reset_to_preset(self, context):
    if not getattr(self, 'opt_reset_to_preset', False):
        return
    apply_fn = getattr(self, '_apply_selected_preset', None)
    if callable(apply_fn):
        try:
            apply_fn()
            self.opt_last_applied_preset = self.opt_export_preset
        except Exception:
            pass
    self.opt_reset_to_preset = False


def _on_save_as_custom(self, context):
    if not getattr(self, 'opt_save_as_custom', False):
        return
    capture_fn = getattr(self, '_capture_current_preset_values', None)
    if callable(capture_fn):
        try:
            EXPORT_PRESET_VALUES['CUSTOM_SAVED'] = capture_fn()
            self.opt_export_preset = 'CUSTOM_SAVED'
            self.opt_last_applied_preset = 'CUSTOM_SAVED'
        except Exception:
            pass
    self.opt_save_as_custom = False
