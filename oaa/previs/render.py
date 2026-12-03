"""Assemble a previs: script -> timeline -> 3D passes -> painted frames -> sound -> MP4.

Rendering is cached by content: every drawing's state is hashed
(`layout.state_key`) and its passes are stored as `passes/<key>.exr`, so a
re-run only renders drawings that changed and an interrupted run resumes.
Painting runs in worker processes while Blender renders the next drawing.
"""

from __future__ import annotations

import hashlib
import json
import math
import multiprocessing
import platform
import subprocess
import sys
import time
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ..oas import Script, parse_file, validate
from . import paint
from .layout import CATALOG, ENGINE_VERSION, Timeline, describe, direct, state_key


@dataclass
class Settings:
    width: int = 960
    height: int = 540
    samples: int = 16
    seed: int = 7
    workers: int = 2
    frames: list[int] | None = None  # render only these frames (tests); no video
    encode: bool = True


@dataclass
class FramePlan:
    frame: int
    key: str
    shot: str
    petals: float | None = None
    focus_seed: int | None = None
    focus_strength: float = 1.0
    subtitle: str | None = None
    fade: float = 0.0
    tag: str = ""


@dataclass
class Drawing:
    key: str
    state: dict
    boil_seed: int
    frames: list[FramePlan] = field(default_factory=list)


def plan_frames(timeline: Timeline, only: list[int] | None = None) -> dict[str, Drawing]:
    """Group output frames by the drawing they show (twos and holds render once)."""
    drawings: dict[str, Drawing] = {}
    fps = timeline.fps
    frames = only if only is not None else range(timeline.frames)
    for f in frames:
        d = timeline.drawing_frame(f)
        state = timeline.frame_state(f)
        key = state_key(state)
        if key not in drawings:
            drawings[key] = Drawing(key, state, boil_seed=d)
        shot = timeline.shot_at(f)
        t = f / fps
        fp = FramePlan(f, key, shot.id, tag=f"OAA previs   {shot.id}  {shot.size} {shot.angle}".rstrip())
        for e in timeline.events:
            end = e.end if e.end is not None else e.t
            if not (e.t <= t < end):
                continue
            if e.kind == "fx" and e.name.startswith("petals"):
                fp.petals = t - e.t
            elif e.kind == "grammar" and e.name.startswith("focuslines"):
                fp.focus_seed = d
                fp.focus_strength = min(1.0, (t - e.t) * fps / 4 + 0.25)
            elif e.kind == "dialogue":
                fp.subtitle = e.text
            elif e.kind == "fade":
                fp.fade = min(1.0, (t - e.t) / max(end - e.t, 1e-3))
        drawings[key].frames.append(fp)
    return drawings


# --- painting (worker processes) -------------------------------------------------------

_PAINTER: paint.Painter | None = None


def _init_worker(width: int, height: int, index_info: dict, sun: tuple) -> None:
    global _PAINTER
    _PAINTER = paint.Painter(width, height, {int(k): v for k, v in index_info.items()}, sun)


def paint_drawing(exr: str, camera: dict, boil_seed: int, frames: list[FramePlan], out_dir: str) -> float:
    """Paint one drawing and write every output frame that shows it."""
    import numpy as np
    from PIL import Image

    start = time.time()
    painter = _PAINTER
    linear = painter.paint(paint.load_passes(exr), camera, boil_seed)
    for fp in frames:
        srgb = painter.finish(linear, fp.frame)
        image = Image.fromarray((srgb * 255 + 0.5).astype(np.uint8), "RGB")
        if fp.petals is not None:
            paint.petals(image, fp.petals)
        if fp.focus_seed is not None:
            paint.focus_lines(image, fp.focus_seed, fp.focus_strength)
        if fp.fade > 0:
            image = Image.blend(image, Image.new("RGB", image.size, (0, 0, 0)), fp.fade)
        if fp.subtitle:
            paint.subtitle(image, fp.subtitle)
        if fp.tag:
            paint.tag(image, fp.tag)
        image.save(Path(out_dir) / f"{fp.frame:05d}.png", compress_level=1)
    return time.time() - start


# --- Blender side ----------------------------------------------------------------------


def _build_scene(timeline: Timeline, script: Script, settings: Settings):
    from .blender_scene import PrevisScene

    props = {p.id: p.opts for p in script.entities_of("prop")}
    scene = PrevisScene(timeline.set_layout, timeline.chars, props, settings.width, settings.height,
                        settings.samples)
    import bpy

    return scene, {k: v for k, v in scene.index_info.items()}, scene.sun_direction(), bpy.app.version_string


