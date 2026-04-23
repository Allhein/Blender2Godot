# ════════════════════════════════════════════════════════════════════
# B2G — material_bake.py
# Per-channel PBR material baking with disk cache verification.
# Bakes: Base Color (+ Alpha), Metallic/Roughness (ORM), Normal.
# Inspired by goblend's per-channel bake approach.
# ════════════════════════════════════════════════════════════════════

import bpy
import os
import re
from .utils import log, select_only, ensure_object_mode

BAKE_RESOLUTION = 2048
_BLENDER_DUP_SUFFIX_RE = re.compile(r'\.\d{3}$')


# ────────────────────────────────────────────────────────────────
# Disk cache verification
# ────────────────────────────────────────────────────────────────

def _cache_path(bake_dir, obj_name, mat_name, channel):
    """Build a deterministic path for a cached bake texture."""
    safe = _cache_token(obj_name, mat_name, channel)
    return os.path.join(bake_dir, safe + ".png") if bake_dir else ""


def _stable_cache_name(name):
    """Strip Blender's duplicate suffix so cache keys survive .001/.002 churn."""
    if not name:
        return ""
    return _BLENDER_DUP_SUFFIX_RE.sub("", str(name))


def _cache_token(obj_name, mat_name, channel):
    stable_obj = _stable_cache_name(obj_name)
    stable_mat = _stable_cache_name(mat_name)
    return re.sub(r'[\\/:*?"<>|]', '_', f"{stable_obj}_{stable_mat}_{channel}")


def _abs_norm_path(path):
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.abspath(bpy.path.abspath(path)))
    except Exception:
        return os.path.normcase(os.path.abspath(path))


def _load_cached_image(path, name, color_space='sRGB'):
    """Try to load a previously baked image from disk. Returns image or None."""
    if not path or not os.path.isfile(path):
        return None

    want_path = _abs_norm_path(path)

    if name in bpy.data.images:
        img = bpy.data.images[name]
        img_path = _abs_norm_path(getattr(img, "filepath_raw", "") or img.filepath)
        if (
            getattr(img, "source", "") != 'FILE'
            or not img_path
            or img_path != want_path
            or not os.path.isfile(img_path)
        ):
            try:
                bpy.data.images.remove(img)
            except Exception:
                pass
        else:
            # Verify file hasn't been deleted/corrupted
            try:
                img.reload()
                img.colorspace_settings.name = color_space
                return img
            except Exception:
                try:
                    bpy.data.images.remove(img)
                except Exception:
                    pass

    # Prefer loading by absolute path to avoid stale in-memory/generated images.
    load_path = os.path.abspath(path)
    try:
        img = bpy.data.images.load(load_path, check_existing=True)
        if name not in bpy.data.images:
            img.name = name
        img.source = 'FILE'
        img.filepath = load_path
        img.colorspace_settings.name = color_space
        try:
            img.reload()
        except Exception:
            pass
        return img
    except Exception:
        return None


# ────────────────────────────────────────────────────────────────
# Internal bake helpers
# ────────────────────────────────────────────────────────────────

def _ensure_uv(obj):
    """Add UVs if missing before baking."""
    if not obj.data.uv_layers:
        select_only(obj)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.uv.smart_project(angle_limit=66.0, island_margin=0.02)
        bpy.ops.object.mode_set(mode='OBJECT')
        log(f"  Smart UV added: {obj.name}")


def _create_bake_image(name, resolution, alpha=False, color_space='sRGB'):
    """Create a new image for baking."""
    if name in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[name])
    img = bpy.data.images.new(name, resolution, resolution, alpha=alpha)
    img.colorspace_settings.name = color_space
    return img


