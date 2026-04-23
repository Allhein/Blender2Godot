# ════════════════════════════════════════════════════════════════════
# B2G — outfit_state.py
# Outfit/token-driven visibility and toggle normalization.
# ════════════════════════════════════════════════════════════════════

import bpy
import re

OUTFIT_STATE_SOURCE_ITEMS = [
    ('PANEL', 'PANEL', 'Use panel/custom properties as source of truth'),
    ('MANUAL_VISIBILITY', 'MANUAL_VISIBILITY', 'Use current manual visibility state as-is'),
]

OUTFIT_TOKEN_PRESET_ITEMS = [
    ('SMUTBASE', 'Smutbase', 'Tokens tuned for Smutbase-style models'),
    ('RIGIFY', 'Rigify', 'Tokens tuned for Rigify-derived models'),
    ('NAUGHTYRIG', 'NaughtyRig', 'Tokens tuned for NaughtyRig-derived models'),
    ('GENERIC', 'Generic', 'General fallback tokens'),
    ('CUSTOM', 'Custom', 'Use custom token list'),
]

OUTFIT_TOKENS_BY_PRESET = {
    'SMUTBASE': (
        "shoe", "shoes", "boot", "boots", "foot", "feet",
        "heel", "heels", "highheel", "high_heel", "platform",
        "top", "bottom", "bikini", "lingerie", "facemask", "mask",
        "hair", "eyebrow", "eyelash", "ponytail",
    ),
    'RIGIFY': (
        "cloth", "clothes", "clothing", "outfit", "shoe", "boot",
        "heel", "highheel", "platform",
        "glove", "hair", "hat", "cape", "mask",
    ),
    'NAUGHTYRIG': (
        "shoe", "boot", "foot", "feet", "heel", "highheel",
        "platform", "sock", "stocking",
        "top", "bottom", "bra", "panty", "bikini", "lingerie",
        "hair", "mask",
    ),
    'GENERIC': (
        "shoe", "boot", "heel", "highheel", "platform",
        "top", "bottom", "cloth", "clothes",
        "hair", "mask", "hat", "glove",
    ),
}


def _parse_custom_outfit_tokens(raw_text):
    if not raw_text:
        return []
    tokens = []
    for token in re.split(r"[,;|\s]+", str(raw_text).strip()):
        t = token.strip().lower()
        if not t or t in tokens:
            continue
        tokens.append(t)
    return tokens


def resolve_outfit_tokens(token_preset, custom_tokens=""):
    if token_preset == 'CUSTOM':
        parsed = _parse_custom_outfit_tokens(custom_tokens)
        if parsed:
            return parsed
        return list(OUTFIT_TOKENS_BY_PRESET['GENERIC'])
    return list(
        OUTFIT_TOKENS_BY_PRESET.get(
            token_preset,
            OUTFIT_TOKENS_BY_PRESET['GENERIC'],
        )
    )


def _build_layer_collection_lookup(layer_collection, out=None):
    if out is None:
        out = {}
    if not layer_collection:
        return out
    out[layer_collection.collection] = layer_collection
    for child in layer_collection.children:
        _build_layer_collection_lookup(child, out)
    return out


def _collection_visibility_flags(obj):
    flags = []
    view_layer = bpy.context.view_layer
    layer_lookup = _build_layer_collection_lookup(view_layer.layer_collection)

    for col in obj.users_collection:
        if col.hide_viewport:
            flags.append(f"collection '{col.name}' hide_viewport")
        if col.hide_render:
            flags.append(f"collection '{col.name}' hide_render")

        lc = layer_lookup.get(col)
        if lc is None:
            flags.append(f"collection '{col.name}' missing in active view layer")
            continue

        if lc.exclude:
            flags.append(f"collection '{col.name}' excluded in view layer")
        if hasattr(lc, "hide_viewport") and lc.hide_viewport:
            flags.append(f"collection '{col.name}' hidden in view layer")

    dedup = []
    for flag in flags:
        if flag not in dedup:
            dedup.append(flag)
    return dedup