def run(script_path: str | Path, out_dir: str | Path, settings: Settings | None = None, log=print) -> dict:
    from ..blender import thread

    settings = settings or Settings()
    out = Path(out_dir)
    # passes depend on the render settings as well as the drawing's state
    passes = out / "passes" / f"{settings.width}x{settings.height}_{settings.samples}spp"
    passes.mkdir(parents=True, exist_ok=True)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    t_start = time.time()

    source = Path(script_path).read_text(encoding="utf-8")
    script = parse_file(script_path)
    problems = validate(script, CATALOG)
    if problems:
        raise SystemExit("\n".join(str(p) for p in problems))
    timeline = direct(script, seed=settings.seed)
    drawings = plan_frames(timeline, settings.frames)
    log(f"{script.title}: {len(timeline.shots)} shots, {timeline.frames} frames, {len(drawings)} drawings")

    scene, index_info, sun, blender_version = thread.call(_build_scene, timeline, script, settings)
    log(f"set built in Blender {blender_version}")

    timings = {"render": {}, "paint": {}}
    ctx = multiprocessing.get_context("spawn")
    pool = ProcessPoolExecutor(max(1, settings.workers), mp_context=ctx, initializer=_init_worker,
                               initargs=(settings.width, settings.height, index_info, sun))
    pending: list[tuple[str, Future]] = []
    cached = 0
    try:
        for i, drawing in enumerate(drawings.values()):
            exr = passes / f"{drawing.key}.exr"
            if exr.exists():
                cached += 1
            else:
                timings["render"][drawing.key] = round(thread.call(scene.render, drawing.state, str(exr)), 2)
            pending.append((drawing.key, pool.submit(paint_drawing, str(exr), drawing.state["camera"],
                                                     drawing.boil_seed, drawing.frames, str(out / "frames"))))
            if (i + 1) % 20 == 0 or i + 1 == len(drawings):
                log(f"  drawings {i + 1}/{len(drawings)} ({cached} cached), {time.time() - t_start:.0f}s")
        for key, fut in pending:
            timings["paint"][key] = round(fut.result(), 2)
    finally:
        pool.shutdown(wait=True)

    manifest = {
        "title": script.title,
        "script": {"path": str(script_path), "sha256": hashlib.sha256(source.encode()).hexdigest()},
        "engine": ENGINE_VERSION,
        "settings": {k: v for k, v in settings.__dict__.items() if k != "frames"},
        "versions": {"python": platform.python_version(), "blender": blender_version},
        "timeline": describe(timeline),
        "drawings": {d.key: [fp.frame for fp in d.frames] for d in drawings.values()},
        "timings": timings,
    }

    if settings.frames is None:
        from . import audio

        mix, notes = audio.compose(script, timeline)
        audio.write_wav(out / "audio.wav", mix)
        manifest["music"] = notes
        contact_sheet(timeline, out / "frames", out / "contact_sheet.png")
        if settings.encode:
            encode(out / "frames", out / "audio.wav", out / f"{_slug(script.title)}_previs.mp4", timeline.fps)
    manifest["seconds"] = round(time.time() - t_start, 1)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    log(f"done in {manifest['seconds']}s -> {out}")
    return manifest


def _slug(title: str) -> str:
    return "".join(c.lower() if c.isalnum() else "_" for c in title).strip("_") or "previs"


def encode(frames_dir: Path, wav: Path, mp4: Path, fps: int) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames_dir / "%05d.png"),
           "-i", str(wav), "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(mp4)]
    subprocess.run(cmd, check=True)


def contact_sheet(timeline: Timeline, frames_dir: Path, path: Path, columns: int = 4) -> None:
    """One frame from the middle of each shot, labelled (the storyboard view of the film)."""
    from PIL import Image, ImageDraw

    thumbs = []
    for shot in timeline.shots:
        f = shot.start + shot.frames // 2
        img = Image.open(frames_dir / f"{f:05d}.png").convert("RGB")
        thumbs.append((shot, img.resize((480, 270), Image.LANCZOS)))
    rows = math.ceil(len(thumbs) / columns)
    pad, label = 12, 26
    sheet = Image.new("RGB", (columns * (480 + pad) + pad, rows * (270 + label + pad) + pad), (24, 22, 30))
    draw = ImageDraw.Draw(sheet)
    font = paint._font(16)
    for i, (shot, img) in enumerate(thumbs):
        x = pad + (i % columns) * (480 + pad)
        y = pad + (i // columns) * (270 + label + pad)
        sheet.paste(img, (x, y + label))
        secs = shot.frames / timeline.fps
        draw.text((x, y + 3), f"{shot.id}  {shot.size} {shot.angle}  {secs:.1f}s", font=font, fill=(235, 228, 240))
    sheet.save(path)


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m oaa.previs", description="Render a shot script as a previs video.")
    ap.add_argument("script")
    ap.add_argument("-o", "--out", default="out/previs")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--height", type=int, default=540)
    ap.add_argument("--samples", type=int, default=16)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--frames", help="comma-separated frame numbers to render (test mode, no video)")
    ap.add_argument("--no-encode", action="store_true")
    args = ap.parse_args(argv)
    frames = [int(f) for f in args.frames.split(",")] if args.frames else None
    settings = Settings(args.width, args.height, args.samples, args.seed, args.workers, frames, not args.no_encode)
    run(args.script, args.out, settings, log=lambda m: print(m, file=sys.stderr, flush=True))
    return 0
