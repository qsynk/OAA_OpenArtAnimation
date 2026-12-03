import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from oaa.blender import bpy_available  # noqa: E402

requires_bpy = pytest.mark.skipif(not bpy_available(), reason="bpy (Blender as a Python module) is not installed")