def _is_outfit_token_enabled(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value >= 0.5
    return False


def _mesh_armature_refs(mesh):
    refs = set()
    if mesh.parent and mesh.parent.type == 'ARMATURE':
        refs.add(mesh.parent)
    for mod in mesh.modifiers:
        if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
            refs.add(mod.object)
    return refs


def snapshot_outfit_toggle_state(objects, tokens):
    """
    Capture likely outfit toggle custom properties from objects in pipeline.
    Matches keys by configurable token list.
    """
    snap = {}
    prefixes = ("_",)
    token_list = [t.lower() for t in tokens if t]

    for obj in objects:
        props = {}
        try:
            for key in obj.keys():
                if any(key.startswith(p) for p in prefixes):
                    continue
                low = key.lower()
                if token_list and not any(token in low for token in token_list):
                    continue
                val = obj.get(key)
                if isinstance(val, (bool, int, float)):
                    props[key] = val
        except Exception:
            continue
        if props:
            snap[obj.name] = props

    return snap


def build_outfit_token_state(toggle_snap, tokens):
    token_state = {t: False for t in tokens}
    for props in toggle_snap.values():
        for key, value in props.items():
            low = key.lower()
            for token in tokens:
                if token in low and _is_outfit_token_enabled(value):
                    token_state[token] = True
    return token_state


def include_hidden_token_meshes(meshes, armatures, token_state):
    """
    PANEL mode helper: pull token-matching meshes even if manually hidden or
    in excluded collections, as long as they are bound to selected armatures.
    """
    enabled = [t for t, active in token_state.items() if active]
    if not enabled:
        return []

    arm_set = set(armatures)
    mesh_set = set(meshes)
    added = []

    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH' or obj in mesh_set:
            continue
        low = obj.name.lower()
        if not any(token in low for token in enabled):
            continue

        refs = _mesh_armature_refs(obj)
        if arm_set and refs and refs.isdisjoint(arm_set):
            continue
        if arm_set and not refs:
            continue

        meshes.append(obj)
        mesh_set.add(obj)
        added.append(obj)

    return added


def apply_outfit_toggle_state(objects, toggle_snap):
    applied = 0
    for obj in objects:
        values = toggle_snap.get(obj.name)
        if not values:
            continue
        for key, val in values.items():
            try:
                obj[key] = val
                applied += 1
            except Exception:
                pass
    if applied:
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
    return applied


def diagnose_outfit_visibility_conflicts(objects, token_state):
    """
    Detect conflicts where PANEL token is enabled but object visibility/render/
    collection state hides the object.
    """
    warnings = []
    enabled_tokens = [t for t, active in token_state.items() if active]
    if not enabled_tokens:
        return warnings

    for obj in objects:
        low = obj.name.lower()
        if not any(token in low for token in enabled_tokens):
            continue

        flags = []
        if bool(getattr(obj, "hide_viewport", False)):
            flags.append("object hide_viewport")
        try:
            if obj.hide_get():
                flags.append("object hidden via hide_set")
        except Exception:
            pass
        if bool(getattr(obj, "hide_render", False)):
            flags.append("object hide_render")

        flags.extend(_collection_visibility_flags(obj))
        if flags:
            warnings.append(f"{obj.name}: " + "; ".join(flags))

    return warnings


def normalize_outfit_visibility_from_panel(objects, token_state):
    """
    PANEL mode normalizer: ensure enabled-token objects are export-visible and
    render-enabled, including collection/view-layer exclusion cleanup.
    """
    enabled_tokens = [t for t, active in token_state.items() if active]
    if not enabled_tokens:
        return 0, 0

    changed_objects = 0
    changed_flags = 0
    layer_lookup = _build_layer_collection_lookup(
        bpy.context.view_layer.layer_collection
    )

    for obj in objects:
        low = obj.name.lower()
        if not any(token in low for token in enabled_tokens):
            continue

        obj_changed = False
        try:
            if obj.hide_viewport:
                obj.hide_viewport = False
                obj_changed = True
                changed_flags += 1
        except Exception:
            pass
        try:
            if obj.hide_get():
                obj.hide_set(False)
                obj_changed = True
                changed_flags += 1
        except Exception:
            pass
        try:
            if obj.hide_render:
                obj.hide_render = False
                obj_changed = True
                changed_flags += 1
        except Exception:
            pass

        for col in obj.users_collection:
            try:
                if col.hide_viewport:
                    col.hide_viewport = False
                    obj_changed = True
                    changed_flags += 1
            except Exception:
                pass
            try:
                if col.hide_render:
                    col.hide_render = False
                    obj_changed = True
                    changed_flags += 1
            except Exception:
                pass

            lc = layer_lookup.get(col)
            if lc:
                try:
                    if lc.exclude:
                        lc.exclude = False
                        obj_changed = True
                        changed_flags += 1
                except Exception:
                    pass
                try:
                    if hasattr(lc, "hide_viewport") and lc.hide_viewport:
                        lc.hide_viewport = False
                        obj_changed = True
                        changed_flags += 1
                except Exception:
                    pass

        if obj_changed:
            changed_objects += 1

    if changed_flags:
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
    return changed_objects, changed_flags


def _find_layer_collection_by_collection(layer_collection, target_collection):
    if layer_collection.collection == target_collection:
        return layer_collection
    for child in layer_collection.children:
        found = _find_layer_collection_by_collection(child, target_collection)
        if found:
            return found
    return None


def ensure_collection_export_visibility(collection):
    """Ensure export collection is not blocked by collection or view-layer settings."""
    changed = 0
    try:
        if collection.hide_viewport:
            collection.hide_viewport = False
            changed += 1
    except Exception:
        pass
    try:
        if collection.hide_render:
            collection.hide_render = False
            changed += 1
    except Exception:
        pass

    lc = _find_layer_collection_by_collection(
        bpy.context.view_layer.layer_collection,
        collection,
    )
    if lc:
        try:
            if lc.exclude:
                lc.exclude = False
                changed += 1
        except Exception:
            pass
        try:
            if hasattr(lc, "hide_viewport") and lc.hide_viewport:
                lc.hide_viewport = False
                changed += 1
        except Exception:
            pass
    return changed
