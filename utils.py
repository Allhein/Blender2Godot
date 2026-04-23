# ════════════════════════════════════════════════════════════════════
# B2G — utils.py
# Common utility helpers shared across all modules.
# ════════════════════════════════════════════════════════════════════

import bpy
import re

VERSION = (0, 22, 0)
VERSION_STR = "0.22.0"


def log(msg):
    print(f"[B2G {VERSION_STR}] {msg}")


def ensure_object_mode():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')


def deselect_all():
    bpy.ops.object.select_all(action='DESELECT')


def _is_in_view_layer(obj):
    return obj is not None and bpy.context.view_layer.objects.get(obj.name) is obj


def select_only(obj):
    deselect_all()
    if not _is_in_view_layer(obj):
        log(f"  WARNING: '{getattr(obj, 'name', '?')}' is not in active View Layer")
        return False
    try:
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
    except Exception as e:
        log(f"  WARNING: cannot activate '{getattr(obj, 'name', '?')}': {e}")
        return False
    return bpy.context.view_layer.objects.active is obj


def safe_name(name):
    return re.sub(r'[^A-Za-z0-9_]', '_', name)


def _find_original_name(dup_name, keys):
    """Match dup name (e.g. '4_rig.001') back to original ('4_rig')."""
    if dup_name in keys:
        return dup_name
    base = re.sub(r'\.\d+$', '', dup_name)
    if base in keys:
        return base
    return None


def _stable_selection_order(objs, selected_objects):
    sel_pos = {obj: i for i, obj in enumerate(selected_objects)}
    return sorted(
        objs,
        key=lambda o: (0, sel_pos[o]) if o in sel_pos else (1, o.name.lower()),
    )


def _is_runtime_visible(obj):
    if not _is_in_view_layer(obj):
        return False
    try:
        return obj.visible_get(view_layer=bpy.context.view_layer)
    except Exception:
        return True


def _is_probable_widget_mesh(obj):
    if not obj or obj.type != 'MESH':
        return False

    low = obj.name.strip().lower()
    if low.startswith(("wgt-", "wgt_", "widget")):
        return True

    collection_names = [c.name.lower() for c in obj.users_collection]
    if any("widget" in name for name in collection_names):
        return True

    if low.startswith("circle") and collection_names:
        if any("widget" in name or "rig" in name for name in collection_names):
            return True

    return False


def _constraint_targets(constraints):
    targets = set()
    for con in constraints:
        tgt = getattr(con, "target", None)
        if isinstance(tgt, bpy.types.Object):
            targets.add(tgt)
        multi = getattr(con, "targets", None)
        if multi:
            for item in multi:
                mt = getattr(item, "target", None)
                if isinstance(mt, bpy.types.Object):
                    targets.add(mt)
    return targets


def _modifier_object_links(obj):
    links = set()
    attrs = (
        "object", "target", "origin", "mirror_object", "offset_object",
        "start_cap", "end_cap", "auxiliary_target", "object_from", "object_to",
    )
    for mod in obj.modifiers:
        for attr in attrs:
            ref = getattr(mod, attr, None)
            if isinstance(ref, bpy.types.Object):
                links.add(ref)
    return links


def _summarize_names(objs, max_items=6):
    names = [o.name for o in objs]
    if len(names) <= max_items:
        return ", ".join(names)
    head = ", ".join(names[:max_items])
    return f"{head}, ... (+{len(names) - max_items})"
