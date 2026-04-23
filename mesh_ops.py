# ════════════════════════════════════════════════════════════════════
# B2G — mesh_ops.py
# Mesh cleanup and SmutBase-aware modifier pre-application.
# ════════════════════════════════════════════════════════════════════

import bpy
from .utils import log, select_only, ensure_object_mode


# Modifier types safe to apply (shape-changing, non-armature)
_APPLY_MOD_TYPES = {
    'LATTICE', 'SHRINKWRAP', 'SURFACE_DEFORM', 'MESH_DEFORM',
    'SMOOTH', 'CORRECTIVE_SMOOTH', 'LAPLACIANSMOOTH',
    'CAST', 'CURVE', 'WARP', 'WAVE', 'DISPLACE',
    'SOLIDIFY', 'MIRROR', 'ARRAY', 'BOOLEAN', 'SCREW',
    'SKIN', 'TRIANGULATE', 'DECIMATE', 'REMESH',
    'WEIGHTED_NORMAL', 'NORMAL_EDIT', 'DATA_TRANSFER',
}


def apply_armature_modifier_safe(context, mesh_obj, armature_obj):
    """
    Applies the Armature modifier visually on a mesh, baking the current pose into 
    the base geometry. If the mesh has Shape Keys, it meticulously duplicates and 
    evaluates every single Shape Key to bake the pose without breaking them.
    
    Returns the updated mesh object (it might be a newly created object if shape keys were rebuilt).
    """
    armature_mod = None
    for mod in mesh_obj.modifiers:
        if mod.type == 'ARMATURE' and mod.object == armature_obj:
            armature_mod = mod
            break
            
    if not armature_mod:
        return mesh_obj
        
    has_shape_keys = mesh_obj.data.shape_keys and len(mesh_obj.data.shape_keys.key_blocks) > 0
    
    if not has_shape_keys:
        # Easy path: No shape keys, so Blender allows applying the Armature modifier directly
        select_only(mesh_obj)
        try:
            bpy.ops.object.modifier_apply(modifier=armature_mod.name)
            log(f"  Applied Armature mod directly on {mesh_obj.name}")
        except Exception as e:
            log(f"  Fail applying Armature mod on {mesh_obj.name}: {e}")
        return mesh_obj

    log(f"  Rebuilding Shape Keys for {mesh_obj.name} to bake Armature pose...")
    
    keys = mesh_obj.data.shape_keys.key_blocks
    key_names = [k.name for k in keys]
    original_values = {k.name: k.value for k in keys}
    
    evaluated_meshes = []
    basis_obj = None
    
    for name in key_names:
        # Set only this key to 1.0
        for k in keys:
            if k.name == 'Basis': continue
            k.value = 1.0 if k.name == name else 0.0
            
        # Duplicate
        select_only(mesh_obj)
        bpy.ops.object.duplicate()
        dup_obj = context.active_object
        
        # Isolate modifiers: ONLY the targeted Armature modifier should be applied in the convert()
        for mod in dup_obj.modifiers:
            if mod.type != 'ARMATURE' or mod.object != armature_obj:
                mod.show_viewport = False
                
        # Convert to mesh (bakes exact visual deformation of Armature modifier into the vertices)
        bpy.ops.object.convert(target='MESH')
        
        dup_obj.name = f"{mesh_obj.name}_{name}_BAKED"
        evaluated_meshes.append((name, dup_obj))
        
        if name == 'Basis':
            basis_obj = dup_obj

    if not basis_obj:
        return mesh_obj

    # Add back Basis
    select_only(basis_obj)
    basis_obj.shape_key_add(name="Basis", from_mix=False)
    
    # Transfer other shapes
    for name, dup in evaluated_meshes:
        if name == 'Basis' or dup == basis_obj:
            continue
            
        select_only(dup)
        basis_obj.select_set(True)
        context.view_layer.objects.active = basis_obj
        
        # 'Join as Shape' creates a new shape key named after dup.name
        bpy.ops.object.join_shapes()
        
        if basis_obj.data.shape_keys:
            new_key = basis_obj.data.shape_keys.key_blocks[-1]
            new_key.name = name
            new_key.value = original_values.get(name, 0.0)
            
    # Cleanup duplicates
    for name, dup in evaluated_meshes:
        if dup != basis_obj:
            bpy.data.objects.remove(dup)
            
    # The new basis_obj now has all the baked shape keys perfectly!
    # Copy all original modifiers (including the Armature modifier!) from old mesh to new mesh
    select_only(mesh_obj)
    basis_obj.select_set(True)
    context.view_layer.objects.active = basis_obj
    bpy.ops.object.make_links_data(type='MODIFIERS')
    
    # Inherit materials and collections
    if mesh_obj.parent:
        basis_obj.parent = mesh_obj.parent
        basis_obj.matrix_parent_inverse = mesh_obj.matrix_parent_inverse
        
    basis_obj.matrix_world = mesh_obj.matrix_world
    
    # Swap out the original
    mesh_obj_name = mesh_obj.name
    bpy.data.objects.remove(mesh_obj)
    basis_obj.name = mesh_obj_name
    
    return basis_obj


