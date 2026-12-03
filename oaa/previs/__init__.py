"""Previs (animatic) renderer: a shot script to a video, with the engine's defaults.

This is the first, deliberately small version of the pipeline in
doc/oaa/DESIGN.md section 18: a shot script is laid out and acted by the engine
(`layout`), rendered as 3D passes in the embedded Blender (`blender_scene`),
painted with a toon/anime look (`paint`), scored by code (`audio`), and
assembled by `render`. Characters are simple 3D stand-ins; the hand-drawn
character pipeline (phases 3-5) replaces them later.

    python -m oaa.previs doc/oaa/examples/rooftop_demo.oas -o out/previs
"""
