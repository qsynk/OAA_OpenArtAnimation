"""Layout and acting: turn a parsed shot script into per-frame states (no bpy).

Everything here is an engine default the agent does not write: where people
stand, how they turn (anticipation, overshoot, settle, the head leading the
body, a blink on the turn), moving holds (breath, sway, blinks), walk cycles
with footstep events, lip flaps, cameras from shot size and angle (headroom,
a consistent side of the line, avoiding set geometry), and one event timeline
shared by picture and sound.

Coordinates are Blender world units (metres), Z up. A character with yaw 0
faces +Y; yaw turns counter-clockwise seen from above.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import asdict, dataclass, field

from ..oas import Script, Shot

ENGINE_VERSION = "previs-0.1"

# --- catalog: the preset names this engine version understands ----------------

CATALOG = {
    "build": {"rooftop.school"},
    "act": {"stand.fence", "lean.fence", "enter.l", "enter.r", "walk.stop", "turn", "offer", "idle"},
    "ex": {"neutral", "pensive", "sigh", "smile.soft", "surprised", "soft", "tear.well"},
    "look": {"far", "down"},
    "cam": {"pan.r.slow", "pan.l.slow", "crane.out", "push.slow"},
    "fx": {"petals.light"},
    "sfx": {"door.metal"},
    "grammar": {"focuslines.soft"},
}

ARCHETYPES = {
    "teen.m": {"height": 1.72, "shoulders": 1.62, "build": "m"},
    "teen.f": {"height": 1.60, "shoulders": 1.42, "build": "f"},
}

# visible frame height at the subject (m) and lens (mm) for each shot size
FRAMING = {
    "ECU": (0.11, 50.0),
    "CU": (0.44, 50.0),
    "MCU": (0.62, 45.0),
    "MS": (0.95, 40.0),
    "MLS": (1.4, 35.0),
    "LS": (2.6, 32.0),
    "WS": (7.0, 28.0),
    "EWS": (16.0, 24.0),
    "OS": (1.15, 40.0),
    "2S": (1.6, 35.0),
}
SENSOR_WIDTH = 36.0
ASPECT = 16.0 / 9.0
STRIDE = 0.62  # metres per step


def vfov(lens: float) -> float:
    return 2.0 * math.atan((SENSOR_WIDTH / ASPECT) / 2.0 / lens)


def facing(yaw: float) -> tuple[float, float]:
    return (-math.sin(yaw), math.cos(yaw))


def yaw_towards(dx: float, dy: float) -> float:
    return math.atan2(-dx, dy)


def wrap(a: float) -> float:
    return (a + math.pi) % (2.0 * math.pi) - math.pi


# --- characters and sets ---------------------------------------------------------


@dataclass
class CharacterSpec:
    id: str
    index: int
    archetype: str
    height: float
    heads: float
    shoulders: float
    build: str
    hair_style: str
    hair_color: str
    eye_color: str
    outfit: str

    @property
    def head_h(self) -> float:
        return self.height / self.heads

    @property
    def eye_z(self) -> float:
        return self.height - self.head_h * 0.52

    @property
    def head_z(self) -> float:
        return self.height - self.head_h * 0.5

    def head_pose(self, x: float, y: float, yaw: float, lean: float = 0.0, pitch: float = 0.0,
                  head_yaw: float = 0.0) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """World position of the eyes and the face direction for a pose (matches the stand-in rig)."""
        hh = self.head_h
        hip_z = self.height * 0.5
        neck = self.height - hh - hip_z  # hips to the head pivot

        def through_rig(vx: float, vy: float, vz: float, offset: float) -> tuple[float, float, float]:
            # head pitch (about x), head yaw (about z), the pivot offset, lean (about x), body yaw
            vy, vz = vy * math.cos(pitch) - vz * math.sin(pitch), vy * math.sin(pitch) + vz * math.cos(pitch)
            vx, vy = vx * math.cos(head_yaw) - vy * math.sin(head_yaw), vx * math.sin(head_yaw) + vy * math.cos(head_yaw)
            vz += offset
            vy, vz = vy * math.cos(lean) + vz * math.sin(lean), -vy * math.sin(lean) + vz * math.cos(lean)
            c, s = math.cos(yaw), math.sin(yaw)
            return (c * vx - s * vy, s * vx + c * vy, vz)

        ex, ey, ez = through_rig(0.0, hh * 0.385, hh * 0.45, neck)
        face = through_rig(0.0, 1.0, 0.0, 0.0)
        return (x + ex, y + ey, hip_z + ez), face


def _split_color(value: str, default_color: str) -> tuple[str, str]:
    style, _, color = value.partition("#")
    return style, "#" + color if color else default_color


def character_specs(script: Script) -> dict[str, CharacterSpec]:
    specs = {}
    for index, entity in enumerate(script.entities_of("char")):
        opts = entity.opts
        arch = ARCHETYPES.get(opts.get("base", "teen.m"), ARCHETYPES["teen.m"])
        heads = float(opts.get("h", "7.0"))
        hair_style, hair_color = _split_color(opts.get("hair", "short#3a3030"), "#3a3030")
        specs[entity.id] = CharacterSpec(
            id=entity.id,
            index=index,
            archetype=opts.get("base", "teen.m"),
            height=arch["height"],
            heads=heads,
            shoulders=arch["shoulders"],
            build=arch["build"],
            hair_style=hair_style,
            hair_color=hair_color,
            eye_color=opts.get("eyes", "#40302a"),
            outfit=opts.get("outfit", "casual"),
        )
    return specs


@dataclass
class SetLayout:
    build: str
    fence_y: float = 6.5
    fence_marks: tuple = ((0.4, 6.0), (-0.75, 6.0), (1.55, 6.0))
    partner_offset: tuple = (-1.3, -0.35)  # where a walking-in character stops, relative to the other
    view_axis: tuple = (0.0, 1.0)  # establishing shots look this way (toward the city)
    bounds: tuple = (-13.0, 13.0, -16.0, 6.5)

    def camera_ok(self, x: float, y: float, z: float) -> bool:
        x0, x1, y0, y1 = self.bounds
        return x0 <= x <= x1 and y0 <= y <= self.fence_y - 0.15 and z >= 0.3


# --- animation channels ------------------------------------------------------------

_EASE = {
    "linear": lambda t: t,
    "smooth": lambda t: t * t * (3.0 - 2.0 * t),
    "out": lambda t: 1.0 - (1.0 - t) ** 2,
    "in": lambda t: t * t,
}


class Channel:
    """Keys (frame, value, ease); ease shapes the segment that ends at the key.

    Interpolation between two keys is monotone (no overshoot unless a key adds
    it on purpose); "step" makes a cut-style jump.
    """

    def __init__(self, value: float) -> None:
        self.keys: list[tuple[float, float, str]] = [(-1e9, value, "step")]

    def _last(self) -> tuple[float, float, str]:
        return self.keys[-1]

    def jump(self, frame: float, value: float) -> None:
        self._append(frame, value, "step")

    def move(self, start: float, end: float, value: float, ease: str = "smooth") -> None:
        last_frame, last_value, _ = self._last()
        if start > last_frame:
            self._append(start, last_value, "linear")
        self._append(max(end, start + 1e-3), value, ease)

    def _append(self, frame: float, value: float, ease: str) -> None:
        while self.keys and self.keys[-1][0] >= frame:
            if self.keys[-1][0] == -1e9:
                break
            self.keys.pop()
        self.keys.append((frame, value, ease))

    def at(self, frame: float) -> float:
        keys = self.keys
        lo, hi = 0, len(keys) - 1
        while lo < hi:  # last key with key.frame <= frame
            mid = (lo + hi + 1) // 2
            if keys[mid][0] <= frame:
                lo = mid
            else:
                hi = mid - 1
        f0, v0, _ = keys[lo]
        if lo + 1 >= len(keys):
            return v0
        f1, v1, ease = keys[lo + 1]
        if ease == "step":
            return v0
        t = (frame - f0) / (f1 - f0)
        return v0 + (v1 - v0) * _EASE[ease](min(max(t, 0.0), 1.0))

    def value(self) -> float:
        return self._last()[1]


CHANNELS = (
    "visible", "x", "y", "yaw", "head_yaw", "head_pitch", "lean",
    "arm_l", "arm_r", "walk", "eye", "tear", "nod",
)


# --- the timeline -------------------------------------------------------------------


@dataclass
class Event:
    """One entry of the shared picture/sound timeline (seconds)."""

    t: float
    kind: str  # dialogue, sfx, footstep, music, fx, grammar, fade
    name: str
    end: float | None = None
    who: str | None = None
    text: str | None = None


@dataclass
class CameraKey:
    loc: tuple[float, float, float]
    aim: tuple[float, float, float]
    lens: float
    roll: float = 0.0


@dataclass
class ShotInfo:
    id: str
    scene: int
    start: int
    frames: int
    size: str
    angle: str
    subject: str | None
    cam_from: CameraKey
    cam_to: CameraKey
    cam_ease: str
    line_no: int


@dataclass
class Timeline:
    fps: int
    frames: int
    chars: dict[str, CharacterSpec]
    set_layout: SetLayout
    shots: list[ShotInfo]
    events: list[Event]
    channels: dict[str, dict[str, Channel]] = field(repr=False)
    walks: dict[str, list[tuple[int, int, float, float]]] = field(repr=False)
    blinks: dict[str, list[int]] = field(repr=False)
    flaps: dict[str, list[tuple[int, int, int]]] = field(repr=False)
    prop_holder: dict[str, list[tuple[int, str]]] = field(repr=False)

    def shot_at(self, frame: int) -> ShotInfo:
        for shot in self.shots:
            if shot.start <= frame < shot.start + shot.frames:
                return shot
        return self.shots[-1]

    def drawing_frame(self, frame: int) -> int:
        """Animation on twos, aligned to each shot's first frame."""
        shot = self.shot_at(frame)
        return frame - (frame - shot.start) % 2

    def frame_state(self, frame: int) -> dict:
        """What an output frame shows: characters on twos, a moving camera on ones (as in anime,
        where the background slides every frame under drawings held for two)."""
        state = self.state(self.drawing_frame(frame))
        shot = self.shot_at(frame)
        if shot.cam_from != shot.cam_to:
            state["camera"] = _camera_at(shot, (frame - shot.start) / max(shot.frames - 1, 1))
        return state

    def state(self, frame: int) -> dict:
        """Everything needed to render one drawing (JSON-able; hashed for caching)."""
        shot = self.shot_at(frame)
        t = (frame - shot.start) / max(shot.frames - 1, 1)
        cam = _camera_at(shot, t)
        chars = {cid: self._pose(cid, frame) for cid in self.chars}
        props = {}
        for prop_id, changes in self.prop_holder.items():
            holder = None
            for f, who in changes:
                if f <= frame:
                    holder = who
            props[prop_id] = holder
        return {"engine": ENGINE_VERSION, "shot": shot.id, "camera": cam, "chars": chars, "props": props}

    def _pose(self, cid: str, frame: int) -> dict:
        ch = self.channels[cid]
        spec = self.chars[cid]
        sec = frame / self.fps
        rnd = 1.7 * spec.index
        pose = {name: ch[name].at(frame) for name in CHANNELS}
        walk = pose["walk"]
        # moving hold: breath, sway and small head drift, fading out while walking
        pose["breath"] = math.sin(2.0 * math.pi * sec / 3.8 + rnd)
        pose["yaw"] += (1.0 - walk) * 0.014 * math.sin(2.0 * math.pi * sec / 6.5 + rnd)
        pose["head_pitch"] += pose.pop("nod") + (1.0 - walk) * 0.012 * math.sin(2.0 * math.pi * sec / 4.3 + rnd)
        # walk cycle driven by distance travelled
        phase = 0.0
        for f0, f1, x0, y0 in self.walks.get(cid, []):
            if f0 <= frame <= f1 + 6:
                phase = math.hypot(pose["x"] - x0, pose["y"] - y0) / STRIDE * math.pi
        swing = walk * math.sin(phase)
        pose["leg_l"] = 0.42 * swing
        pose["leg_r"] = -0.42 * swing
        pose["arm_l"] += -0.28 * swing
        pose["arm_r"] += 0.28 * swing * (1.0 if pose["arm_r"] < 0.3 else 0.2)
        pose["bob"] = walk * 0.03 * abs(math.sin(phase))
        # blinks (3 drawings) multiply the expression's eye opening
        eye = pose["eye"]
        for start in self.blinks.get(cid, []):
            k = frame - start
            if 0 <= k < 4:
                eye *= (0.45, 0.05, 0.05, 0.5)[k]
        pose["eye"] = eye
        # lip flaps
        mouth = 0.0
        for f0, f1, seed in self.flaps.get(cid, []):
            if f0 <= frame < f1:
                beat = (frame - f0) // 3  # mouth shapes change on threes
                mouth = (0.15, 0.9, 0.55, 1.0, 0.3, 0.7)[(beat * 7 + seed) % 6]
        pose["mouth"] = mouth
        return {k: round(v, 4) if isinstance(v, float) else v for k, v in pose.items()}


