"""Paint a drawing from render passes: cel shading, painted sky, haze, lines, finishing.

This is the compositor half of the hybrid look (doc/oaa/DESIGN.md sections 10-12
and 18.5) in numpy: the 3D render supplies only data (colour, light, depth,
normal, object id); the look is made here, so it does not depend on a GPU
renderer. Overlays (petals, focus lines, subtitles) are drawn with Pillow.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def hex_linear(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    c = np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, None)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


# --- passes ----------------------------------------------------------------------------


def load_passes(path: str | Path) -> dict[str, np.ndarray]:
    """Read a Blender multi-part EXR into named float32 arrays (row 0 = top)."""
    import OpenEXR

    groups: dict[str, dict[str, np.ndarray]] = {}
    with OpenEXR.File(str(path), separate_channels=True) as f:
        for part in f.parts:
            for name, channel in part.channels.items():
                prefix, _, comp = name.rpartition(".")
                groups.setdefault(prefix.split(".", 1)[-1], {})[comp] = channel.pixels.astype(np.float32)

    def stack(group: str, comps: str) -> np.ndarray:
        g = groups[group]
        return np.stack([g[c] for c in comps], axis=-1)

    def single(group: str) -> np.ndarray:
        g = groups[group]
        return next(iter(g.values()))

    out = {
        "alpha": groups["Combined"]["A"],
        "albedo": stack("Diffuse Color", "RGB"),
        "direct": stack("Diffuse Direct", "RGB"),
        "depth": single("Depth"),
        "normal": stack("Normal", "XYZ"),
        "index": np.rint(single("Object Index")).astype(np.int32),
    }
    for name in ("Emission", "Emit"):  # the pass name differs between Blender versions
        if name in groups:
            out["emit"] = stack(name, "RGB")
            break
    return out


# --- small image tools -----------------------------------------------------------------


def box_blur(img: np.ndarray, radius: int) -> np.ndarray:
    if radius < 1:
        return img
    out = img.astype(np.float32)
    for axis in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[axis] = (radius + 1, radius)
        padded = np.pad(out, pad, mode="edge")
        c = np.cumsum(padded, axis=axis)
        hi = np.take(c, np.arange(2 * radius + 1, c.shape[axis]), axis=axis)
        lo = np.take(c, np.arange(0, c.shape[axis] - 2 * radius - 1), axis=axis)
        out = (hi - lo) / (2 * radius + 1)
    return out


def blur(img: np.ndarray, radius: int, passes: int = 3) -> np.ndarray:
    for _ in range(passes):
        img = box_blur(img, radius)
    return img


def smoothstep(a: float, b: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class Noise:
    """Seeded value noise on a wrapping lattice (smooth, cheap, deterministic)."""

    def __init__(self, seed: int, size: int = 256) -> None:
        self.grid = np.random.default_rng(seed).random((size, size), dtype=np.float32)
        self.size = size

    def __call__(self, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        s = self.size
        u0 = np.floor(u).astype(np.int64)
        v0 = np.floor(v).astype(np.int64)
        fu = u - u0
        fv = v - v0
        fu = fu * fu * (3 - 2 * fu)
        fv = fv * fv * (3 - 2 * fv)
        g = self.grid
        a = g[v0 % s, u0 % s]
        b = g[v0 % s, (u0 + 1) % s]
        c = g[(v0 + 1) % s, u0 % s]
        d = g[(v0 + 1) % s, (u0 + 1) % s]
        return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv

    def fbm(self, u: np.ndarray, v: np.ndarray, octaves: int = 4) -> np.ndarray:
        total = np.zeros_like(u, dtype=np.float32)
        amp, norm = 1.0, 0.0
        for o in range(octaves):
            total += amp * self(u * (2 ** o) + 17.3 * o, v * (2 ** o) + 5.1 * o)
            norm += amp
            amp *= 0.5
        return total / norm


# --- the look ---------------------------------------------------------------------------

DUSK = {
    "lit": hex_linear("#fff0dc") * np.array([1.0, 0.86, 0.72], dtype=np.float32),
    "shadow_bg": hex_linear("#8a86c0"),
    "shadow_char": hex_linear("#b9a3c8"),
    "rim": hex_linear("#ffc49a"),
    "line_char": hex_linear("#2a1a22"),
    "sky": [  # elevation (radians) -> colour
        (-0.30, "#c9a3a8"), (-0.02, "#f6c0a0"), (0.0, "#ffb98c"), (0.05, "#fca58f"),
        (0.12, "#e99aa6"), (0.24, "#a98fbf"), (0.42, "#6e72ad"), (0.75, "#3c4683"), (1.6, "#26305e"),
    ],
    "sun": hex_linear("#ffd2a0"),
    "cloud_lit": hex_linear("#ffc2b0"),
    "cloud_shade": hex_linear("#9c86b8"),
}


class Painter:
    def __init__(self, width: int, height: int, index_info: dict[int, dict], sun_direction, look: dict = DUSK,
                 sun_energy: float = 3.2, sun_color_lum: float = 0.55) -> None:
        self.w, self.h = width, height
        self.look = look
        self.sun = np.array(sun_direction, dtype=np.float32)
        self.light_scale = 1.0 / (sun_energy * sun_color_lum)
        max_index = max(index_info) + 1 if index_info else 1
        self.is_char = np.zeros(max_index + 1, dtype=bool)
        self.is_unlit = np.zeros(max_index + 1, dtype=bool)
        self.no_line = np.zeros(max_index + 1, dtype=bool)
        for idx, info in index_info.items():
            self.is_char[idx] = info["kind"] == "char"
            self.is_unlit[idx] = info["part"].endswith(("glint", "tear"))
            self.no_line[idx] = bool(info.get("noline"))
        self.sky_noise = Noise(11)
        self.paper = (Noise(5).fbm(*np.meshgrid(np.arange(width) / 9.0, np.arange(height) / 9.0), octaves=3) - 0.5)
        sky = look["sky"]
        self.sky_e = np.array([e for e, _ in sky], dtype=np.float32)
        self.sky_c = np.stack([hex_linear(c) for _, c in sky])
        ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
        self.ndc_x = (xs + 0.5) / width * 2 - 1
        self.ndc_y = 1 - (ys + 0.5) / height * 2
        r2 = self.ndc_x ** 2 + (self.ndc_y * height / width) ** 2
        self.vignette = (1.0 - 0.28 * r2)[..., None].astype(np.float32)

    # rays through each pixel, in world space
    def rays(self, camera: dict) -> np.ndarray:
        rot = np.array(camera["rot"], dtype=np.float32)
        half_w = 18.0 / camera["lens"]
        half_h = half_w * self.h / self.w
        d = np.stack([self.ndc_x * half_w, self.ndc_y * half_h, -np.ones_like(self.ndc_x)], axis=-1)
        world = d @ rot.T
        return world / np.linalg.norm(world, axis=-1, keepdims=True)

    def sky(self, rays: np.ndarray) -> np.ndarray:
        elev = np.arcsin(np.clip(rays[..., 2], -1, 1))
        az = np.arctan2(rays[..., 0], rays[..., 1])
        col = np.stack([np.interp(elev, self.sky_e, self.sky_c[:, i]) for i in range(3)], axis=-1)
        cos_sun = np.clip(rays @ self.sun, -1, 1)
        ang = np.arccos(cos_sun)
        glow = 0.9 * np.exp(-(ang / 0.10) ** 2) + 0.35 * np.exp(-(ang / 0.45) ** 2)
        col = col + glow[..., None] * self.look["sun"]
        disc = smoothstep(0.016, 0.010, ang)
        col = col * (1 - disc[..., None]) + disc[..., None] * (self.look["sun"] * 2.4)
        # streaky dusk clouds, lit from below near the sun
        u, v = az * 5.0, elev * 34.0
        n = self.sky_noise.fbm(u, v * 0.55, octaves=4)
        band = smoothstep(0.02, 0.07, elev) * (1 - smoothstep(0.30, 0.48, elev))
        cover = smoothstep(0.52, 0.66, n) * band
        lit = np.clip(0.35 + 0.65 * np.exp(-(ang / 0.9) ** 2) - (n - 0.6) * 1.5, 0, 1)
        cloud = self.look["cloud_shade"] * (1 - lit[..., None]) + self.look["cloud_lit"] * lit[..., None]
        return col * (1 - cover[..., None] * 0.85) + cloud * (cover[..., None] * 0.85)

    def paint(self, passes: dict, camera: dict, boil_seed: int) -> np.ndarray:
        look = self.look
        alpha = passes["alpha"][..., None]
        # passes are premultiplied by coverage against the (transparent) sky: undo that
        covered = alpha > 1e-3
        inv = np.where(covered, 1.0 / np.maximum(alpha, 1e-3), 0.0)
        albedo = passes["albedo"] * inv
        direct = passes["direct"] * inv
        emit = passes["emit"] * inv if "emit" in passes else None
        depth = np.where(passes["depth"] > 1e6, 1e6, passes["depth"])
        normal = passes["normal"]
        idx = np.clip(passes["index"], 0, len(self.is_char) - 1)
        char = self.is_char[idx]
        unlit = self.is_unlit[idx]
        rays = self.rays(camera)

        # cel shading: two tones plus a highlight band, shadow colours by layer
        light = (direct @ LUMA) * self.light_scale
        light = blur(light, 1, passes=2)  # tame sampling noise before thresholding (thin wire shadows)
        lit = smoothstep(0.07, 0.13, light)[..., None]
        shadow = np.where(char[..., None], look["shadow_char"], look["shadow_bg"])
        tone = shadow * (1 - lit) + look["lit"] * lit
        high = (smoothstep(0.80, 0.86, light) * char)[..., None]
        color = albedo * tone * (1 + 0.14 * high)
        # rim light on characters, from the sun behind them
        facing_cam = np.abs(np.sum(normal * rays, axis=-1))
        rim = (char & (normal @ self.sun > 0.15)) * smoothstep(0.42, 0.25, facing_cam)
        color = color + (rim * 0.55)[..., None] * look["rim"] * albedo * 2.0
        color = np.where(unlit[..., None], albedo * 1.15, color)
        # painted texture on the background only
        color = color * (1 + np.where(char, 0.0, 0.06 * self.paper))[..., None]

        sky = self.sky(rays)
        # aerial perspective: distant geometry fades into the sky behind it
        haze = (np.clip((depth - 22.0) / 260.0, 0, 1) ** 0.7 * 0.82)[..., None]
        haze = np.where(char[..., None], 0.0, haze)
        color = color * (1 - haze) + sky * haze
        if emit is not None:  # lit windows and lamps shine through the haze
            color = color + emit * (1 - 0.55 * haze)
        img = sky * (1 - alpha) + color * alpha

        lines, line_alpha = self.lines(idx, depth, normal, char, alpha[..., 0], boil_seed, self.no_line[idx])
        line_color = np.where(char[..., None], look["line_char"], img * 0.42)
        img = img * (1 - line_alpha[..., None]) + line_color * line_alpha[..., None]
        return img

    def lines(self, idx, depth, normal, char, alpha, boil_seed, no_line):
        h, w = idx.shape
        edge = np.zeros((h, w), dtype=bool)
        rel_depth = np.zeros((h, w), dtype=bool)
        for dy, dx in ((0, 1), (1, 0)):
            a = (slice(0, h - dy), slice(0, w - dx))
            b = (slice(dy, h), slice(dx, w))
            id_diff = idx[a] != idx[b]
            front_a = depth[a] <= depth[b]
            e_id_a = id_diff & front_a
            e_id_b = id_diff & ~front_a
            dd = np.abs(depth[a] - depth[b]) / np.minimum(depth[a], depth[b])
            same = ~id_diff
            e_depth = same & (dd > 0.06)
            crease = same & (np.sum(normal[a] * normal[b], axis=-1) < 0.55)
            edge[a] |= e_id_a | e_depth | crease
            edge[b] |= e_id_b
            rel_depth[a] |= e_depth
        edge &= (alpha > 0.2) & ~no_line
        # thicker lines on characters, thin and fading lines in the distance
        thick = np.zeros_like(edge)
        thick[1:, :] |= edge[:-1, :]
        thick[:, 1:] |= edge[:, :-1]
        line = np.where(char, (edge | thick).astype(np.float32), edge.astype(np.float32))
        fade = np.where(char, 1.0, np.clip(1.0 - (depth - 12.0) / 90.0, 0.12, 0.8))
        line = line * fade
        # line boil: characters' lines move a little with every new drawing
        rng = np.random.default_rng(boil_seed)
        noise = Noise(int(rng.integers(1 << 30)), 64)
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        ox = np.rint((noise(xs / 18.0, ys / 18.0) - 0.5) * 1.6).astype(np.int64)
        oy = np.rint((noise(xs / 18.0 + 31.0, ys / 18.0 + 7.0) - 0.5) * 1.6).astype(np.int64)
        sy = np.clip(ys.astype(np.int64) + oy, 0, h - 1)
        sx = np.clip(xs.astype(np.int64) + ox, 0, w - 1)
        boiled = line[sy, sx]
        line = np.where(char | char[sy, sx], boiled, line)
        soft = box_blur(line, 1) * 0.5 + line * 0.5
        return line, np.clip(soft * 1.1, 0, 1)

    def finish(self, img: np.ndarray, frame: int, fade: float = 0.0) -> np.ndarray:
        """撮影 finishing: bloom, diffusion, vignette, grade, grain; returns sRGB 0..1."""
        lum = img @ LUMA
        bright = np.clip(lum - 0.75, 0, None)[..., None] * img
        img = img + 0.45 * blur(bright, 9) * np.array([1.0, 0.82, 0.66], dtype=np.float32)
        soft = blur(img, 4, passes=2)
        img = 1 - (1 - img) * (1 - 0.16 * soft)  # diffusion (screen)
        img = img * self.vignette
        srgb = linear_to_srgb(img)
        srgb = srgb * 0.96 + 0.025  # lifted blacks, gentle film response
        grain = np.random.default_rng(frame + 1000).normal(0, 0.012, srgb.shape[:2]).astype(np.float32)
        srgb = srgb + grain[..., None]
        if fade > 0:
            srgb = srgb * (1 - fade)
        return np.clip(srgb, 0, 1)


# --- overlays (drawn on the sRGB image) --------------------------------------------------


def _font(size: int):
    from PIL import ImageFont

    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                 "C:/Windows/Fonts/arialbd.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def petals(image, t: float, seed: int = 4, count: int = 26, strength: float = 1.0) -> None:
    """fx:petals.light -- drifting petals, animated on ones (like real 撮影 effects)."""
    from PIL import Image, ImageDraw

    w, h = image.size
    s = 2
    layer = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    rng = np.random.default_rng(seed)
    for _ in range(count):
        x0, y0 = rng.random() * w, rng.random() * h
        vx, vy = -30 - rng.random() * 40, 25 + rng.random() * 35
        size = (4 + rng.random() * 5) * w / 960
        sway, phase, spin = 10 + rng.random() * 20, rng.random() * 6.28, 1.5 + rng.random() * 2.5
        x = (x0 + vx * t + sway * math.sin(t * 1.7 + phase)) % (w + 40) - 20
        y = (y0 + vy * t) % (h + 40) - 20
        a = spin * t + phase
        pts = []
        for k in range(10):
            th = k / 10 * 2 * math.pi
            px, py = size * math.cos(th), size * 0.45 * math.sin(th)
            pts.append(((x + px * math.cos(a) - py * math.sin(a)) * s, (y + px * math.sin(a) + py * math.cos(a)) * s))
        draw.polygon(pts, fill=(250, 196, 210, int(215 * strength)))
    layer = layer.resize((w, h), Image.LANCZOS)
    image.alpha_composite(layer) if image.mode == "RGBA" else image.paste(layer, (0, 0), layer)


def focus_lines(image, seed: int, strength: float = 1.0) -> None:
    """grammar:focuslines.soft -- 集中線 converging on the centre, redrawn on twos."""
    from PIL import Image, ImageDraw

    w, h = image.size
    s = 2
    layer = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    rng = np.random.default_rng(seed)
    cx, cy = w * s / 2, h * s / 2
    outer = math.hypot(cx, cy) * 1.1
    for _ in range(90):
        a = rng.random() * 2 * math.pi
        width = math.radians(0.15 + rng.random() * 0.45)
        inner = outer * (0.52 + rng.random() * 0.22)
        p1 = (cx + inner * math.cos(a), cy + inner * math.sin(a))
        p2 = (cx + outer * math.cos(a - width), cy + outer * math.sin(a - width))
        p3 = (cx + outer * math.cos(a + width), cy + outer * math.sin(a + width))
        draw.polygon([p1, p2, p3], fill=(255, 246, 236, int(120 * strength)))
    layer = layer.resize((w, h), Image.LANCZOS)
    image.paste(layer, (0, 0), layer)


def subtitle(image, text: str) -> None:
    from PIL import ImageDraw

    w, h = image.size
    font = _font(max(14, int(h * 0.048)))
    draw = ImageDraw.Draw(image)
    box = draw.textbbox((0, 0), text, font=font, stroke_width=3)
    tw = box[2] - box[0]
    draw.text(((w - tw) / 2, h * 0.86), text, font=font, fill=(255, 255, 255), stroke_width=3, stroke_fill=(20, 16, 24))


def tag(image, text: str) -> None:
    from PIL import ImageDraw

    w, h = image.size
    font = _font(max(10, int(h * 0.024)))
    ImageDraw.Draw(image).text((int(w * 0.015), int(h * 0.018)), text, font=font, fill=(255, 255, 255),
                               stroke_width=2, stroke_fill=(30, 24, 36))