def apply_non_armature_modifiers(context, mesh_obj):
    """Apply all non-armature modifiers to bake their deformations.

    SmutBase models use Shrinkwrap, Lattice, SurfaceDeform, CorrectiveSmooth,
    and DataTransfer extensively for body shape refinements. These reference
    external geometry that won't survive the export pipeline.
    """
    applied = 0
    has_shape_keys = bool(
        mesh_obj.data.shape_keys
        and len(mesh_obj.data.shape_keys.key_blocks) > 1
    )
    mods_to_apply = []
    for mod in mesh_obj.modifiers:
        if mod.type == 'ARMATURE':
            continue
        if mod.type == 'SUBSURF':
            continue  # Keep subdivision — it works with any armature
        if mod.type in _APPLY_MOD_TYPES:
            # Blender rejects modifier_apply on most meshes with active shape keys.
            if has_shape_keys:
                continue
            mods_to_apply.append(mod.name)

    if not mods_to_apply:
        if has_shape_keys:
            log(f"  Skipped non-armature modifier apply ({mesh_obj.name}): Shape Keys preserved")
        return 0

    old_active = context.view_layer.objects.active
    old_selected = [o for o in context.selected_objects]

    bpy.ops.object.select_all(action='DESELECT')
    context.view_layer.objects.active = mesh_obj
    mesh_obj.select_set(True)

    for mod_name in mods_to_apply:
        mod = mesh_obj.modifiers.get(mod_name)
        if not mod:
            continue

        # Enable disabled modifiers before applying (fixes SurfaceDeform etc.)
        if not mod.show_viewport:
            mod.show_viewport = True
            log(f"  Enabled disabled modifier '{mod_name}' on {mesh_obj.name}")

        # Move modifier to top of stack to avoid "not first" warnings
        try:
            bpy.ops.object.modifier_move_to_index(modifier=mod_name, index=0)
        except Exception:
            pass  # Fallback: apply in-place (older Blender versions)

        try:
            bpy.ops.object.modifier_apply(modifier=mod_name)
            applied += 1
        except Exception as e:
            log(
                f"  Skipped modifier '{mod_name}' on {mesh_obj.name}: {e}"
            )
            # Remove the stuck modifier so it doesn't block clean_mesh
            # or confuse the glTF exporter with missing object references
            stuck_mod = mesh_obj.modifiers.get(mod_name)
            if stuck_mod:
                try:
                    mesh_obj.modifiers.remove(stuck_mod)
                    log(f"  Removed stuck modifier '{mod_name}' on {mesh_obj.name}")
                except Exception:
                    pass

    # Restore selection
    bpy.ops.object.select_all(action='DESELECT')
    context.view_layer.objects.active = old_active
    if old_active:
        try:
            old_active.select_set(True)
        except Exception:
            pass
    for o in old_selected:
        try:
            o.select_set(True)
        except Exception:
            pass

    if applied:
        log(f"  Applied {applied} non-armature modifiers on {mesh_obj.name}")
    return applied


def clean_mesh(obj, preserve_shape_keys=False):
    if preserve_shape_keys and obj.data.shape_keys and len(obj.data.shape_keys.key_blocks) > 1:
        log(f"  Mesh clean skipped ({obj.name}): Blend Shapes preserved")
        return

    if any(mod.type == 'SURFACE_DEFORM' for mod in obj.modifiers):
        log(f"  Mesh clean skipped ({obj.name}): Surface Deform present")
        return

    select_only(obj)
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.dissolve_degenerate(threshold=0.0001)
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception as e:
        log(f"  Mesh clean skipped ({obj.name}): {e}")
        ensure_object_mode()
