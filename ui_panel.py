# ════════════════════════════════════════════════════════════════════
# B2G — ui_panel.py
# 3D Viewport sidebar panel.
# ════════════════════════════════════════════════════════════════════

import bpy
from .operators import get_last_analysis


class B2G_PT_panel(bpy.types.Panel):
    bl_label = "B2G 0.22.0"
    bl_idname = "B2G_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'B2G'

    def draw(self, context):
        analysis = get_last_analysis()
        layout = self.layout

        box = layout.box()
        box.label(text="Model Analysis", icon='VIEWZOOM')
        box.operator("b2g.analyse", icon='VIEWZOOM')
        if analysis:
            a = analysis
            col = box.column(align=True)
            col.scale_y = 0.8
            col.label(
                text=f"Armatures: {len(a.armatures)}  Meshes: {len(a.meshes)}"
            )
            flags = []
            if a.has_animation:
                flags.append("Anim")
            if a.has_drivers:
                flags.append("Drivers")
            if a.has_constraints:
                flags.append("Constraints")
            if a.has_shape_keys:
                flags.append("ShapeKeys")
            if a.has_procedural:
                flags.append("Procedural")
            if a.multi_armature:
                flags.append("Multi-Arm")
            if a.complex_rig:
                flags.append("ComplexRig")
            if flags:
                col.label(text="Flags: " + ", \u200b".join(flags))

        layout.separator()
        box2 = layout.box()
        box2.label(text="Export Pipeline", icon='EXPORT')
        box2.label(text="Visual Bake → Cleanup → PBR Bake → Export", icon='INFO')

        outfit_box = box2.box()
        outfit_box.label(text="Outfit Visibility", icon='HIDE_OFF')
        outfit_box.prop(context.scene, "b2g_outfit_state_source")
        outfit_box.prop(context.scene, "b2g_outfit_token_preset")
        if context.scene.b2g_outfit_token_preset == 'CUSTOM':
            outfit_box.prop(context.scene, "b2g_outfit_custom_tokens")

        box2.operator("b2g.export", icon='RENDER_ANIMATION')

        layout.separator()
        box3 = layout.box()
        box3.label(text="Utilities", icon='TOOL_SETTINGS')
        box3.operator("b2g.prepare_armature", icon='MOD_ARMATURE')
        box3.operator("b2g.bake_pose", icon='ARMATURE_DATA')
