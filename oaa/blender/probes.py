"""Small Blender checks used by the Phase 0 self-test and the MCP stub.

Each public function runs its `bpy` work on the Blender thread, so it is safe
to call from any thread.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .thread import call


def blender_version() -> str:
    def _version() -> str:
        import bpy

        return bpy.app.version_string

    return call(_version)


def render_test_cube(
    output_path: str | Path,
    *,
    width: int = 320,
    height: int = 180,
    samples: int = 8,
    engine: str = "CYCLES",
) -> dict[str, Any]:
    """Render a lit cube with a fixed seed to `output_path` (PNG)."""
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def _render() -> dict[str, Any]:
        import bpy

        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene

        bpy.ops.mesh.primitive_cube_add(size=2)
        cube = bpy.context.active_object
        cube.rotation_euler = (0.5, 0.3, 0.7)

        bpy.ops.object.light_add(type="SUN", location=(4, -4, 6), rotation=(0.6, 0.2, 0.8))
        bpy.context.active_object.data.energy = 4.0

        world = bpy.data.worlds.new("OAA_World")
        world.color = (0.25, 0.28, 0.35)
        scene.world = world

        bpy.ops.object.camera_add(location=(5, -5, 4), rotation=(1.1, 0.0, 0.785))
        scene.camera = bpy.context.active_object

        scene.render.engine = engine
        if engine == "CYCLES":
            scene.cycles.device = "CPU"
            scene.cycles.samples = samples
            scene.cycles.seed = 1
        scene.render.resolution_x = width
        scene.render.resolution_y = height
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(output_path)

        start = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        return {
            "path": str(output_path),
            "engine": engine,
            "width": width,
            "height": height,
            "seconds": round(time.perf_counter() - start, 3),
            "blender": bpy.app.version_string,
        }

    return call(_render)


def lineart_probe() -> dict[str, Any]:
    """Generate Line Art for a sphere and a cube and count the extracted strokes.

    This proves the character pipeline's key assumption: Line Art evaluates
    headless and its stroke points can be read from Python.
    """

    def _probe() -> dict[str, Any]:
        import bpy

        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=(0, 0, 0))
        bpy.ops.mesh.primitive_cube_add(size=1, location=(1.2, 0, 0))
        bpy.ops.object.camera_add(location=(0, -6, 1), rotation=(1.45, 0, 0))
        scene.camera = bpy.context.active_object

        bpy.ops.object.grease_pencil_add(type="LINEART_SCENE")
        gp = bpy.context.active_object
        evaluated = gp.evaluated_get(bpy.context.evaluated_depsgraph_get())

        strokes = 0
        points = 0
        for layer in evaluated.data.layers:
            frame = layer.current_frame()
            if frame is None:
                continue
            for stroke in frame.drawing.strokes:
                strokes += 1
                points += len(stroke.points)
        return {"strokes": strokes, "points": points, "blender": bpy.app.version_string}

    return call(_probe)
