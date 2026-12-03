"""The previs engine: layout and acting, painting and sound (no Blender needed)."""

import math
from pathlib import Path

import numpy as np
import pytest

from oaa.oas import parse, parse_file
from oaa.previs import audio, paint
from oaa.previs.layout import Channel, direct, facing, state_key
from oaa.previs.render import plan_frames

DEMO = Path(__file__).resolve().parents[2] / "doc" / "oaa" / "examples" / "rooftop_demo.oas"


@pytest.fixture(scope="module")
def timeline():
    return direct(parse_file(DEMO))


def test_timeline_covers_the_script(timeline):
    assert timeline.frames == 552
    assert [s.id for s in timeline.shots] == ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
    assert timeline.shots[-1].start + timeline.shots[-1].frames == timeline.frames


def test_one_event_timeline_for_picture_and_sound(timeline):
    kinds = {e.kind for e in timeline.events}
    assert {"music", "dialogue", "sfx", "footstep", "fx", "grammar", "fade"} <= kinds
    door = next(e for e in timeline.events if e.kind == "sfx")
    assert door.t == pytest.approx(7.0)  # s3 starts at 7 s; sfx:door.metal@0
    steps = [e.t for e in timeline.events if e.kind == "footstep"]
    assert steps and all(7.0 <= t <= 9.5 for t in steps)  # rin walks in during s3
    assert [e.t for e in timeline.events] == sorted(e.t for e in timeline.events)


def test_animation_on_twos_and_render_cache_keys(timeline):
    assert timeline.drawing_frame(0) == 0 and timeline.drawing_frame(1) == 0
    s3 = timeline.shots[2]
    assert timeline.drawing_frame(s3.start) == s3.start
    assert state_key(timeline.state(10)) == state_key(timeline.state(10))
    drawings = plan_frames(timeline)
    assert sum(len(d.frames) for d in drawings.values()) == timeline.frames
    moving = sum(s.frames for s in timeline.shots if s.cam_from != s.cam_to)
    assert len(drawings) <= (timeline.frames - moving) // 2 + moving + len(timeline.shots)
    # a moving camera is on ones, the characters stay on twos
    s1 = timeline.shots[0]
    a, b = timeline.frame_state(s1.start + 1), timeline.frame_state(s1.start)
    assert a["camera"] != b["camera"] and a["chars"] == b["chars"]
    assert timeline.frame_state(s1.start + 2) == timeline.state(s1.start + 2)


def test_cameras_stay_on_the_roof_and_clear_of_people(timeline):
    layout = timeline.set_layout
    for shot in timeline.shots:
        for key in (shot.cam_from, shot.cam_to):
            assert layout.camera_ok(*key.loc), shot.id
            state = timeline.state(shot.start)
            for cid, pose in state["chars"].items():
                if pose["visible"] > 0.5:
                    assert math.hypot(key.loc[0] - pose["x"], key.loc[1] - pose["y"]) > 0.3, (shot.id, cid)


def test_close_up_camera_faces_the_eyes(timeline):
    s6 = next(s for s in timeline.shots if s.id == "s6")
    pose = timeline.state(s6.start + 10)["chars"]["kai"]
    eye, face = timeline.chars["kai"].head_pose(pose["x"], pose["y"], pose["yaw"], pose["lean"],
                                                pose["head_pitch"], pose["head_yaw"])
    to_cam = np.subtract(s6.cam_from.loc, eye)
    to_cam /= np.linalg.norm(to_cam)
    assert float(np.dot(to_cam, face)) > 0.8  # the camera is in front of the face
    assert np.linalg.norm(np.subtract(s6.cam_from.loc, eye)) < 0.5