def _do_bake(mat, img, bake_type='EMIT'):
    """Set target node for bake and execute."""
    nodes = mat.node_tree.nodes
    tex_node = nodes.new(type='ShaderNodeTexImage')
    tex_node.image = img
    tex_node.name = "__B2G_BAKE_TARGET__"
    nodes.active = tex_node

    try:
        bpy.ops.object.bake(
            type=bake_type,
            pass_filter={'COLOR'} if bake_type == 'DIFFUSE' else set(),
            use_selected_to_active=False,
            save_mode='INTERNAL',
        )
        return True
    except Exception as e:
        log(f"    BAKE FAILED: {e}")
        return False
    finally:
        if tex_node.name in nodes:
            nodes.remove(tex_node)


def _bake_via_emission(mat, img, source_socket, mat_output_node, bsdf_node):
    """Bake a single channel by routing it through an Emission node.

    This is the goblend approach: create an emission node, link the desired
    socket to Emission Color, bake EMIT, then restore.
    """
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    # Save original surface link
    original_link_from = None
    for link in links:
        if link.to_socket == mat_output_node.inputs['Surface']:
            original_link_from = link.from_socket
            break

    # Create emission and route source into it
    emission = nodes.new(type='ShaderNodeEmission')
    emission.name = "__B2G_BAKE_EMISSION__"
    links.new(source_socket, emission.inputs['Color'])
    links.new(emission.outputs['Emission'], mat_output_node.inputs['Surface'])

    # Create target image node
    tex_node = nodes.new(type='ShaderNodeTexImage')
    tex_node.image = img
    tex_node.name = "__B2G_BAKE_TARGET__"
    nodes.active = tex_node

    success = False
    try:
        bpy.ops.object.bake(
            type='EMIT',
            use_selected_to_active=False,
            save_mode='INTERNAL',
        )
        # Validate the image actually received pixel data.
        # Blender sometimes reports success but the image has no ImBuf
        # (e.g. object with wrong UV mapping or Cycles couldn't render).
        if not getattr(img, 'has_data', False):
            # Fallback: try accessing pixels length
            try:
                _px_len = len(img.pixels)
                success = _px_len > 0
            except Exception:
                success = False
            if not success:
                log(f"    BAKE WARNING: image '{img.name}' has no pixel data after bake")
        else:
            success = True
    except Exception as e:
        log(f"    BAKE FAILED: {e}")

    # Cleanup: remove temp nodes, restore original link
    nodes.remove(tex_node)
    nodes.remove(emission)
    if original_link_from:
        links.new(original_link_from, mat_output_node.inputs['Surface'])

    return success


