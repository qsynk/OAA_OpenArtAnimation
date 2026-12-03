"""Blender side of the previs: build the set and stand-in characters, pose, render passes.

Everything here runs on the Blender thread (oaa.blender.thread). Characters
are simple proxies (spheres, capsules, cones) with a small rig of pivots
driven by the layout's channels. Each drawing renders to a multi-part EXR
with the passes the painter needs: diffuse colour, direct diffuse light,
depth, normal and object index.
"""

from __future__ import annotations

import math
import random
from typing import Any

from .layout import CharacterSpec, SetLayout

SUN_DIRECTION = (0.26, 0.95, 0.21)  # towards the sun: low, over the city, a little to the right
SUN_COLOR = "#ffb27a"
SUN_ENERGY = 3.2

# object pass indices (exact in half-float EXR up to 2048): set 1-999, characters 1000+ (30 each), props 1800+
UNLIT_PARTS = ("glint",)


def srgb_to_linear(hex_color: str) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (out[0], out[1], out[2], 1.0)


class PrevisScene:
    """Holds the Blender objects for one set and its characters."""

    def __init__(self, set_layout: SetLayout, chars: dict[str, CharacterSpec], props: dict[str, dict],
                 width: int, height: int, samples: int, seed: int = 3) -> None:
        import bpy

        self.bpy = bpy
        self.layout = set_layout
        self.chars = chars
        self.rigs: dict[str, dict[str, Any]] = {}
        self.props: dict[str, Any] = {}
        self.index_info: dict[int, dict] = {}
        self._materials: dict[str, Any] = {}
        self._next_bg_index = 1
        self.rng = random.Random(seed)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        self.scene = sc
        sc.render.engine = "CYCLES"
        sc.cycles.device = "CPU"
        sc.cycles.samples = samples
        sc.cycles.use_denoising = False
        sc.cycles.max_bounces = 0
        sc.cycles.diffuse_bounces = 0
        sc.cycles.glossy_bounces = 0
        sc.cycles.transparent_max_bounces = 2
        sc.cycles.seed = 1
        sc.render.use_persistent_data = True
        sc.render.resolution_x, sc.render.resolution_y = width, height
        sc.render.resolution_percentage = 100
        sc.render.film_transparent = True
        sc.render.use_compositing = False
        sc.render.use_sequencer = False
        sc.render.image_settings.media_type = "MULTI_LAYER_IMAGE"
        sc.render.image_settings.file_format = "OPEN_EXR_MULTILAYER"
        sc.render.image_settings.color_depth = "16"
        vl = sc.view_layers[0]
        for flag in ("use_pass_diffuse_color", "use_pass_diffuse_direct", "use_pass_z",
                     "use_pass_normal", "use_pass_object_index", "use_pass_emit"):
            setattr(vl, flag, True)

        world = bpy.data.worlds.new("OAAWorld")
        world.color = (0.0, 0.0, 0.0)
        sc.world = world

        self._build_sun()
        cam_data = bpy.data.cameras.new("Camera")
        cam_data.sensor_width = 36.0
        cam_data.sensor_fit = "HORIZONTAL"
        cam_data.clip_start = 0.05
        cam_data.clip_end = 2000.0
        self.camera = bpy.data.objects.new("Camera", cam_data)
        sc.collection.objects.link(self.camera)
        sc.camera = self.camera

        if set_layout.build == "rooftop.school":
            self._build_rooftop()
        for spec in chars.values():
            self.rigs[spec.id] = self._build_character(spec)
        for prop_id, opts in props.items():
            self.props[prop_id] = self._build_prop(prop_id, opts)

    # --- helpers ------------------------------------------------------------------

    def material(self, hex_color: str) -> Any:
        mat = self._materials.get(hex_color)
        if mat is None:
            mat = self.bpy.data.materials.new(f"m{hex_color}")
            mat.use_nodes = True
            bsdf = mat.node_tree.nodes.get("Principled BSDF")
            bsdf.inputs["Base Color"].default_value = srgb_to_linear(hex_color)
            bsdf.inputs["Roughness"].default_value = 1.0
            if "Specular IOR Level" in bsdf.inputs:
                bsdf.inputs["Specular IOR Level"].default_value = 0.0
            self._materials[hex_color] = mat
        return mat

    def window_material(self, wall_hex: str, seed: int) -> Any:
        """City facades: a window grid in world space, some windows lit (the Emit pass)."""
        bpy = self.bpy
        mat = bpy.data.materials.new(f"city{wall_hex}")
        mat.use_nodes = True
        nt = mat.node_tree
        nodes, links = nt.nodes, nt.links
        bsdf = nodes.get("Principled BSDF")
        bsdf.inputs["Roughness"].default_value = 1.0
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.0
        geo = nodes.new("ShaderNodeNewGeometry")
        pos = nodes.new("ShaderNodeSeparateXYZ")
        links.new(geo.outputs["Position"], pos.inputs[0])
        across = nodes.new("ShaderNodeMath")
        across.operation = "ADD"
        links.new(pos.outputs["X"], across.inputs[0])
        links.new(pos.outputs["Y"], across.inputs[1])
        uv = nodes.new("ShaderNodeCombineXYZ")
        links.new(across.outputs[0], uv.inputs["X"])
        links.new(pos.outputs["Z"], uv.inputs["Y"])
        uv.inputs["Z"].default_value = float(seed) * 7.3

        def bricks(c1, c2, mortar):
            b = nodes.new("ShaderNodeTexBrick")
            b.offset = 0.0
            b.squash_frequency = 1
            links.new(uv.outputs[0], b.inputs["Vector"])
            b.inputs["Scale"].default_value = 1.0
            b.inputs["Brick Width"].default_value = 2.4
            b.inputs["Row Height"].default_value = 3.1
            b.inputs["Mortar Size"].default_value = 0.75
            b.inputs["Mortar Smooth"].default_value = 0.0
            b.inputs["Color1"].default_value = c1
            b.inputs["Color2"].default_value = c2
            b.inputs["Mortar"].default_value = mortar
            return b

        wall = srgb_to_linear(wall_hex)
        glass = bricks(srgb_to_linear("#3f455c"), srgb_to_linear("#5d6480"), wall)
        lights = bricks((0, 0, 0, 1), (1, 1, 1, 1), (0, 0, 0, 1))
        normal = nodes.new("ShaderNodeSeparateXYZ")
        links.new(geo.outputs["Normal"], normal.inputs[0])
        upright = nodes.new("ShaderNodeMath")
        upright.operation = "ABSOLUTE"
        links.new(normal.outputs["Z"], upright.inputs[0])
        facade = nodes.new("ShaderNodeMath")
        facade.operation = "LESS_THAN"
        links.new(upright.outputs[0], facade.inputs[0])
        facade.inputs[1].default_value = 0.5
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        rgba = [i for i in mix.inputs if i.type == "RGBA"]
        links.new(facade.outputs[0], mix.inputs["Factor"])
        rgba[0].default_value = wall
        links.new(glass.outputs["Color"], rgba[1])
        links.new(mix.outputs[[i for i, o in enumerate(mix.outputs) if o.type == "RGBA"][0]], bsdf.inputs["Base Color"])
        lit = nodes.new("ShaderNodeMath")
        lit.operation = "GREATER_THAN"
        links.new(lights.outputs["Color"], lit.inputs[0])
        lit.inputs[1].default_value = 0.7
        on_facade = nodes.new("ShaderNodeMath")
        on_facade.operation = "MULTIPLY"
        links.new(lit.outputs[0], on_facade.inputs[0])
        links.new(facade.outputs[0], on_facade.inputs[1])
        links.new(on_facade.outputs[0], bsdf.inputs["Emission Strength"])
        bsdf.inputs["Emission Color"].default_value = srgb_to_linear("#ffc98a")
        return mat

    def _finish(self, obj: Any, color: str, index: int | None = None, kind: str = "bg",
                parent: Any = None, smooth: bool = True, part: str = "") -> Any:
        if obj.data and hasattr(obj.data, "materials"):
            obj.data.materials.clear()
            obj.data.materials.append(self.material(color))
            if smooth and hasattr(obj.data, "polygons"):
                for poly in obj.data.polygons:
                    poly.use_smooth = True
        if index is None:
            index = self._next_bg_index
            self._next_bg_index += 1
            if index >= 1000:
                raise ValueError("too many set objects for the pass-index ranges")
        obj.pass_index = index
        self.index_info[index] = {"kind": kind, "part": part}
        if parent is not None:
            obj.parent = parent
        return obj

    def _add(self, op: str, **kwargs: Any) -> Any:
        getattr(self.bpy.ops.mesh, op)(**kwargs)
        return self.bpy.context.object

    def _empty(self, name: str, loc=(0, 0, 0), parent: Any = None) -> Any:
        obj = self.bpy.data.objects.new(name, None)
        self.scene.collection.objects.link(obj)
        obj.location = loc
        if parent is not None:
            obj.parent = parent
        return obj

    def _box(self, loc, size, color, **kw) -> Any:
        obj = self._add("primitive_cube_add", size=1.0, location=loc)
        obj.scale = size
        return self._finish(obj, color, smooth=False, **kw)

    # --- set ------------------------------------------------------------------------

    def _build_sun(self) -> None:
        from mathutils import Vector

        bpy = self.bpy
        data = bpy.data.lights.new("Sun", "SUN")
        data.energy = SUN_ENERGY
        data.angle = 0.0  # hard cast shadows, as painted
        data.color = srgb_to_linear(SUN_COLOR)[:3]
        sun = bpy.data.objects.new("Sun", data)
        self.scene.collection.objects.link(sun)
        sun.rotation_euler = Vector(SUN_DIRECTION).normalized().to_track_quat("Z", "Y").to_euler()

    def _build_rooftop(self) -> None:
        bpy = self.bpy
        fy = self.layout.fence_y
        # roof slab and walkway tiles
        self._box((0, -0.75, -0.15), (18.0, 14.5, 0.3), "#9c958c")
        for i, x in enumerate(range(-8, 9, 2)):
            for j, y in enumerate(range(-7, 6, 2)):
                shade = ("#a59e94", "#98918a")[(i + j) % 2]
                self._box((x, y + 0.2, 0.004), (1.92, 1.92, 0.01), shade)
        # parapets on the sides and back
        for x in (-9.1, 9.1):
            self._box((x, -0.75, 0.55), (0.25, 14.5, 1.1), "#c8c0b4")
        self._box((0, -8.1, 0.55), (18.4, 0.25, 1.1), "#c8c0b4")
        # fence on the city side: kerb, posts, rails and a wire grid
        self._box((0, fy, 0.15), (18.4, 0.3, 0.3), "#c8c0b4")
        fence_color = "#5d6b70"
        for x in [x * 2.0 for x in range(-4, 5)] + [-9.0, 9.0]:
            post = self._add("primitive_cylinder_add", radius=0.045, depth=2.2, location=(x, fy, 1.4), vertices=12)
            self._finish(post, fence_color)
        for z in (0.32, 1.4, 2.48):
            rail = self._add("primitive_cylinder_add", radius=0.03, depth=18.2, location=(0, fy, z), vertices=10)
            rail.rotation_euler = (0, math.radians(90), 0)
            self._finish(rail, fence_color)
        grid = self._add("primitive_grid_add", x_subdivisions=120, y_subdivisions=16, size=1.0, location=(0, fy + 0.01, 1.4))
        grid.scale = (18.0, 2.15, 1.0)
        grid.rotation_euler = (math.radians(90), 0, 0)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)  # wire width in metres
        wire = grid.modifiers.new("wire", "WIREFRAME")
        wire.thickness = 0.012
        self._finish(grid, "#6f7d82", part="fence.wire")
        self.index_info[grid.pass_index]["noline"] = True  # finer than a drawn line: painted as texture
        # stairwell with the metal door
        self._box((-8.9, -0.6, 1.5), (4.4, 5.0, 3.0), "#ddd4c6")
        self._box((-8.9, -0.6, 3.08), (4.8, 5.4, 0.16), "#b9b0a3")
        self._box((-6.69, 0.2, 1.05), (0.04, 1.0, 2.1), "#6f7c84")
        self._box((-6.66, 0.55, 1.05), (0.03, 0.06, 0.1), "#c9d0d4")
        # water tank on legs
        for dx, dy in ((-0.8, -0.8), (0.8, -0.8), (-0.8, 0.8), (0.8, 0.8)):
            leg = self._add("primitive_cylinder_add", radius=0.06, depth=1.3, location=(6.4 + dx, 1.8 + dy, 0.65), vertices=10)
            self._finish(leg, "#7b8488")
        tank = self._add("primitive_cylinder_add", radius=1.15, depth=1.9, location=(6.4, 1.8, 2.25), vertices=48)
        self._finish(tank, "#d3cec4")
        lid = self._add("primitive_cone_add", radius1=1.2, radius2=0.2, depth=0.35, location=(6.4, 1.8, 3.37), vertices=48)
        self._finish(lid, "#bfb9ae")
        band = self._add("primitive_cylinder_add", radius=1.17, depth=0.08, location=(6.4, 1.8, 2.0), vertices=48)
        self._finish(band, "#8f8a82")
        # bench and vents
        self._box((3.2, 4.4, 0.45), (1.7, 0.42, 0.06), "#8a6a4f")
        for dx in (-0.7, 0.7):
            self._box((3.2 + dx, 4.4, 0.21), (0.06, 0.38, 0.42), "#5c5650")
        for x, y in ((-5.4, -5.5), (-4.2, -5.5)):
            self._box((x, y, 0.4), (0.9, 0.9, 0.8), "#a7a299")
        # the city below and the hills behind it
        rng = self.rng
        palette = ("#8b90a6", "#9c94a8", "#7f8aa0", "#a8a0b0", "#9197a8", "#8e8aa0")
        city = {color: self.window_material(color, i) for i, color in enumerate(palette)}
        for _ in range(110):
            x = rng.uniform(-170, 170)
            y = rng.uniform(26, 280)
            w, d = rng.uniform(7, 24), rng.uniform(7, 24)
            top = rng.uniform(-26, 3) + (y - 26) * 0.085  # lower near the school, taller towards downtown
            base = -60.0
            color = rng.choice(palette)
            box = self._box((x, y, (top + base) / 2), (w, d, top - base), color)
            box.data.materials[0] = city[color]
        ridge = self._add("primitive_cylinder_add", radius=900, depth=40, location=(0, 1150, -10), vertices=64)
        ridge.scale = (1.4, 0.35, 1.0)
        self._finish(ridge, "#6e6a8e")

    # --- characters ------------------------------------------------------------------

    OUTFITS = {
        "gakuran": {"top": "#262b3b", "legs": "#262b3b", "accent": "#c9a74a"},
        "sailor": {"top": "#eef0f3", "legs": "#f0d2c2", "skirt": "#28345a", "accent": "#c23a3a", "collar": "#28345a"},
        "casual": {"top": "#7f97b5", "legs": "#3d4454", "accent": "#e0e0e0"},
    }
    SKIN = "#f3d5c3"

    def _build_character(self, spec: CharacterSpec) -> dict[str, Any]:
        from mathutils import Vector  # noqa: F401 - imported for Blender's side effects on bpy types

        base = 1000 + spec.index * 30
        counter = iter(range(base, base + 30))
        outfit = self.OUTFITS.get(spec.outfit, self.OUTFITS["casual"])
        H, hh = spec.height, spec.head_h
        hip_z = H * 0.5
        shoulder_z = H - hh * 1.35
        sw = hh * spec.shoulders
        name = spec.id

        def part(obj, color, label, parent, smooth=True, index=None):
            index = next(counter) if index is None else index
            return self._finish(obj, color, index, kind="char", parent=parent, smooth=smooth, part=f"{name}.{label}")

        root = self._empty(f"{name}_root")
        hips = self._empty(f"{name}_hips", (0, 0, hip_z), root)
        torso_h = shoulder_z - hip_z
        torso = self._add("primitive_uv_sphere_add", radius=1.0, location=(0, 0, 0), segments=24, ring_count=12)
        torso.scale = (sw / 2 * 1.05, hh * 0.42, torso_h / 2 + 0.09)
        torso.location = (0, 0, torso_h / 2 + 0.02)
        part(torso, outfit["top"], "torso", hips)
        if "collar" in outfit:
            collar = self._add("primitive_uv_sphere_add", radius=1.0, segments=20, ring_count=10)
            collar.scale = (sw / 2 * 0.95, hh * 0.38, 0.07)
            collar.location = (0, -0.03, torso_h - 0.02)
            part(collar, outfit["collar"], "collar", hips)
        scarf = self._add("primitive_uv_sphere_add", radius=1.0, segments=12, ring_count=8)
        scarf.scale = (0.035, 0.03, 0.045) if spec.build == "f" else (0.012, 0.012, 0.012)
        scarf.location = (0, hh * 0.42, torso_h - 0.09)
        part(scarf, outfit["accent"], "accent", hips)
        if "skirt" in outfit:
            skirt = self._add("primitive_cone_add", radius1=0.27, radius2=0.15, depth=0.36, vertices=24)
            skirt.location = (0, 0, -0.1)
            part(skirt, outfit["skirt"], "skirt", hips)
        neck = self._add("primitive_cylinder_add", radius=hh * 0.15, depth=hh * 0.5, vertices=12)
        neck.location = (0, 0, torso_h + hh * 0.12)
        part(neck, self.SKIN, "neck", hips)

        head_pivot = self._empty(f"{name}_head", (0, 0, H - hh * 1.0 - hip_z), hips)
        head = self._add("primitive_uv_sphere_add", radius=hh * 0.5, segments=32, ring_count=16)
        head.scale = (0.86, 0.9, 1.0)
        head.location = (0, 0, hh * 0.5)
        part(head, self.SKIN, "head", head_pivot)
        hair_index = next(counter)  # one region: clumps get lines from depth and normal breaks
        for obj, label in self._build_hair(spec, head_pivot):
            part(obj, spec.hair_color, label, head_pivot, index=hair_index)

        eyes = []
        for side in (-1, 1):
            eye = self._add("primitive_uv_sphere_add", radius=1.0, segments=16, ring_count=8)
            eye.scale = (hh * 0.07, hh * 0.035, hh * 0.105)
            eye.location = (side * hh * 0.17, hh * 0.385, hh * 0.45)
            part(eye, spec.eye_color, f"eye{side}", head_pivot)
            glint = self._add("primitive_uv_sphere_add", radius=hh * 0.022, segments=8, ring_count=6)
            glint.location = (side * hh * 0.17 + hh * 0.025, hh * 0.415, hh * 0.49)
            part(glint, "#ffffff", "glint", head_pivot)
            eyes.append((eye, glint))
        mouth = self._add("primitive_uv_sphere_add", radius=1.0, segments=12, ring_count=6)
        mouth.scale = (hh * 0.06, hh * 0.02, hh * 0.03)
        mouth.location = (0, hh * 0.4, hh * 0.2)
        part(mouth, "#7a3b3b", "mouth", head_pivot)
        tear = self._add("primitive_uv_sphere_add", radius=hh * 0.03, segments=10, ring_count=6)
        tear.location = (hh * 0.2, hh * 0.39, hh * 0.31)
        part(tear, "#bfe3f5", "tear", head_pivot)

        arms = {}
        arm_len = H * 0.38
        for label, side in (("arm_l", -1), ("arm_r", 1)):
            pivot = self._empty(f"{name}_{label}", (side * (sw / 2 - 0.01), 0, torso_h - 0.04), hips)
            arm = self._add("primitive_cylinder_add", radius=0.043 if spec.build == "m" else 0.037, depth=arm_len, vertices=12)
            arm.location = (0, 0, -arm_len / 2)
            part(arm, outfit["top"], f"{label}.sleeve", pivot)
            hand = self._add("primitive_uv_sphere_add", radius=0.045, segments=12, ring_count=8)
            hand.location = (0, 0, -arm_len - 0.01)
            part(hand, self.SKIN, f"{label}.hand", pivot)
            arms[label] = pivot
        legs = {}
        leg_len = hip_z - 0.04
        for label, side in (("leg_l", -1), ("leg_r", 1)):
            pivot = self._empty(f"{name}_{label}", (side * 0.085, 0, hip_z), root)
            leg = self._add("primitive_cylinder_add", radius=0.065 if spec.build == "m" else 0.052, depth=leg_len, vertices=12)
            leg.location = (0, 0, -leg_len / 2)
            part(leg, outfit["legs"], label, pivot)
            shoe = self._add("primitive_uv_sphere_add", radius=1.0, segments=12, ring_count=8)
            shoe.scale = (0.055, 0.12, 0.045)
            shoe.location = (0, 0.04, -leg_len - 0.005)
            part(shoe, "#3b302c", f"{label}.shoe", pivot)
            legs[label] = pivot
        hand_r = self._empty(f"{name}_hand_r", (0, 0.02, -arm_len - 0.05), arms["arm_r"])
        return {"root": root, "hips": hips, "head": head_pivot, "eyes": eyes, "mouth": mouth, "tear": tear,
                "arms": arms, "legs": legs, "hand_r": hand_r, "parts": [o for o in root.children_recursive]}

    def _build_hair(self, spec: CharacterSpec, parent: Any) -> list[tuple[Any, str]]:
        import bmesh

        hh = spec.head_h
        out = []
        cap = self._add("primitive_uv_sphere_add", radius=hh * 0.54, segments=32, ring_count=16)
        cap.location = (0, -hh * 0.03, hh * 0.56)
        bm = bmesh.new()
        bm.from_mesh(cap.data)
        r = hh * 0.54
        face_cut = [v for v in bm.verts if v.co.y > r * 0.2 and v.co.z < r * 0.42]
        bmesh.ops.delete(bm, geom=face_cut, context="VERTS")
        bm.to_mesh(cap.data)
        bm.free()
        out.append((cap, "hair.cap"))
        rng = random.Random(spec.index + 11)
        if spec.hair_style.startswith("spiky"):
            for i in range(9):
                a = -math.pi * 0.9 + i * (math.pi * 1.8 / 8)
                spike = self._add("primitive_cone_add", radius1=hh * 0.13, radius2=0.0, depth=hh * 0.38, vertices=8)
                dirv = (math.sin(a) * 0.8, -0.35 - 0.3 * math.cos(a) * 0.5, 0.55 + 0.25 * math.cos(a))
                spike.location = (dirv[0] * hh * 0.45, dirv[1] * hh * 0.45, hh * 0.6 + dirv[2] * hh * 0.35)
                spike.rotation_euler = (math.radians(-35 + rng.uniform(-10, 10)), math.radians(-math.degrees(a) * 0.5), a)
                out.append((spike, f"hair.spike{i}"))
            for i, x in enumerate((-0.18, 0.0, 0.18)):
                bang = self._add("primitive_cone_add", radius1=hh * 0.1, radius2=0.0, depth=hh * 0.33, vertices=8)
                bang.location = (x * hh, hh * 0.36, hh * 0.78)
                bang.rotation_euler = (math.radians(150), math.radians(x * 60), 0)
                out.append((bang, f"hair.bang{i}"))
        else:
            back = self._add("primitive_uv_sphere_add", radius=1.0, segments=24, ring_count=12)
            back.scale = (hh * 0.5, hh * 0.2, hh * 1.25)
            back.location = (0, -hh * 0.3, -hh * 0.25)
            out.append((back, "hair.back"))
            for side in (-1, 1):
                lock = self._add("primitive_uv_sphere_add", radius=1.0, segments=12, ring_count=8)
                lock.scale = (hh * 0.09, hh * 0.1, hh * 0.55)
                lock.location = (side * hh * 0.4, hh * 0.12, hh * 0.18)
                out.append((lock, f"hair.lock{side}"))
            for i, x in enumerate((-0.2, -0.05, 0.1, 0.24)):
                bang = self._add("primitive_cone_add", radius1=hh * 0.11, radius2=0.0, depth=hh * 0.3, vertices=8)
                bang.location = (x * hh, hh * 0.37, hh * 0.8)
                bang.rotation_euler = (math.radians(155), math.radians(x * 50), 0)
                out.append((bang, f"hair.bang{i}"))
        return out

    def _build_prop(self, prop_id: str, opts: dict) -> Any:
        color = opts.get("col", "#f3ead8")
        obj = self._add("primitive_cube_add", size=1.0)
        obj.scale = (0.16, 0.11, 0.006)
        self._finish(obj, color, 1800 + len(self.props), kind="char", smooth=False, part=prop_id)
        obj.hide_render = True
        return obj

    # --- per drawing ----------------------------------------------------------------

    def apply(self, state: dict) -> None:
        from mathutils import Matrix, Vector

        cam = state["camera"]
        rot = Matrix(cam["rot"])
        m = rot.to_4x4()
        m.translation = cam["loc"]
        self.camera.matrix_world = m
        self.camera.data.lens = cam["lens"]

        for cid, pose in state["chars"].items():
            rig = self.rigs[cid]
            visible = pose["visible"] > 0.5
            for obj in rig["parts"]:
                if obj.type == "MESH":
                    obj.hide_render = not visible
            rig["root"].location = (pose["x"], pose["y"], pose["bob"])
            rig["root"].rotation_euler = (0, 0, pose["yaw"])
            rig["hips"].rotation_euler = (-pose["lean"], 0, 0)
            breath = pose["breath"]
            rig["hips"].scale = (1.0, 1.0 + 0.006 * breath, 1.0 + 0.012 * breath)
            rig["head"].rotation_euler = (pose["head_pitch"], 0, pose["head_yaw"])
            rig["arms"]["arm_l"].rotation_euler = (pose["arm_l"], 0.08, 0)
            rig["arms"]["arm_r"].rotation_euler = (pose["arm_r"], -0.08, 0)
            rig["legs"]["leg_l"].rotation_euler = (pose["leg_l"], 0, 0)
            rig["legs"]["leg_r"].rotation_euler = (pose["leg_r"], 0, 0)
            eye = max(0.04, pose["eye"])
            for eye_obj, glint in rig["eyes"]:
                eye_obj.scale.z = self.chars[cid].head_h * 0.105 * eye
                glint.hide_render = (not visible) or eye < 0.3
            rig["mouth"].scale.z = self.chars[cid].head_h * (0.012 + 0.04 * pose["mouth"])
            tear = pose["tear"]
            rig["tear"].scale = (tear, tear, tear * 1.4) if tear > 0.02 else (0.001, 0.001, 0.001)
            rig["tear"].hide_render = (not visible) or tear <= 0.02

        held = {p: h for p, h in state["props"].items()
                if h and h in self.rigs and state["chars"][h]["visible"] > 0.5}
        if held:
            self.bpy.context.view_layer.update()  # hand positions for the poses above
        for prop_id, obj in self.props.items():
            holder = held.get(prop_id)
            if not holder:
                obj.hide_render = True
                continue
            # held upright in the hand, its face square to the side (readable in a two-shot)
            yaw = state["chars"][holder]["yaw"]
            fwd = Vector((-math.sin(yaw), math.cos(yaw), 0.0))
            up = Vector((0.0, 0.0, 1.0))
            side = fwd.cross(up)
            m = Matrix((fwd, up, side)).transposed().to_4x4() @ Matrix.Diagonal((0.16, 0.11, 0.006, 1.0))
            m.translation = self.rigs[holder]["hand_r"].matrix_world.translation + fwd * 0.06 + up * 0.03
            obj.matrix_world = m
            obj.hide_render = False

    def render(self, state: dict, path: str) -> float:
        import time

        self.apply(state)
        self.scene.render.filepath = path
        start = time.time()
        self.bpy.ops.render.render(write_still=True)
        return time.time() - start

    def sun_direction(self) -> tuple[float, float, float]:
        n = math.sqrt(sum(c * c for c in SUN_DIRECTION))
        return tuple(c / n for c in SUN_DIRECTION)
