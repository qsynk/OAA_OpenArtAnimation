"""Embedded Blender (`bpy`) integration.

Blender allows a single `bpy` state per process and is not thread-safe, so every
`bpy` call in OAA goes through one dedicated thread: see `BlenderThread`.
"""

from .thread import BlenderThread, bpy_available, call, submit

__all__ = ["BlenderThread", "bpy_available", "call", "submit"]