def test_turn_has_anticipation_overshoot_and_settle(timeline):
    s4 = next(s for s in timeline.shots if s.id == "s4")
    yaw = [timeline.state(f)["chars"]["kai"]["yaw"] for f in range(s4.start, s4.start + 30)]
    start, end = yaw[0], yaw[-1]
    direction = math.copysign(1.0, end - start)
    assert min(direction * (y - start) for y in yaw) < 0  # moves back first
    assert max(direction * (y - end) for y in yaw) > 0  # passes the target
    assert abs(yaw[-1] - end) < 1e-6


def test_channel_interpolation_is_monotone():
    ch = Channel(0.0)
    ch.move(0, 10, 1.0, "smooth")
    values = [ch.at(f) for f in range(0, 11)]
    assert values == sorted(values) and values[0] == 0.0 and values[-1] == 1.0
    ch.jump(20, 5.0)
    assert ch.at(19.9) == 1.0 and ch.at(20) == 5.0


def test_head_pose_matches_facing():
    spec = direct(parse_file(DEMO)).chars["kai"]
    eye, face = spec.head_pose(0.0, 0.0, 0.7)
    fx, fy = facing(0.7)
    assert face[0] == pytest.approx(fx) and face[1] == pytest.approx(fy) and face[2] == pytest.approx(0.0)
    assert eye[2] == pytest.approx(spec.eye_z, abs=0.02)
    _, down = spec.head_pose(0.0, 0.0, 0.0, lean=0.2)
    assert down[2] < 0  # leaning forward points the face down


def test_painter_on_synthetic_passes():
    h, w = 36, 64
    index = np.zeros((h, w), np.int32)
    index[10:30, 20:40] = 1000
    index[5:15, 45:60] = 3
    alpha = (index > 0).astype(np.float32)
    passes = {
        "alpha": alpha,
        "albedo": np.full((h, w, 3), 0.6, np.float32) * alpha[..., None],
        "direct": np.full((h, w, 3), 1.2, np.float32) * alpha[..., None],
        "depth": np.where(index > 0, 5.0, 1e10).astype(np.float32),
        "normal": np.dstack([np.zeros((h, w)), -np.ones((h, w)), np.zeros((h, w))]).astype(np.float32),
        "index": index,
    }
    info = {1000: {"kind": "char", "part": "kai.torso"}, 3: {"kind": "bg", "part": ""}}
    painter = paint.Painter(w, h, info, (0.26, 0.95, 0.21))
    cam = {"loc": [0, -5, 1.5], "rot": [[1, 0, 0], [0, 0, 1], [0, -1, 0]], "lens": 35.0}
    linear = painter.paint(passes, cam, boil_seed=4)
    assert linear.shape == (h, w, 3) and np.isfinite(linear).all()
    out = painter.finish(linear, frame=0, fade=0.0)
    assert out.min() >= 0.0 and out.max() <= 1.0
    edge = linear[10, 30]  # the character's outline is dark ink
    inside = linear[20, 30]
    assert edge.sum() < inside.sum()


SHORT = '''production "Test" fps:24
char kai base:teen.m
set roof build:rooftop.school
music m1 key:Dm bpm:90 inst:piano,strings motif:"D4 F4 A4 G4|F4 E4 D4"
scene 1 @roof wind:.3 music:m1
s1 2s WS eye | kai: stand.fence | sfx:door.metal@0.5
s2 2s CU kai | kai: ex:soft | music:swell@0.5 | fade:out@1.5s
'''


def test_score_follows_the_timeline():
    script = parse(SHORT)
    timeline = direct(script)
    mix, notes = audio.compose(script, timeline)
    assert mix.shape == (int(math.ceil((4.0 + 0.05) * audio.SR)), 2)
    assert np.isfinite(mix).all() and np.abs(mix).max() <= 0.9
    assert np.abs(mix[-int(0.02 * audio.SR):]).max() < 0.01  # faded out
    assert any(n["inst"] == "piano.rh" and n["t"] >= 2.5 for n in notes)  # the swell restates the motif
    assert audio.midi("D4") == 62 and audio.hz(69) == pytest.approx(440.0)
