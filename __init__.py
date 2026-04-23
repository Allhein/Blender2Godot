# ════════════════════════════════════════════════════════════════════
# Blender2Godot (B2G) — Package Init
# VRChat/MMD/SmutBase → Godot 4.6 Production Export
# ════════════════════════════════════════════════════════════════════

bl_info = {
    "name": "Blender2Godot (B2G)",
    "author": "Allhein",
    "version": (0, 22, 0),
    "blender": (4, 5, 0),
    "location": "View3D > Sidebar > B2G",
    "description": "VRChat/MMD/SmutBase → Godot 4.6 Production Export (0.22.0)",
    "category": "Import-Export",
}

# ── Module reloading support ──
if "bpy" in locals():
    import importlib
    from . import utils
    from . import context_state
    from . import analysis
    from . import snapshot
    from . import duplicate
    from . import strip_clean
    from . import armature_ops
    from . import mesh_ops
    from . import material_bake
    from . import export_glb
    from . import outfit_state
    from . import presets
    from . import prepare_armature
    from . import operators
    from . import ui_panel
    importlib.reload(utils)
    importlib.reload(context_state)
    importlib.reload(analysis)
    importlib.reload(snapshot)
    importlib.reload(duplicate)
    importlib.reload(strip_clean)
    importlib.reload(armature_ops)
    importlib.reload(mesh_ops)
    importlib.reload(material_bake)
    importlib.reload(export_glb)
    importlib.reload(outfit_state)
    importlib.reload(presets)
    importlib.reload(prepare_armature)
    importlib.reload(operators)
    importlib.reload(ui_panel)

import bpy
from .operators import B2G_OT_analyse, B2G_OT_export, B2G_OT_bake_pose
from .prepare_armature import B2G_OT_prepare_armature
from .ui_panel import B2G_PT_panel
from .outfit_state import OUTFIT_STATE_SOURCE_ITEMS, OUTFIT_TOKEN_PRESET_ITEMS

classes = (
    B2G_OT_analyse,
    B2G_OT_export,
    B2G_OT_bake_pose,
    B2G_OT_prepare_armature,
    B2G_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.b2g_outfit_state_source = bpy.props.EnumProperty(
        name="Outfit State Source",
        description="Default source for outfit visibility state",
        items=OUTFIT_STATE_SOURCE_ITEMS,
        default='PANEL',
    )
    bpy.types.Scene.b2g_outfit_token_preset = bpy.props.EnumProperty(
        name="Outfit Token Preset",
        description="Default token profile for outfit detection",
        items=OUTFIT_TOKEN_PRESET_ITEMS,
        default='SMUTBASE',
    )
    bpy.types.Scene.b2g_outfit_custom_tokens = bpy.props.StringProperty(
        name="Custom Outfit Tokens",
        description="Comma-separated tokens when preset is Custom",
        default="",
    )


def unregister():
    if hasattr(bpy.types.Scene, "b2g_outfit_custom_tokens"):
        del bpy.types.Scene.b2g_outfit_custom_tokens
    if hasattr(bpy.types.Scene, "b2g_outfit_token_preset"):
        del bpy.types.Scene.b2g_outfit_token_preset
    if hasattr(bpy.types.Scene, "b2g_outfit_state_source"):
        del bpy.types.Scene.b2g_outfit_state_source
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
