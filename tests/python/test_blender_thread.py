import threading

import pytest

from oaa.blender.thread import BlenderThread

from .conftest import requires_bpy


def test_calls_run_on_one_dedicated_thread():
    bt = BlenderThread()
    try:
        names = {bt.call(lambda: threading.current_thread().name) for _ in range(5)}
        assert names == {"OAA-Blender"}
        assert threading.current_thread().name != "OAA-Blender"
    finally:
        bt.shutdown()


def test_nested_call_from_blender_thread_does_not_deadlock():
    bt = BlenderThread()
    try:
        assert bt.call(lambda: bt.call(lambda: 41) + 1, timeout=5) == 42
    finally:
        bt.shutdown()


def test_exceptions_propagate_to_caller():
    bt = BlenderThread()
    try:
        with pytest.raises(ValueError, match="boom"):
            bt.call(lambda: (_ for _ in ()).throw(ValueError("boom")))
    finally:
        bt.shutdown()


def test_calls_from_many_threads_are_serialised():
    bt = BlenderThread()
    active = 0
    peak = 0
    lock = threading.Lock()

    def work():
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        with lock:
            active -= 1

    try:
        callers = [threading.Thread(target=lambda: bt.call(work)) for _ in range(8)]
        for t in callers:
            t.start()
        for t in callers:
            t.join()
        assert peak == 1
    finally:
        bt.shutdown()


@requires_bpy
def test_render_test_cube(tmp_path):
    from oaa.blender import probes

    meta = probes.render_test_cube(tmp_path / "cube.png", width=64, height=36, samples=2)
    data = (tmp_path / "cube.png").read_bytes()
    assert data.startswith(b"\x89PNG")
    assert (meta["width"], meta["height"]) == (64, 36)


@requires_bpy
def test_lineart_extracts_strokes():
    from oaa.blender import probes

    result = probes.lineart_probe()
    assert result["strokes"] > 0
    assert result["points"] > result["strokes"]
