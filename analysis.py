# ════════════════════════════════════════════════════════════════════
# B2G — analysis.py
# Smart scene analysis and pipeline target discovery.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import (
    log, _is_runtime_visible, _modifier_object_links,
    _constraint_targets, _stable_selection_order,
    _is_probable_widget_mesh,
)


# ────────────────────────────────────────────────────────────────
# Mesh ↔ Armature link helpers
# ────────────────────────────────────────────────────────────────

def _build_mesh_armature_links(scene_meshes):
    arm_to_meshes = {}
    mesh_to_arms = {}
    for mesh in scene_meshes:
        refs = set()
        for mod in mesh.modifiers:
            if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
                refs.add(mod.object)
                arm_to_meshes.setdefault(mod.object, set()).add(mesh)
        if mesh.parent and mesh.parent.type == 'ARMATURE':
            refs.add(mesh.parent)
            arm_to_meshes.setdefault(mesh.parent, set()).add(mesh)
        mesh_to_arms[mesh] = refs
    return arm_to_meshes, mesh_to_arms


def _armatures_used_by_meshes(meshes):
    used = set()
    for mesh in meshes:
        if mesh.parent and mesh.parent.type == 'ARMATURE':
            used.add(mesh.parent)
        for mod in mesh.modifiers:
            if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
                used.add(mod.object)
    return used


# ────────────────────────────────────────────────────────────────
# Pipeline target discovery
# ────────────────────────────────────────────────────────────────

def collect_pipeline_targets(selected_objects):
    """
    Hybrid scope (safe by default):
      1) Strict seed: selected visible armatures/meshes.
      2) Minimal dependency expansion via actual graph links.
      3) Close armature<->mesh deform relations.
    Avoid broad collection expansion to prevent unrelated armatures.
    """
    selected = [o for o in selected_objects if _is_runtime_visible(o)]
    selected_set = set(selected)
    scene = bpy.context.scene
    scene_meshes = [
        o for o in scene.objects
        if (
            o.type == 'MESH'
            and _is_runtime_visible(o)
            and (o in selected_set or not _is_probable_widget_mesh(o))
        )
    ]
    arm_to_meshes, mesh_to_arms = _build_mesh_armature_links(scene_meshes)

    # Strict seed.
    seeds = {o for o in selected if o.type in {'ARMATURE', 'MESH'}}

    # Include direct deform links from strict seed.
    for obj in list(seeds):
        if obj.type == 'MESH':
            seeds.update(mesh_to_arms.get(obj, set()))
        elif obj.type == 'ARMATURE':
            seeds.update(arm_to_meshes.get(obj, set()))

    # Minimal dependency expansion (no collection fallback).
    helper_nodes = set()
    connected = set(seeds)
    queue = list(seeds)
    while queue:
        obj = queue.pop(0)
        neighbors = set()

        if obj.parent:
            neighbors.add(obj.parent)
        for child in obj.children:
            neighbors.add(child)

        if hasattr(obj, "modifiers"):
            neighbors.update(_modifier_object_links(obj))

        if hasattr(obj, "constraints"):
            neighbors.update(_constraint_targets(obj.constraints))

        if obj.type == 'MESH':
            neighbors.update(mesh_to_arms.get(obj, set()))

        if obj.type == 'ARMATURE':
            neighbors.update(arm_to_meshes.get(obj, set()))
            for pb in obj.pose.bones:
                neighbors.update(_constraint_targets(pb.constraints))

        for n in neighbors:
            if not n or n in connected:
                continue
            if not _is_runtime_visible(n):
                continue
            if n.type not in {'ARMATURE', 'MESH'}:
                if n not in helper_nodes:
                    helper_nodes.add(n)
                    queue.append(n)
                continue

            include = False
            if n.type == 'MESH':
                include = True
            elif n.type == 'ARMATURE':
                if obj.type == 'ARMATURE' and (
                    n == obj.parent or any(c is n for c in obj.children)
                ):
                    include = True
                elif any(
                    m in connected for m in arm_to_meshes.get(n, set())
                ):
                    include = True
                elif obj.type == 'MESH' and n in mesh_to_arms.get(obj, set()):
                    include = True

            if include:
                connected.add(n)
                queue.append(n)

    armatures = {o for o in connected if o.type == 'ARMATURE'}
    meshes = {o for o in connected if o.type == 'MESH'}

    # Close armature<->mesh relation after expansion.
    changed = True
    while changed:
        changed = False
        for mesh in list(meshes):
            for arm in mesh_to_arms.get(mesh, set()):
                if arm not in armatures:
                    armatures.add(arm)
                    changed = True
        for arm in list(armatures):
            for mesh in arm_to_meshes.get(arm, set()):
                if mesh not in meshes:
                    meshes.add(mesh)
                    changed = True

    # Filter disconnected helper armatures.
    deform_arms = _armatures_used_by_meshes(meshes)
    selected_armatures = {o for o in selected if o.type == 'ARMATURE'}
    keep_arms = deform_arms | selected_armatures
    if keep_arms:
        armatures = {
            a for a in armatures
            if a in keep_arms or a.parent in keep_arms
        }

    return (
        _stable_selection_order(armatures, selected),
        _stable_selection_order(meshes, selected),
    )


