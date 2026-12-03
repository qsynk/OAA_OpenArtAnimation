"""The OAA shot script (`.oas`): parse and validate (doc/oaa/DESIGN.md section 18.3)."""

from .parser import (
    ANGLES,
    SHOT_SIZES,
    Effect,
    Entity,
    Item,
    OasError,
    Part,
    Scene,
    Script,
    Shot,
    parse,
    parse_file,
    parse_time,
    validate,
)

__all__ = [
    "ANGLES",
    "SHOT_SIZES",
    "Effect",
    "Entity",
    "Item",
    "OasError",
    "Part",
    "Scene",
    "Script",
    "Shot",
    "parse",
    "parse_file",
    "parse_time",
    "validate",
]
