# ════════════════════════════════════════════════════════════════════
# B2G — export_glb.py
# Version-safe GLB export wrapper for Blender's glTF 2.0 exporter.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log


def export_glb(
    filepath,
    use_rest_pose_armature=True,
    export_apply_modifiers=False,
    export_yup=True,
    export_animations=True,
    export_skins=True,
    export_force_sampling=True,
    export_morph=True,
    export_morph_normal=False,
    export_morph_tangent=False,
    force_active_actions=True,
    export_nla_strips=False,
    export_nla_strips_merged_animation_name='Animation',
    export_animation_mode=None,
):
    """Export selected objects as GLB via the official glTF 2.0 exporter.

    Inspects available properties at runtime to avoid passing unsupported
    parameters (Blender version compatibility).
    """
    props = bpy.ops.export_scene.gltf.get_rna_type().properties
    prop_keys = props.keys()
    kwargs = {
        'filepath': filepath,
        'export_format': 'GLB',
        'use_selection': True,
    }

    def _set_if_supported(name, value, alt_name=None):
        if name in prop_keys:
            kwargs[name] = value
            return True
        if alt_name and alt_name in prop_keys:
            kwargs[alt_name] = value
            return True
        return False

    _set_if_supported('export_apply', bool(export_apply_modifiers))
    _set_if_supported('export_yup', bool(export_yup))
    _set_if_supported('export_animations', bool(export_animations))
    _set_if_supported('export_skins', bool(export_skins))
    _set_if_supported('export_force_sampling', bool(export_force_sampling))
    _set_if_supported('export_morph', bool(export_morph))
    _set_if_supported('export_morph_normal', bool(export_morph_normal))
    _set_if_supported('export_morph_tangent', bool(export_morph_tangent))

    if export_animations:
        resolved_mode = export_animation_mode
        if not resolved_mode:
            if export_nla_strips:
                resolved_mode = 'NLA_TRACKS'
            elif force_active_actions:
                resolved_mode = 'ACTIVE_ACTIONS'
        if resolved_mode:
            _set_if_supported('export_animation_mode', str(resolved_mode))

    _set_if_supported('export_nla_strips', bool(export_nla_strips))
    _set_if_supported(
        'export_nla_strips_merged_animation_name',
        str(export_nla_strips_merged_animation_name),
    )
    _set_if_supported(
        'export_rest_position_armature',
        bool(use_rest_pose_armature),
        alt_name='use_rest_position_armature',
    )

    log(f"  GLB export: {filepath}")
    bpy.ops.export_scene.gltf(**kwargs)