def state_key(state: dict) -> str:
    """Content hash of a drawing's state: the render cache key (DESIGN.md 18.8)."""
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()[:20]


# --- cameras --------------------------------------------------------------------------


def _camera_at(shot: ShotInfo, t: float) -> dict:
    ease = _EASE[shot.cam_ease](t)
    a, b = shot.cam_from, shot.cam_to
    loc = [a.loc[i] + (b.loc[i] - a.loc[i]) * ease for i in range(3)]
    aim = [a.aim[i] + (b.aim[i] - a.aim[i]) * ease for i in range(3)]
    lens = a.lens + (b.lens - a.lens) * ease
    roll = a.roll + (b.roll - a.roll) * ease
    return {"loc": [round(v, 4) for v in loc], "rot": _look_rotation(loc, aim, roll), "lens": round(lens, 3)}


def _look_rotation(loc, aim, roll: float) -> list[list[float]]:
    """3x3 world rotation of a Blender camera at loc looking at aim (columns X, Y, Z)."""
    fx, fy, fz = (aim[0] - loc[0], aim[1] - loc[1], aim[2] - loc[2])
    n = math.sqrt(fx * fx + fy * fy + fz * fz) or 1.0
    fx, fy, fz = fx / n, fy / n, fz / n
    rx, ry, rz = fy, -fx, 0.0  # right = forward x up(0,0,1)
    n = math.hypot(rx, ry) or 1.0
    rx, ry = rx / n, ry / n
    ux, uy, uz = ry * fz - rz * fy, rz * fx - rx * fz, rx * fy - ry * fx  # up = right x forward
    if roll:
        c, s = math.cos(roll), math.sin(roll)
        rx, ry, rz, ux, uy, uz = (c * rx + s * ux, c * ry + s * uy, c * rz + s * uz,
                                  -s * rx + c * ux, -s * ry + c * uy, -s * rz + c * uz)
    cols = ((rx, ry, rz), (ux, uy, uz), (-fx, -fy, -fz))
    return [[round(cols[c][r], 5) for c in range(3)] for r in range(3)]


