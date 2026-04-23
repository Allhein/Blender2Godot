# ════════════════════════════════════════════════════════════════════
# B2G — duplicate.py
# Non-destructive duplication to B2G_EXPORT collection.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, deselect_all


def _retarget_object_links(orig_to_dup):
    attrs = (
        "object", "target", "origin", "mirror_object", "offset_object",
        "start_cap", "end_cap", "auxiliary_target", "object_from", "object_to",
    )
    for dup in orig_to_dup.values():
        if hasattr(dup, "modifiers"):
            for mod in dup.modifiers:
                for attr in attrs:
                    ref = getattr(mod, attr, None)
                    if ref in orig_to_dup:
                        try:
                            setattr(mod, attr, orig_to_dup[ref])
                        except Exception:
                            pass

        if hasattr(dup, "constraints"):
            for con in dup.constraints:
                tgt = getattr(con, "target", None)
                if tgt in orig_to_dup:
                    con.target = orig_to_dup[tgt]
                multi = getattr(con, "targets", None)
                if multi:
                    for item in multi:
                        mt = getattr(item, "target", None)
                        if mt in orig_to_dup:
                            item.target = orig_to_dup[mt]

        if dup.type == 'ARMATURE':
            for pb in dup.pose.bones:
                for con in pb.constraints:
                    tgt = getattr(con, "target", None)
                    if tgt in orig_to_dup:
                        con.target = orig_to_dup[tgt]
                    multi = getattr(con, "targets", None)
                    if multi:
                        for item in multi:
                            mt = getattr(item, "target", None)
                            if mt in orig_to_dup:
                                item.target = orig_to_dup[mt]


def duplicate_to_export_collection(orig_armatures, orig_meshes, orig_helpers=None):
    scene = bpy.context.scene
    col = bpy.data.collections.get("B2G_EXPORT")
    if not col:
        col = bpy.data.collections.new("B2G_EXPORT")
    if scene.collection.children.get(col.name) is None:
        scene.collection.children.link(col)

    # Undo-safe reset
    for obj in list(col.objects):
        try:
            col.objects.unlink(obj)
        except Exception:
            pass

    orig_helpers = list(orig_helpers) if orig_helpers else []
    orig_to_dup = {}

    for orig in list(orig_armatures) + list(orig_meshes) + list(orig_helpers):
        dup = orig.copy()
        if getattr(orig, "data", None) and hasattr(orig.data, "copy"):
            dup.data = orig.data.copy()
        col.objects.link(dup)
        orig_to_dup[orig] = dup
        log(f"  Dup: {orig.name} → {dup.name}")

    # Remap parent hierarchy
    for orig, dup in orig_to_dup.items():
        if not orig.parent:
            continue
        world = dup.matrix_world.copy()
        if orig.parent in orig_to_dup:
            dup.parent = orig_to_dup[orig.parent]
            dup.parent_type = orig.parent_type
            dup.parent_bone = orig.parent_bone
            dup.matrix_parent_inverse = orig.matrix_parent_inverse.copy()
        else:
            dup.parent = None
            dup.parent_type = 'OBJECT'
            dup.parent_bone = ""
            dup.matrix_world = world
            log(f"  Detached from external parent: {dup.name}")

    # Re-target armature modifiers
    for orig in orig_meshes:
        dup_mesh = orig_to_dup[orig]
        for mod in dup_mesh.modifiers:
            if mod.type == 'ARMATURE' and mod.object in orig_to_dup:
                mod.object = orig_to_dup[mod.object]

    _retarget_object_links(orig_to_dup)

    dup_armatures = [orig_to_dup[a] for a in orig_armatures]
    dup_meshes = [orig_to_dup[m] for m in orig_meshes]
    dup_helpers = [orig_to_dup[h] for h in orig_helpers if h in orig_to_dup]

    deselect_all()
    for obj in dup_armatures + dup_meshes:
        obj.select_set(True)
    if dup_armatures:
        bpy.context.view_layer.objects.active = dup_armatures[0]

    return dup_armatures, dup_meshes, dup_helpers, col, orig_to_dup
