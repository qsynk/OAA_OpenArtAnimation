"""Information about the environment the OAA Python runtime is running in."""

from __future__ import annotations

import platform
import sys
from typing import Any


def core():
    """Return the embedded `_oaacore` module, or None when running standalone."""
    try:
        import _oaacore  # provided by the OAA executable (toonz/sources/oaapy)
    except ImportError:
        return None
    return _oaacore


def is_embedded() -> bool:
    """True when this code runs inside an OAA executable."""
    return core() is not None


def info() -> dict[str, Any]:
    """A JSON-serialisable description of the runtime."""
    from oaa import __version__

    data: dict[str, Any] = {
        "oaa_python_version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "embedded": is_embedded(),
    }
    c = core()
    if c is not None:
        data["app"] = c.app_info()
    return data