def collect_helper_objects(armatures, meshes):
    """
    Collect non-mesh/non-armature helper objects needed for evaluation
    (constraints, parent chains, proxies), but excluded from final export.
    """
    seeds = set(armatures) | set(meshes)
    helpers = set()
    queue = list(seeds)

    while queue:
        obj = queue.pop(0)
        neighbors = set()

        if obj.parent:
            neighbors.add(obj.parent)
        for child in obj.children:
            neighbors.add(child)

        if hasattr(obj, "modifiers"):
            neighbors.update(_modifier_object_links(obj))
        if hasattr(obj, "constraints"):
            neighbors.update(_constraint_targets(obj.constraints))

        if obj.type == 'ARMATURE':
            for pb in obj.pose.bones:
                neighbors.update(_constraint_targets(pb.constraints))

        for n in neighbors:
            if not n or not _is_runtime_visible(n):
                continue
            if n in seeds or n in helpers:
                continue
            if n.type in {'MESH', 'ARMATURE'}:
                continue
            helpers.add(n)
            queue.append(n)

    return sorted(helpers, key=lambda o: o.name.lower())


def derive_export_armatures(orig_armatures, orig_meshes, selected_armatures):
    """Keep helper armatures for evaluation but export only deforming/selected rigs."""
    deform_arms = _armatures_used_by_meshes(orig_meshes)
    selected_set = set(selected_armatures)
    export_set = deform_arms | selected_set
    if not export_set and orig_armatures:
        export_set = set(orig_armatures)
    return [a for a in orig_armatures if a in export_set]


# ────────────────────────────────────────────────────────────────
# Model analysis
# ────────────────────────────────────────────────────────────────

class ModelAnalysis:
    def __init__(self):
        self.armatures = []
        self.meshes = []
        self.has_animation = False
        self.has_nla = False
        self.has_drivers = False
        self.has_constraints = False
        self.has_shape_keys = False
        self.has_procedural = False
        self.has_image_tex = False
        self.multi_armature = False
        self.multi_mat_mesh = False
        self.complex_rig = False
        self.warnings = []
        self.steps_planned = []

    def summary_lines(self):
        lines = []
        lines.append(f"Armatures : {len(self.armatures)}")
        lines.append(f"Meshes    : {len(self.meshes)}")
        lines.append(f"Animation : {'YES' if self.has_animation else 'NO'}")
        lines.append(f"Drivers   : {'YES' if self.has_drivers else 'NO'}")
        lines.append(f"Constraints:{' YES' if self.has_constraints else ' NO'}")
        lines.append(f"Shape keys: {'YES' if self.has_shape_keys else 'NO'}")
        lines.append(f"Procedural: {'YES' if self.has_procedural else 'NO'}")
        lines.append(f"Multi-Arm : {'YES' if self.multi_armature else 'NO'}")
        lines.append(f"Complex rig:{' YES' if self.complex_rig else ' NO'}")
        return lines


def analyse_selection():
    analysis = ModelAnalysis()
    analysis.armatures, analysis.meshes = collect_pipeline_targets(
        bpy.context.selected_objects
    )
    analysis.multi_armature = len(analysis.armatures) > 1

    for arm in analysis.armatures:
        if arm.animation_data:
            if arm.animation_data.action:
                analysis.has_animation = True
            if arm.animation_data.nla_tracks:
                analysis.has_nla = True
            if arm.animation_data.drivers:
                analysis.has_drivers = True
        for pb in arm.pose.bones:
            if pb.constraints:
                analysis.has_constraints = True
                break
        for b in arm.data.bones:
            if not b.use_deform:
                analysis.complex_rig = True
                break

    for mesh in analysis.meshes:
        if mesh.data.shape_keys:
            analysis.has_shape_keys = True
            sk = mesh.data.shape_keys
            if sk.animation_data and sk.animation_data.drivers:
                analysis.has_drivers = True
        if len(mesh.material_slots) > 1:
            analysis.multi_mat_mesh = True
        for slot in mesh.material_slots:
            mat = slot.material
            if not mat or not mat.use_nodes:
                continue
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE':
                    analysis.has_image_tex = True
                elif node.type not in (
                    'OUTPUT_MATERIAL', 'BSDF_PRINCIPLED',
                    'TEX_IMAGE', 'NORMAL_MAP', 'UVMAP',
                    'TEX_COORD', 'MAPPING',
                ):
                    analysis.has_procedural = True
    return analysis