class _Planned:
    """Where each character is (or will settle) in the shot, for framing."""

    def __init__(self) -> None:
        self.pos: dict[str, tuple[float, float]] = {}
        self.yaw: dict[str, float] = {}
        self.visible: dict[str, bool] = {}


# Framing rules: which point goes where on screen (NDC y: -1 bottom .. 1 top).
FRAME_RULES = {
    "ECU": ("eyes", 0.05), "CU": ("eyes", 0.3), "MCU": ("eyes", 0.36), "MS": ("top", 0.68),
    "OS": ("eyes", 0.3), "2S": ("top", 0.66), "MLS": ("top", 0.74), "LS": ("top", 0.78),
}
HORIZON_NDC = 0.33  # wide shots put the horizon on the upper third


def _solve_camera(shot: Shot, plan: _Planned, chars: dict[str, CharacterSpec], layout: SetLayout,
                  in_shot: list[str], pose: dict[str, dict] | None = None) -> tuple[CameraKey, CameraKey, str]:
    """Place the shot camera from the shot size and angle (DESIGN.md 18.4, layout solver).

    `pose` (channel values at the shot's settled frame) makes framing follow
    leaning, turned and pitched heads; without it, the planned marks are used.
    """
    frame_h, lens = FRAMING[shot.size]
    half = vfov(lens) / 2.0
    dist = (frame_h / 2.0) / math.tan(half)
    angle_base, _, variant = shot.angle.partition(".")
    visible = [c for c in chars if plan.visible.get(c)]

    def head(c: str) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        if pose and c in pose:
            p = pose[c]
            return chars[c].head_pose(p["x"], p["y"], p["yaw"], p["lean"], p["head_pitch"], p["head_yaw"])
        x, y = plan.pos[c]
        fx, fy = facing(plan.yaw[c])
        return (x, y, chars[c].eye_z), (fx, fy, 0.0)

    def top(c: str) -> tuple[float, float, float]:
        (x, y, z), _ = head(c)
        return (x, y, z + chars[c].head_h * 0.62)

    def aim_at(loc, anchor, target, ndc: float) -> tuple[float, float, float]:
        """Tilt so `target` lands at screen height `ndc`, looking toward `anchor`."""
        d = math.hypot(anchor[0] - loc[0], anchor[1] - loc[1]) or 1e-3
        dt = math.hypot(target[0] - loc[0], target[1] - loc[1]) or 1e-3
        tilt = math.atan2(target[2] - loc[2], dt) - math.atan(ndc * math.tan(half))
        return (anchor[0], anchor[1], loc[2] + d * math.tan(tilt))

    def horizon_aim(loc, anchor) -> tuple[float, float, float]:
        d = math.hypot(anchor[0] - loc[0], anchor[1] - loc[1]) or 1e-3
        return (anchor[0], anchor[1], loc[2] - d * HORIZON_NDC * math.tan(half))

    subject = shot.subject
    side = 1.0
    establishing = subject is None and shot.size in ("WS", "EWS", "LS")
    rule = FRAME_RULES.get(shot.size)

    if shot.size == "OS" and subject and ">" in subject:
        near, far = (s.split(".")[0] for s in subject.split(">", 1))
        nx, ny = plan.pos[near]
        fx_, fy_ = plan.pos[far]
        dx, dy = nx - fx_, ny - fy_
        n = math.hypot(dx, dy) or 1.0
        dx, dy = dx / n, dy / n
        loc = None
        for shift in (0.35, -0.35):
            candidate = (nx + dx * 0.95 + dy * shift, ny + dy * 0.95 - dx * shift, chars[near].height - 0.1)
            if layout.camera_ok(*candidate):
                loc = candidate
                break
        loc = loc or (nx + dx * 0.95, ny + dy * 0.95, chars[near].height - 0.1)
        eye, _ = head(far)
        key = CameraKey(loc, aim_at(loc, (fx_, fy_), eye, rule[1]), lens)
        return key, key, "linear"

    target = None
    face_pitch = 0.0
    exclude: set[str] = set()
    if establishing:
        group = [c for c in in_shot if plan.visible.get(c)] or visible
        cx = sum(plan.pos[c][0] for c in group) / len(group)
        cy = sum(plan.pos[c][1] for c in group) / len(group)
        anchor = (cx, cy, 1.25)
        dirx, diry = -layout.view_axis[0], -layout.view_axis[1]
    elif shot.size == "2S" or (subject is None and len([c for c in in_shot if plan.visible.get(c)]) > 1):
        group = [c for c in in_shot if plan.visible.get(c)]
        if len(group) < 2:
            group = visible[:2]
        (ax, ay), (bx, by) = plan.pos[group[0]], plan.pos[group[1]]
        anchor = ((ax + bx) / 2, (ay + by) / 2, min(chars[g].height for g in group) - 0.28)
        px, py = -(by - ay), (bx - ax)
        n = math.hypot(px, py) or 1.0
        px, py = px / n, py / n
        if px * layout.view_axis[0] + py * layout.view_axis[1] > 0:  # keep the roof side
            px, py = -px, -py
        dirx, diry = px, py
        tallest = max(group, key=lambda g: top(g)[2])
        target = top(tallest)
    else:
        name = (subject or (in_shot[0] if in_shot else visible[0])).split(".")[0]
        exclude.add(name)
        spec = chars[name]
        eye, face = head(name)
        if shot.size in ("ECU", "CU", "MCU"):
            z = eye[2]
        elif shot.size == "MS":
            z = eye[2] - spec.head_h * 1.1
        else:
            z = spec.height * 0.55
        anchor = (eye[0], eye[1], z)
        n = math.hypot(face[0], face[1])
        dirx, diry = (face[0] / n, face[1] / n) if n > 1e-3 else facing(plan.yaw[name])
        face_pitch = math.asin(max(-1.0, min(1.0, face[2])))
        if rule:
            target = eye if rule[0] == "eyes" else top(name)
        others = [c for c in visible if c != name]
        if others:  # the side of the line where the other characters are
            ox, oy = plan.pos[others[0]]
            cross = dirx * (oy - eye[1]) - diry * (ox - eye[0])
            side = 1.0 if cross > 0 else -1.0

    offset = {"3q": math.radians(35), "prof": math.radians(90)}.get(variant, 0.0)
    # camera elevation seen from the subject: low looks up, high looks down
    pitch = {"low": math.radians(-14), "high": math.radians(12 if establishing else 16)}.get(angle_base, 0.0)
    if shot.size in ("ECU", "CU", "MCU"):  # follow a lowered or raised face a little, to keep the eyes
        pitch += max(-0.4, min(0.4, 0.6 * face_pitch))
    roll = math.radians(8) if angle_base == "dutch" else 0.0
    others_xy = [plan.pos[c] for c in visible if c not in exclude]

    def place(rot: float) -> tuple[float, float, float]:
        c, s = math.cos(rot), math.sin(rot)
        rx, ry = c * dirx - s * diry, s * dirx + c * diry
        horiz = dist * math.cos(pitch)
        z = anchor[2] + dist * math.sin(pitch)
        return (anchor[0] + rx * horiz, anchor[1] + ry * horiz, max(z, 0.35))

    def clear(loc: tuple[float, float, float]) -> bool:
        if not layout.camera_ok(*loc):
            return False
        return all(math.hypot(loc[0] - ox, loc[1] - oy) > 0.5 for ox, oy in others_xy)

    loc = None
    for step in range(0, 37):  # rotate around the subject until the set allows the camera
        for sgn in ((side,) if step == 0 else (side, -side)):
            candidate = place(sgn * (offset + math.radians(5 * step)))
            if clear(candidate):
                loc = candidate
                break
        if loc:
            break
    loc = loc or place(side * offset)

    def aim_from(position):
        if establishing:
            return horizon_aim(position, anchor)
        if target is not None and rule:
            return aim_at(position, anchor, target, rule[1])
        return anchor

    aim = aim_from(loc)
    start = CameraKey(loc, aim, lens, roll)
    end = start
    ease = "smooth"
    move = shot.cam or ""
    if move.startswith("pan."):
        sign = -1.0 if move.startswith("pan.r") else 1.0
        amount = math.radians(7 if move.endswith("slow") else 14)

        def turned(a: float) -> tuple[float, float, float]:
            vx, vy = aim[0] - loc[0], aim[1] - loc[1]
            c, s = math.cos(a), math.sin(a)
            return (loc[0] + c * vx - s * vy, loc[1] + s * vx + c * vy, aim[2])

        start = CameraKey(loc, turned(-sign * amount / 2), lens, roll)
        end = CameraKey(loc, turned(sign * amount / 2), lens, roll)
        ease = "linear"
    elif move == "crane.out":
        vx, vy = loc[0] - anchor[0], loc[1] - anchor[1]
        n = math.hypot(vx, vy) or 1.0
        far_loc = (loc[0] + vx / n * dist * 0.4, loc[1] + vy / n * dist * 0.4, loc[2] + 2.2)
        end = CameraKey(far_loc, aim_from(far_loc), lens, roll)
    elif move == "push.slow":
        end = CameraKey(tuple(loc[i] + (aim[i] - loc[i]) * 0.15 for i in range(3)), aim, lens, roll)
    return start, end, ease