def _save_image(img, path):
    """Save image to disk.  Returns True on success."""
    if not path:
        return False
    try:
        out_dir = os.path.dirname(path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        abs_path = os.path.abspath(path)

        # Use save_render() which works directly from the in-memory buffer.
        # Setting img.source = 'FILE' before save() can discard the pixel
        # buffer in Blender 4.5+, causing "no image data" errors.
        scene = bpy.context.scene
        old_format = scene.render.image_settings.file_format
        old_color = scene.render.image_settings.color_mode
        old_depth = scene.render.image_settings.color_depth
        try:
            scene.render.image_settings.file_format = 'PNG'
            scene.render.image_settings.color_mode = 'RGBA' if img.channels >= 4 else 'RGB'
            scene.render.image_settings.color_depth = '8'
            img.save_render(filepath=abs_path, scene=scene)
        finally:
            scene.render.image_settings.file_format = old_format
            scene.render.image_settings.color_mode = old_color
            scene.render.image_settings.color_depth = old_depth

        # Now reload as a FILE-backed image so glTF exporter can reference it
        img.source = 'FILE'
        img.filepath = abs_path
        img.filepath_raw = abs_path

        log(f"    Saved: {abs_path}")
        return True
    except Exception as e:
        log(f"    SAVE FAILED ({img.name}): {e}")
        return False


# ────────────────────────────────────────────────────────────────
# Per-channel baking
# ────────────────────────────────────────────────────────────────

def _find_bsdf_and_output(mat):
    """Find the Principled BSDF and Material Output nodes."""
    bsdf = None
    output = None
    for node in mat.node_tree.nodes:
        if node.type == 'BSDF_PRINCIPLED':
            bsdf = node
        elif node.type == 'OUTPUT_MATERIAL' and node.is_active_output:
            output = node
    return bsdf, output


def _find_first_image_node(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return None
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and getattr(node, "image", None):
            return node
    return None


def _build_fallback_pbr_material(src_mat):
    """Create a minimal Principled material for non-standard source node trees."""
    new_mat = bpy.data.materials.new(name=src_mat.name + "_B2G")
    new_mat.use_nodes = True

    nn = new_mat.node_tree.nodes
    nl = new_mat.node_tree.links
    nn.clear()

    out_node = nn.new(type='ShaderNodeOutputMaterial')
    bsdf_node = nn.new(type='ShaderNodeBsdfPrincipled')
    uv_node = nn.new(type='ShaderNodeTexCoord')

    uv_node.location = (-700, 250)
    bsdf_node.location = (-100, 250)
    out_node.location = (220, 250)
    nl.new(bsdf_node.outputs['BSDF'], out_node.inputs['Surface'])

    img_node = _find_first_image_node(src_mat)
    if img_node and img_node.image:
        tex_node = nn.new(type='ShaderNodeTexImage')
        tex_node.image = img_node.image
        tex_node.location = (-420, 420)
        nl.new(uv_node.outputs['UV'], tex_node.inputs['Vector'])
        nl.new(tex_node.outputs['Color'], bsdf_node.inputs['Base Color'])

        if getattr(tex_node.image, "channels", 3) >= 4 and _mat_uses_alpha_blend(src_mat):
            nl.new(tex_node.outputs['Alpha'], bsdf_node.inputs['Alpha'])
            try:
                new_mat.blend_method = getattr(src_mat, 'blend_method', 'OPAQUE')
                new_mat.shadow_method = getattr(src_mat, 'shadow_method', 'OPAQUE')
            except Exception:
                pass
    else:
        try:
            bsdf_node.inputs['Base Color'].default_value = src_mat.diffuse_color
        except Exception:
            pass

    return new_mat


def _get_source_socket(bsdf, input_name):
    """Get the socket feeding an input, or create a value node for defaults."""
    inp = bsdf.inputs.get(input_name)
    if not inp:
        return None
    if inp.is_linked:
        return inp.links[0].from_socket
    return None


def _mat_uses_alpha_blend(mat):
    """Check if a material actually uses alpha blending/clipping.

    Smutbase models often have the Alpha input connected but the material
    blend_method set to 'OPAQUE', meaning the alpha is unused visually.
    We only want to bake+enable alpha in the exported material when the
    source material ACTUALLY renders with transparency.
    """
    if not mat:
        return False
    # Blender 3.x / 4.x EEVEE blend modes
    blend = getattr(mat, 'blend_method', 'OPAQUE')
    if blend in ('HASHED', 'BLEND', 'CLIP'):
        return True
    # Blender 4.x may also use alpha_threshold or surface attributes
    if getattr(mat, 'use_backface_culling', False) and blend != 'OPAQUE':
        return True
    return False

def _bake_base_color(obj, mat, bsdf, mat_output, bake_dir, resolution):
    """Bake Base Color channel (+ alpha if the material actually uses transparency)."""
    cache_name = _cache_token(obj.name, mat.name, "BaseColor")
    cache_path = _cache_path(bake_dir, obj.name, mat.name, "BaseColor")

    cached = _load_cached_image(cache_path, cache_name, 'sRGB')
    if cached:
        log(f"  CACHE HIT: BaseColor for {mat.name}")
        return cached, _mat_uses_alpha_blend(mat)

    # Check if alpha is truly meaningful (connected AND material uses blending)
    alpha_input = bsdf.inputs.get('Alpha')
    has_meaningful_alpha = (
        alpha_input
        and alpha_input.is_linked
        and _mat_uses_alpha_blend(mat)
    )

    img = _create_bake_image(cache_name, resolution, alpha=has_meaningful_alpha, color_space='sRGB')

    base_color = bsdf.inputs.get('Base Color')
    if base_color and base_color.is_linked:
        source = base_color.links[0].from_socket
        success = _bake_via_emission(mat, img, source, mat_output, bsdf)
    else:
        # No connection: bake the default color via a dummy emission
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        rgb_node = nodes.new(type='ShaderNodeRGB')
        rgb_node.outputs[0].default_value = base_color.default_value if base_color else (0.8, 0.8, 0.8, 1.0)
        links.new(rgb_node.outputs[0], base_color)
        source = base_color.links[0].from_socket
        success = _bake_via_emission(mat, img, source, mat_output, bsdf)
        nodes.remove(rgb_node)

    if success:
        # If alpha is meaningfully connected AND material uses blending, bake alpha
        if has_meaningful_alpha:
            _bake_alpha_channel(mat, img, alpha_input, mat_output, bsdf)
        _save_image(img, cache_path)
    return (img if success else None), has_meaningful_alpha


def _bake_alpha_channel(mat, img, alpha_input, mat_output, bsdf):
    """Bake alpha channel separately and combine with RGB."""
    if not alpha_input.is_linked:
        return

    rgb_pixels = list(img.pixels)
    alpha_source = alpha_input.links[0].from_socket

    # Create a temporary image to bake alpha into via emission Color
    alpha_img_name = img.name + "_ALPHA_TMP"
    alpha_img = _create_bake_image(alpha_img_name, img.size[0], alpha=False, color_space='Non-Color')

    # Bake alpha source through emission Color (not Strength!)
    success = _bake_via_emission(mat, alpha_img, alpha_source, mat_output, bsdf)

    if success:
        alpha_pixels = list(alpha_img.pixels)

        # Combine: RGB from color bake, A from alpha bake (using R channel
        # of the emission bake, since the alpha signal is rendered as grayscale)
        final_pixels = []
        for i in range(0, len(rgb_pixels), 4):
            # Corresponding position in alpha image (which is also RGBA)
            final_pixels.extend([
                rgb_pixels[i],
                rgb_pixels[i + 1],
                rgb_pixels[i + 2],
                alpha_pixels[i],  # R channel contains the alpha value
            ])
        img.pixels = final_pixels
    else:
        log(f"    Alpha bake failed, keeping RGB only")

    # Cleanup temporary alpha image
    try:
        bpy.data.images.remove(alpha_img)
    except Exception:
        pass


def _bake_orm(obj, mat, bsdf, mat_output, bake_dir, resolution):
    """Bake ORM (Occlusion/Roughness/Metallic) packed texture.

    R = AO (white if not connected)
    G = Roughness
    B = Metallic

    This is the Godot-standard ORM packing format.
    """
    cache_name = _cache_token(obj.name, mat.name, "ORM")
    cache_path = _cache_path(bake_dir, obj.name, mat.name, "ORM")

    cached = _load_cached_image(cache_path, cache_name, 'Non-Color')
    if cached:
        log(f"  CACHE HIT: ORM for {mat.name}")
        return cached

    metallic_input = bsdf.inputs.get('Metallic')
    roughness_input = bsdf.inputs.get('Roughness')

    has_metallic = metallic_input and (metallic_input.is_linked or metallic_input.default_value > 0.001)
    has_roughness = roughness_input is not None

    if not has_metallic and not has_roughness:
        return None  # Skip ORM if nothing to bake

    img = _create_bake_image(cache_name, resolution, alpha=False, color_space='Non-Color')

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    # Create combine node: R=AO(white), G=Roughness, B=Metallic
    combine = nodes.new(type='ShaderNodeCombineColor')
    combine.name = "__B2G_ORM_COMBINE__"

    # AO: white by default (= 1.0)
    combine.inputs[0].default_value = 1.0

    # Roughness
    if roughness_input and roughness_input.is_linked:
        links.new(roughness_input.links[0].from_socket, combine.inputs[1])
    else:
        combine.inputs[1].default_value = roughness_input.default_value if roughness_input else 0.5

    # Metallic
    if metallic_input and metallic_input.is_linked:
        links.new(metallic_input.links[0].from_socket, combine.inputs[2])
    else:
        combine.inputs[2].default_value = metallic_input.default_value if metallic_input else 0.0

    success = _bake_via_emission(mat, img, combine.outputs[0], mat_output, bsdf)

    nodes.remove(combine)

    if success:
        _save_image(img, cache_path)
    return img if success else None


def _bake_normal(obj, mat, bsdf, mat_output, bake_dir, resolution):
    """Bake Normal map using Blender's built-in NORMAL bake type."""
    cache_name = _cache_token(obj.name, mat.name, "Normal")
    cache_path = _cache_path(bake_dir, obj.name, mat.name, "Normal")

    cached = _load_cached_image(cache_path, cache_name, 'Non-Color')
    if cached:
        log(f"  CACHE HIT: Normal for {mat.name}")
        return cached

    normal_input = bsdf.inputs.get('Normal')
    if not normal_input or not normal_input.is_linked:
        return None  # No normal map to bake

    img = _create_bake_image(cache_name, resolution, alpha=False, color_space='Non-Color')

    nodes = mat.node_tree.nodes
    tex_node = nodes.new(type='ShaderNodeTexImage')
    tex_node.image = img
    tex_node.name = "__B2G_BAKE_TARGET__"
    nodes.active = tex_node

    scene = bpy.context.scene
    scene.render.bake.normal_space = 'TANGENT'

    success = False
    try:
        bpy.ops.object.bake(
            type='NORMAL',
            use_selected_to_active=False,
            save_mode='INTERNAL',
        )
        success = True
    except Exception as e:
        log(f"    Normal bake failed: {e}")

    nodes.remove(tex_node)

    if success:
        _save_image(img, cache_path)
    return img if success else None


# ────────────────────────────────────────────────────────────────
# Main entry: per-channel PBR bake
# ────────────────────────────────────────────────────────────────

def bake_materials_for_object(obj, bake_dir, resolution=BAKE_RESOLUTION):
    """Bake all materials on an object to PBR textures.

    For each material slot:
      1. Base Color (+ Alpha if connected)
      2. ORM packed (Occlusion/Roughness/Metallic) — Godot standard
      3. Normal map

    Uses disk cache: if a baked image already exists on disk with the
    expected filename, it is loaded instead of re-baking.
    """
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    ensure_object_mode()

    _ensure_uv(obj)
    select_only(obj)

    baked_materials = {}

    for slot_idx, slot in enumerate(obj.material_slots):
        mat = slot.material
        if mat is None:
            continue
        if not mat.use_nodes:
            mat.use_nodes = True

        bsdf, mat_output = _find_bsdf_and_output(mat)
        if not bsdf or not mat_output:
            # No Principled BSDF — build a clean fallback PBR material
            # from whatever image textures exist in the node tree.
            # Keeping the raw original would export procedural nodes
            # that glTF/Godot cannot interpret.
            fallback = _build_fallback_pbr_material(mat)
            baked_materials[slot_idx] = fallback
            log(
                f"  Slot [{slot_idx}] '{mat.name}': fallback PBR "
                f"(no Principled BSDF/Output → {fallback.name})"
            )
            continue

        log(f"  Baking slot [{slot_idx}] '{mat.name}' on '{obj.name}'")

        try:
            # Re-select the object before each slot bake to ensure valid Cycles context
            select_only(obj)

            # Bake channels
            base_color_img, uses_alpha = _bake_base_color(obj, mat, bsdf, mat_output, bake_dir, resolution)
            orm_img = _bake_orm(obj, mat, bsdf, mat_output, bake_dir, resolution)
            normal_img = _bake_normal(obj, mat, bsdf, mat_output, bake_dir, resolution)

            # If ALL channel bakes failed, keep the original material
            if not base_color_img and not orm_img and not normal_img:
                log(f"  WARNING: All bakes failed for slot [{slot_idx}] '{mat.name}' — keeping original")
                kept = mat.copy()
                kept.name = mat.name + "_B2G_KEEP"
                baked_materials[slot_idx] = kept
                continue

            # Build clean PBR material
            new_mat = bpy.data.materials.new(name=mat.name + "_B2G")
            new_mat.use_nodes = True
            nn = new_mat.node_tree.nodes
            nl = new_mat.node_tree.links
            nn.clear()

            out_node = nn.new(type='ShaderNodeOutputMaterial')
            bsdf_node = nn.new(type='ShaderNodeBsdfPrincipled')
            uv_node = nn.new(type='ShaderNodeTexCoord')

            uv_node.location = (-900, 300)
            out_node.location = (400, 300)
            bsdf_node.location = (100, 300)

            nl.new(bsdf_node.outputs['BSDF'], out_node.inputs['Surface'])

            x_offset = -500

            # Base Color
            if base_color_img:
                img_node = nn.new(type='ShaderNodeTexImage')
                img_node.image = base_color_img
                img_node.location = (x_offset, 500)
                nl.new(uv_node.outputs['UV'], img_node.inputs['Vector'])
                nl.new(img_node.outputs['Color'], bsdf_node.inputs['Base Color'])
                if uses_alpha and base_color_img.channels >= 4:
                    nl.new(img_node.outputs['Alpha'], bsdf_node.inputs['Alpha'])
                    # Copy the blend method from the ORIGINAL material
                    try:
                        new_mat.blend_method = getattr(mat, 'blend_method', 'OPAQUE')
                        new_mat.shadow_method = getattr(mat, 'shadow_method', 'OPAQUE')
                    except Exception:
                        pass

            # ORM
            if orm_img:
                orm_node = nn.new(type='ShaderNodeTexImage')
                orm_node.image = orm_img
                orm_node.location = (x_offset, 200)
                nl.new(uv_node.outputs['UV'], orm_node.inputs['Vector'])

                separate = nn.new(type='ShaderNodeSeparateColor')
                separate.location = (x_offset + 300, 200)
                nl.new(orm_node.outputs['Color'], separate.inputs['Color'])
                # G = Roughness, B = Metallic
                nl.new(separate.outputs[1], bsdf_node.inputs['Roughness'])
                nl.new(separate.outputs[2], bsdf_node.inputs['Metallic'])

            # Normal
            if normal_img:
                norm_tex = nn.new(type='ShaderNodeTexImage')
                norm_tex.image = normal_img
                norm_tex.location = (x_offset, -100)
                nl.new(uv_node.outputs['UV'], norm_tex.inputs['Vector'])

                norm_map = nn.new(type='ShaderNodeNormalMap')
                norm_map.location = (x_offset + 300, -100)
                nl.new(norm_tex.outputs['Color'], norm_map.inputs['Color'])
                nl.new(norm_map.outputs['Normal'], bsdf_node.inputs['Normal'])

            baked_materials[slot_idx] = new_mat

        except Exception as e:
            log(f"  ERROR baking slot [{slot_idx}] '{mat.name}': {e}")
            log(f"  Keeping original material for this slot")
            kept = mat.copy()
            kept.name = mat.name + "_B2G_KEEP"
            baked_materials[slot_idx] = kept

    for slot_idx, new_mat in baked_materials.items():
        obj.material_slots[slot_idx].material = new_mat
        log(f"  Slot {slot_idx} → {new_mat.name}")