# --- the director: shot lines -> channels and events ----------------------------------


def direct(script: Script, seed: int = 7) -> Timeline:
    fps = script.fps
    chars = character_specs(script)
    sets = {e.id: e for e in script.entities_of("set")}
    rng = random.Random(seed)

    channels = {cid: {name: Channel(0.0) for name in CHANNELS} for cid in chars}
    for cid, spec in chars.items():
        channels[cid]["eye"] = Channel(1.0)
        mx, my = SetLayout("").fence_marks[spec.index % 3]
        channels[cid]["x"] = Channel(mx)
        channels[cid]["y"] = Channel(my)
    walks: dict[str, list] = {cid: [] for cid in chars}
    blinks: dict[str, list[int]] = {cid: [] for cid in chars}
    flaps: dict[str, list] = {cid: [] for cid in chars}
    prop_holder: dict[str, list] = {p.id: [] for p in script.entities_of("prop")}
    events: list[Event] = []
    shots: list[ShotInfo] = []
    frame = 0
    layout = SetLayout("")

    for scene in script.scenes:
        set_entity = sets.get(scene.set_id)
        layout = SetLayout(set_entity.opts.get("build", "") if set_entity else "")
        if "music" in scene.opts:
            events.append(Event(frame / fps, "music", scene.opts["music"]))
        for shot in scene.shots:
            n = max(1, round(shot.duration * fps))
            s0 = frame
            in_shot: list[str] = []
            plan = _Planned()
            for cid in chars:
                ch = channels[cid]
                plan.pos[cid] = (ch["x"].value(), ch["y"].value())
                plan.yaw[cid] = ch["yaw"].value()
                plan.visible[cid] = ch["visible"].value() > 0.5
            entering: dict[str, tuple[str, tuple[float, float]]] = {}

            # 1. placement actions decide where people stand in this shot
            for part in shot.parts:
                for cid in part.who:
                    if cid not in in_shot:
                        in_shot.append(cid)
                    plan.visible[cid] = True
                    acts = {i.name for i in part.items if i.kind == "act"}
                    if acts & {"stand.fence", "lean.fence"}:
                        mark = layout.fence_marks[chars[cid].index % len(layout.fence_marks)]
                        plan.pos[cid] = mark
                        plan.yaw[cid] = yaw_towards(*layout.view_axis)
                    entry = next((a for a in ("enter.l", "enter.r") if a in acts), None)
                    if entry:
                        partner = next((c for c in chars if c != cid and plan.visible.get(c)), None)
                        if partner:
                            px, py = plan.pos[partner]
                            dest = (px + layout.partner_offset[0], py + layout.partner_offset[1])
                        else:
                            dest = plan.pos[cid]
                        plan.pos[cid] = dest
                        if partner:
                            plan.yaw[cid] = yaw_towards(plan.pos[partner][0] - dest[0], plan.pos[partner][1] - dest[1])
                        entering[cid] = (entry, dest)
                    for item in part.items:
                        if item.kind == "act" and item.name == "turn" and item.arg in chars:
                            tx, ty = plan.pos[item.arg]
                            x, y = plan.pos[cid]
                            plan.yaw[cid] = yaw_towards(tx - x, ty - y)

            # 2. the camera, from where people will be
            cam_from, cam_to, cam_ease = _solve_camera(shot, plan, chars, layout, in_shot)

            # 3. keys
            for part in shot.parts:
                for cid in part.who:
                    # `hold:` needs no keys: after its actions a character settles into a moving hold
                    _act(cid, part.items, shot, s0, n, fps, plan, chars, channels[cid], layout,
                         entering.get(cid), cam_from, walks, blinks, flaps, prop_holder, events, rng)

            # 4. re-frame on the acted pose (leans, turns, looks), unless someone walks in on this camera
            if not entering:
                settled = s0 + min(n - 1, max(n // 2, 30))
                pose = {cid: {name: channels[cid][name].at(settled)
                              for name in ("x", "y", "yaw", "lean", "head_pitch", "head_yaw")} for cid in chars}
                cam_from, cam_to, cam_ease = _solve_camera(shot, plan, chars, layout, in_shot, pose)

            for effect in shot.effects:
                t0 = s0 / fps + effect.at
                if effect.kind == "fade":
                    events.append(Event(t0, "fade", effect.name, end=(s0 + n) / fps))
                elif effect.kind in ("fx", "grammar"):
                    events.append(Event(t0, effect.kind, effect.name, end=(s0 + n) / fps))
                else:
                    events.append(Event(t0, effect.kind, effect.name))

            shots.append(ShotInfo(shot.id, scene.number, s0, n, shot.size, shot.angle, shot.subject,
                                  cam_from, cam_to, cam_ease, shot.line_no))
            frame += n

    total = frame
    for cid in chars:  # spontaneous blinks every 2.4-4.6 s
        f = rng.randint(12, 40)
        while f < total:
            blinks[cid].append(f)
            f += rng.randint(int(2.4 * fps), int(4.6 * fps))
        blinks[cid].sort()

    timeline = Timeline(fps, total, chars, layout, shots, events, channels, walks, blinks, flaps, prop_holder)
    _footsteps(timeline)
    timeline.events.sort(key=lambda e: e.t)
    return timeline


EXPRESSION_EYES = {
    "neutral": 1.0, "pensive": 0.72, "sigh": 0.65, "smile.soft": 0.5,
    "surprised": 1.25, "soft": 0.82, "tear.well": 0.88,
}


def _act(cid, items, shot, s0, n, fps, plan, chars, ch, layout, entering, cam, walks, blinks, flaps,
         prop_holder, events, rng) -> None:
    spec = chars[cid]
    sec = lambda s: s0 + round(s * fps)  # noqa: E731 - frame at a time in the shot
    acts = [i for i in items if i.kind == "act"]
    names = {i.name for i in acts}

    if ch["visible"].value() < 0.5:
        ch["visible"].jump(s0, 1.0)

    if names & {"stand.fence", "lean.fence"}:
        x, y = plan.pos[cid]
        for name, value in (("x", x), ("y", y), ("yaw", plan.yaw[cid]), ("lean", 0.0),
                            ("arm_l", 0.0), ("arm_r", 0.0), ("head_yaw", 0.0), ("head_pitch", 0.0), ("walk", 0.0)):
            ch[name].jump(s0, value)
        if "lean.fence" in names:
            ch["lean"].move(sec(0.15), sec(0.9), 0.2, "out")
            ch["arm_l"].move(sec(0.15), sec(0.9), 0.8, "out")
            ch["arm_r"].move(sec(0.2), sec(0.95), 0.8, "out")

    if entering:
        entry, (dx, dy) = entering
        # start just outside the frame, on the side the shot line names
        rot = cam.loc
        fx, fy = dx - rot[0], dy - rot[1]
        norm = math.hypot(fx, fy) or 1.0
        fx, fy = fx / norm, fy / norm
        rx, ry = fy, -fx  # screen right on the ground
        sign = -1.0 if entry == "enter.l" else 1.0
        sx, sy = dx + sign * rx * 2.4, dy + sign * ry * 2.4
        travel = yaw_towards(dx - sx, dy - sy)
        end = sec(min(1.9, shot.duration * 0.75))
        ch["x"].jump(s0, sx)
        ch["y"].jump(s0, sy)
        ch["yaw"].jump(s0, travel)
        ch["walk"].jump(s0, 1.0)
        ch["x"].move(s0, end, dx, "out")
        ch["y"].move(s0, end, dy, "out")
        ch["walk"].move(end - 8, end + 2, 0.0, "smooth")
        ch["yaw"].move(end - 4, end + 8, plan.yaw[cid], "smooth")
        walks[cid].append((s0, end, sx, sy))

    for item in acts:
        if item.name == "turn" and item.arg:
            start = ch["yaw"].value()
            target = start + wrap(plan.yaw[cid] - start)
            sign = 1.0 if target >= start else -1.0
            ch["yaw"].move(s0 + 2, s0 + 6, start - 0.07 * sign, "smooth")  # anticipation
            ch["yaw"].move(s0 + 6, s0 + 17, target + 0.06 * sign, "out")  # overshoot
            ch["yaw"].move(s0 + 17, s0 + 24, target, "smooth")  # settle
            ch["head_yaw"].move(s0 + 3, s0 + 10, 0.35 * sign, "out")  # the head leads
            ch["head_yaw"].move(s0 + 12, s0 + 22, 0.0, "smooth")
            for name, value, a, b in (("lean", 0.0, 2, 14), ("arm_l", 0.05, 2, 16), ("arm_r", 0.05, 4, 18),
                                      ("head_pitch", 0.0, 3, 12)):  # off the rail, upright
                ch[name].move(s0 + a, s0 + b, value, "smooth")
            blinks[cid].append(s0 + 5)  # blink on the turn
        elif item.name == "offer" and item.arg:
            prop_holder.setdefault(item.arg, []).append((s0, cid))
            ch["arm_r"].move(sec(0.35), sec(0.95), 1.2, "out")
            ch["lean"].move(sec(0.35), sec(0.95), 0.07, "out")

    for item in items:
        if item.kind == "look":
            if item.name == "far":
                ch["head_pitch"].move(sec(0.2), sec(0.8), 0.1, "smooth")
            elif item.name == "down":
                ch["head_pitch"].move(sec(0.2), sec(0.7), -0.25, "smooth")
            else:
                target = item.name
                holder = None
                for f, who in prop_holder.get(target, []):
                    if f <= s0 + n:
                        holder = who
                if holder:
                    hx, hy = plan.pos[holder]
                    hyaw = plan.yaw[holder]
                    fx, fy = facing(hyaw)
                    tx, ty, tz = hx + fx * 0.5, hy + fy * 0.5, chars[holder].height * 0.62
                elif target in plan.pos:
                    tx, ty = plan.pos[target]
                    tz = chars[target].head_z
                else:
                    continue
                x, y = plan.pos[cid]
                rel = wrap(yaw_towards(tx - x, ty - y) - plan.yaw[cid])
                rel = max(-1.0, min(1.0, rel))
                pitch = math.atan2(tz - spec.eye_z, math.hypot(tx - x, ty - y))
                ch["head_yaw"].move(sec(0.9), sec(1.3), rel, "smooth")
                ch["head_pitch"].move(sec(0.9), sec(1.3), max(-0.45, pitch), "smooth")
        elif item.kind == "ex":
            names_ex = item.name.split(">")
            first = EXPRESSION_EYES.get(names_ex[0], 1.0)
            ch["eye"].move(s0, s0 + 4, first, "smooth")
            if names_ex[0] == "sigh":
                ch["eye"].move(sec(0.9), sec(1.4), 0.08, "smooth")
                ch["eye"].move(sec(1.9), sec(2.4), 0.6, "smooth")
                ch["head_pitch"].move(sec(0.8), sec(1.6), -0.14, "smooth")
            if names_ex[0] == "surprised":
                ch["head_pitch"].move(s0 + 6, s0 + 12, 0.06, "out")
                ch["head_pitch"].move(s0 + 30, s0 + 44, 0.0, "smooth")
            if names_ex[0] == "tear.well":
                ch["tear"].move(sec(0.1), sec(shot.duration * 0.85), 1.0, "smooth")
            if len(names_ex) > 1:
                mid = s0 + n // 2
                ch["eye"].move(mid - 6, mid + 6, EXPRESSION_EYES.get(names_ex[1], 1.0), "smooth")
        elif item.kind == "say":
            start = s0 + 6
            length = max(round(len(item.name) * 0.065 * fps), 12)
            end_flap = min(s0 + n - 4, start + length)
            flaps[cid].append((start, end_flap, rng.randint(0, 5)))
            events.append(Event(start / fps, "dialogue", "line", end=(s0 + n - 3) / fps, who=cid, text=item.name))
            ch["nod"].move(start, start + 6, 0.05, "out")  # accent on the first stressed word
            ch["nod"].move(start + 8, start + 18, 0.0, "smooth")


def _footsteps(timeline: Timeline) -> None:
    for cid, walks in timeline.walks.items():
        ch = timeline.channels[cid]
        for f0, f1, x0, y0 in walks:
            next_step = STRIDE / 2
            for f in range(f0, f1 + 4):
                d = math.hypot(ch["x"].at(f) - x0, ch["y"].at(f) - y0)
                if d >= next_step:
                    timeline.events.append(Event(f / timeline.fps, "footstep", "step", who=cid))
                    next_step += STRIDE


def describe(timeline: Timeline) -> dict:
    """A compact JSON summary (for the manifest and the data lake)."""
    return {
        "engine": ENGINE_VERSION,
        "fps": timeline.fps,
        "frames": timeline.frames,
        "shots": [
            {"id": s.id, "start": s.start, "frames": s.frames, "size": s.size, "angle": s.angle,
             "subject": s.subject, "cam_from": asdict(s.cam_from), "cam_to": asdict(s.cam_to)}
            for s in timeline.shots
        ],
        "events": [asdict(e) for e in timeline.events],
    }
