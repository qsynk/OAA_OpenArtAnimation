"""Score and sound effects by code, from the same event timeline as the picture.

A small numpy synthesizer (DESIGN.md section 14, previs version): an additive
piano and a string pad play a cue built from the script's `music` entity
(key, tempo, motif); the composer places the motif on the bar grid and turns
the `swell` event into a cadence. Ambience comes from the scene (`wind:`),
and every `sfx`/`footstep` event gets a synthesized sound at its time, so
sound stays in sync with the picture without anyone writing timings twice.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

from ..oas import Script
from .layout import Timeline

SR = 48_000
NOTE_INDEX = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6,
              "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
MINOR_STEPS = (0, 2, 3, 5, 7, 8, 10)
MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)


def midi(name: str) -> int:
    """'D4' -> 62."""
    pitch, octave = name[:-1], int(name[-1])
    return 12 * (octave + 1) + NOTE_INDEX[pitch]


def hz(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


# --- signal helpers ---------------------------------------------------------------------


def fft_filter(x: np.ndarray, low: float | None = None, high: float | None = None, order: float = 2.0) -> np.ndarray:
    """Zero-phase band-limiting in the frequency domain (smooth Butterworth-like gains)."""
    n = len(x)
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    gain = np.ones_like(f)
    if high is not None:
        gain /= np.sqrt(1 + (f / high) ** (2 * order))
    if low is not None:
        gain /= np.sqrt(1 + (low / np.maximum(f, 1e-3)) ** (2 * order))
    spec *= gain[:, None] if spec.ndim == 2 else gain
    return np.fft.irfft(spec, n, axis=0)


def envelope(n: int, attack: float, release: float, hold: int | None = None) -> np.ndarray:
    t = np.arange(n) / SR
    env = np.minimum(1.0, t / max(attack, 1e-4))
    if hold is not None and hold < n:
        tail = np.clip(1 - (np.arange(n) - hold) / (release * SR), 0, 1)
        env = env * np.where(np.arange(n) < hold, 1.0, tail)
    return env


def pan(mono: np.ndarray, position: float) -> np.ndarray:
    """Equal-power pan, position -1 (left) .. 1 (right)."""
    a = (position + 1) * math.pi / 4
    return np.stack([mono * math.cos(a), mono * math.sin(a)], axis=-1)


def add(out: np.ndarray, sound: np.ndarray, t: float) -> None:
    i = int(round(t * SR))
    if i >= len(out):
        return
    if i < 0:
        sound, i = sound[-i:], 0
    n = min(len(sound), len(out) - i)
    out[i:i + n] += sound[:n]


# --- instruments -------------------------------------------------------------------------


def piano(note: int, seconds: float, velocity: float, rng: np.random.Generator) -> np.ndarray:
    """Additive piano: inharmonic partials, two-stage decay, hammer noise, damper release."""
    f0 = hz(note)
    ring = seconds + 0.35
    n = int(ring * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    bright = 0.55 + 0.45 * velocity
    for k in range(1, 16):
        fk = k * f0 * math.sqrt(1 + 0.00035 * k * k)
        if fk > 12_000:
            break
        amp = bright ** (k - 1) / k ** 0.9
        fast = 2.2 + 0.9 * k * (f0 / 260) ** 0.5
        slow = 0.32 + 0.08 * k * (f0 / 260)
        decay = 0.55 * np.exp(-fast * t) + 0.45 * np.exp(-slow * t)
        out += amp * decay * np.sin(2 * math.pi * fk * t + rng.random() * 6.28)
    hammer = fft_filter(rng.normal(0, 1, min(n, int(0.012 * SR))), low=800, high=4000) * 0.15
    out[:len(hammer)] += hammer * np.exp(-np.arange(len(hammer)) / (0.003 * SR))
    out *= envelope(n, 0.002, 0.3, hold=int(seconds * SR))
    return out * velocity / 4.0


def strings(notes: list[int], seconds: float, level: np.ndarray, rng: np.random.Generator,
            cutoff: float = 2200.0) -> np.ndarray:
    """A bowed-string pad: detuned additive saws with vibrato, slow attack and release.

    `level` is a per-sample gain over the note's whole length (attack/swell shaping).
    """
    n = len(level)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for note in notes:
        f0 = hz(note)
        for detune in (-0.0032, 0.0029):
            vib = 1 + 0.0035 * np.sin(2 * math.pi * (5.1 + rng.random() * 0.6) * t + rng.random() * 6.28)
            vib *= 1 + detune
            phase = 2 * math.pi * np.cumsum(f0 * vib) / SR
            for k in range(1, 40):
                if k * f0 > 7000:
                    break
                amp = math.exp(-((k * f0 / cutoff) ** 2)) / k
                out += amp * np.sin(k * phase)
    out *= envelope(n, 0.7, 0.9, hold=int(seconds * SR))
    return out * level / (2.5 * len(notes))


def chord_notes(root_pc: int, quality: str, low: int = 50) -> list[int]:
    """A close voicing: root in the bass register, then third, fifth and octave."""
    third = 3 if quality == "m" else 4
    root = low + (root_pc - low) % 12
    return [root - 12, root, root + third, root + 7, root + 12]


def diatonic_chord(tonic: int, minor: bool, degree: int) -> tuple[int, str]:
    """Triad on a scale degree (1-based). V in minor is major (harmonic minor)."""
    steps = MINOR_STEPS if minor else MAJOR_STEPS
    root = (tonic + steps[(degree - 1) % 7]) % 12
    third = (steps[(degree + 1) % 7] - steps[(degree - 1) % 7]) % 12
    quality = "m" if third == 3 else ""
    if minor and degree == 5:
        quality = ""
    return root, quality


# --- the cue ----------------------------------------------------------------------------


def compose(script: Script, timeline: Timeline, seed: int = 9) -> tuple[np.ndarray, list[dict]]:
    """The full stereo mix for a timeline, and a note list (for the manifest)."""
    rng = np.random.default_rng(seed)
    length = timeline.frames / timeline.fps
    n = int(math.ceil((length + 0.05) * SR))
    music = np.zeros((n, 2))
    fx = np.zeros((n, 2))
    notes_log: list[dict] = []
    cues = {e.id: e for e in script.entities_of("music")}

    starts = [e for e in timeline.events if e.kind == "music" and e.name in cues]
    swells = [e.t for e in timeline.events if e.kind == "music" and e.name == "swell"]
    for start in starts:
        _score(cues[start.name].opts, start.t, length, swells, music, notes_log, rng)

    scene_opts = script.scenes[0].opts if script.scenes else {}
    wind = float(scene_opts.get("wind", 0) or 0)
    if wind > 0:
        fx += _wind(n, wind, rng)
    for e in timeline.events:
        if e.kind == "footstep":
            add(fx, pan(_footstep(rng), rng.uniform(-0.25, 0.25)) * 0.55, e.t)
        elif e.kind == "sfx" and e.name == "door.metal":
            add(fx, pan(_metal_door(rng), -0.55), e.t)
        elif e.kind == "grammar" and e.name.startswith("focuslines"):
            add(music, pan(_chime(rng), 0.1) * 0.35, e.t)

    mix = _reverb(music, 2.4, 0.28, rng) + _reverb(fx, 0.9, 0.12, rng)
    fade = [e for e in timeline.events if e.kind == "fade"]
    gain = np.ones(n)
    for e in fade:
        t = np.arange(n) / SR
        gain *= np.clip(1 - (t - e.t) / max((e.end or e.t + 1) - e.t, 0.05), 0, 1)
    mix *= gain[:, None]
    mix = np.tanh(mix * 1.3) / 1.3
    peak = np.max(np.abs(mix)) or 1.0
    mix *= 0.89 / peak  # -1 dBFS
    return mix.astype(np.float32), notes_log


def _score(opts: dict, t0: float, length: float, swells: list[float], out: np.ndarray, log: list[dict],
           rng: np.random.Generator) -> None:
    key = opts.get("key", "Dm")
    minor = key.endswith("m")
    tonic = NOTE_INDEX[key[:-1] if minor else key]
    beat = 60.0 / float(opts.get("bpm", 84))
    bar = 4
    total_beats = int((length - t0) / beat) + 2
    instruments = set(str(opts.get("inst", "piano,strings")).split(","))
    phrases = [[midi(p) for p in phrase.split()] for phrase in str(opts.get("motif", "")).split("|") if phrase.strip()]

    # the swell becomes a cadence: iv from the start of its bar, V on the next beat, i to the end
    swell_beat = None
    if swells:
        swell_beat = max(1, math.ceil((swells[0] - t0) / beat - 0.25))
    loop = (1, 6, 3, 7) if minor else (1, 6, 4, 5)
    chords: list[tuple[int, int, tuple[int, str]]] = []
    cadence_bar = (swell_beat // bar) * bar if swell_beat is not None else None
    b = 0
    while b < total_beats:
        if cadence_bar is not None and b >= cadence_bar:
            chords.append((b, swell_beat + 1, diatonic_chord(tonic, minor, 4)))
            chords.append((swell_beat + 1, swell_beat + 2, diatonic_chord(tonic, minor, 5)))
            chords.append((swell_beat + 2, total_beats + 4, diatonic_chord(tonic, minor, 1)))
            break
        degree = loop[(b // bar) % len(loop)]
        chords.append((b, b + bar, diatonic_chord(tonic, minor, degree)))
        b += bar

    def at(beat_no: float) -> float:
        return t0 + beat_no * beat

    swell_t = at(swell_beat) if swell_beat is not None else None
    for b0, b1, (root, quality) in chords:
        voicing = chord_notes(root, quality)
        seconds = (b1 - b0) * beat
        if "strings" in instruments:
            m = int((seconds + 0.9) * SR)
            tt = at(b0) + np.arange(m) / SR
            level = 0.32 * np.ones(m)
            if swell_t is not None:
                level += 0.55 * np.clip((tt - swell_t) / 1.6, 0, 1) ** 1.5
            cutoff = 3200.0 if swell_t is not None and at(b0) >= swell_t - beat else 1900.0
            add(out, _spread(strings(voicing[1:], seconds, level, rng, cutoff), 0.35), at(b0))
            add(out, pan(strings([voicing[0]], seconds, level * 0.8, rng, 900.0), -0.1), at(b0))
        if "piano" in instruments:  # left hand: a gentle broken chord on each beat
            pattern = (voicing[0], voicing[3], voicing[2] + 12, voicing[3])
            for k in range(b1 - b0):
                if at(b0 + k) >= t0 + length:
                    break
                note = pattern[k % 4]
                last = b1 - b0 > 4 and k == 0
                dur = beat * (6 if last else 1.6)
                vel = 0.32 if k % 4 == 0 else 0.22
                add(out, pan(piano(note, dur, vel, rng), -0.3), at(b0 + k) + rng.normal(0, 0.006))
                log.append({"t": round(at(b0 + k), 3), "inst": "piano.lh", "note": note})

    if "piano" in instruments and phrases:  # the motif, on the bar grid
        def play(notes: list[int], start_beat: float, transpose: int, vel: float, hold_last: float = 0.0) -> None:
            rhythm = {4: (1, 1, 1.5, 0.5), 3: (1, 1, 2)}.get(len(notes), tuple([4 / len(notes)] * len(notes)))
            b = start_beat
            for i, (note, dur) in enumerate(zip(notes, rhythm)):
                length_s = (hold_last if i == len(notes) - 1 and hold_last else dur) * beat * 1.05
                add(out, pan(piano(note + transpose, length_s, vel, rng), 0.2), at(b) + rng.normal(0, 0.004))
                log.append({"t": round(at(b), 3), "inst": "piano.rh", "note": note + transpose})
                b += dur

        statement_bars = [1, 4]
        for sb in statement_bars:
            if cadence_bar is not None and (sb + len(phrases)) * bar > cadence_bar:
                break
            for i, phrase in enumerate(phrases):
                play(phrase, (sb + i) * bar, 0, 0.55 if sb == 1 else 0.48)
        if swell_beat is not None:
            last = phrases[-1]
            play(last, swell_beat, 12, 0.62, hold_last=8)


def _spread(mono: np.ndarray, width: float) -> np.ndarray:
    """Fake stereo width with a short Haas delay on one side."""
    d = int(0.011 * SR)
    right = np.concatenate([np.zeros(d), mono[:-d]]) if len(mono) > d else mono
    return np.stack([mono, (1 - width) * mono + width * right], axis=-1) * 0.8


# --- ambience and effects -----------------------------------------------------------------


def _wind(n: int, strength: float, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n) / SR
    gust = 0.55 + 0.45 * np.sin(2 * math.pi * 0.11 * t + 1.3) * np.sin(2 * math.pi * 0.047 * t + 0.4)
    low = fft_filter(rng.normal(0, 1, (n, 2)), low=60, high=420, order=1.5)
    air = fft_filter(rng.normal(0, 1, (n, 2)), low=600, high=2400, order=2)
    hum = fft_filter(rng.normal(0, 1, (n, 2)), low=40, high=160, order=2)  # the distant city
    wind = (low * 0.5 + air * 0.12 * gust[:, None] ** 2) * gust[:, None] + hum * 0.25
    return wind * strength * 0.12


def _footstep(rng: np.random.Generator) -> np.ndarray:
    """A shoe on concrete: a low thump with a gritty heel click."""
    n = int(0.16 * SR)
    t = np.arange(n) / SR
    thump = np.sin(2 * math.pi * (95 + rng.uniform(-8, 8)) * t) * np.exp(-t / 0.025)
    grit = fft_filter(rng.normal(0, 1, n), low=900, high=5000) * np.exp(-t / 0.012)
    scuff = fft_filter(rng.normal(0, 1, n), low=300, high=1800) * np.exp(-np.maximum(t - 0.03, 0) / 0.03) * (t > 0.02)
    return (0.6 * thump + 0.35 * grit + 0.12 * scuff) * rng.uniform(0.8, 1.0)


def _metal_door(rng: np.random.Generator) -> np.ndarray:
    """A heavy metal stairwell door: latch, hinge creak, then the body ringing as it swings."""
    n = int(2.2 * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    latch = fft_filter(rng.normal(0, 1, n), low=1500, high=7000) * np.exp(-t / 0.006)
    out += 0.7 * latch
    # hinge creak: a slowly gliding, rough tone
    cr = (t > 0.08) & (t < 0.95)
    glide = 310 + 140 * np.sin(math.pi * np.clip((t - 0.08) / 0.87, 0, 1)) + 25 * rng.normal(0, 1, n).cumsum() / SR ** 0.5 / 40
    phase = 2 * math.pi * np.cumsum(glide) / SR
    rough = 1 + 0.6 * np.sign(np.sin(2 * math.pi * 37 * t))
    creak = (np.sin(phase) + 0.5 * np.sin(2 * phase) + 0.3 * np.sin(3.01 * phase)) * rough
    creak = fft_filter(creak * cr * np.sin(math.pi * np.clip((t - 0.08) / 0.87, 0, 1)), low=250, high=2600)
    out += 0.22 * creak
    # the door body: inharmonic modes struck as the latch releases
    for f, d, a in ((132, 0.9, 1.0), (297, 0.6, 0.6), (523, 0.45, 0.45), (811, 0.3, 0.3), (1270, 0.2, 0.22),
                    (1906, 0.12, 0.15)):
        out += 0.25 * a * np.sin(2 * math.pi * f * t + rng.random() * 6.28) * np.exp(-t / d)
    return out * 0.7


def _chime(rng: np.random.Generator) -> np.ndarray:
    """A soft bell for an emotional accent (focus lines)."""
    n = int(3.0 * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for ratio, a, d in ((1.0, 1.0, 1.6), (2.76, 0.4, 0.8), (5.40, 0.2, 0.4), (8.93, 0.08, 0.2)):
        out += a * np.sin(2 * math.pi * hz(81) * ratio * t + rng.random()) * np.exp(-t / d)
    return out * envelope(n, 0.004, 0.1) * 0.3


def _reverb(dry: np.ndarray, seconds: float, wet: float, rng: np.random.Generator) -> np.ndarray:
    """Convolution with a synthetic room: decaying, darkening stereo noise."""
    m = int(seconds * SR)
    t = np.arange(m) / SR
    ir = rng.normal(0, 1, (m, 2)) * np.exp(-6.9 * t / seconds)[:, None]
    ir = fft_filter(ir, low=120, high=5200, order=1)
    ir[: int(0.012 * SR)] = 0  # pre-delay
    ir /= np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True))
    size = 1 << int(math.ceil(math.log2(len(dry) + m)))
    tail = np.stack([np.fft.irfft(np.fft.rfft(dry[:, c], size) * np.fft.rfft(ir[:, c], size), size)[: len(dry)]
                     for c in range(2)], axis=-1)
    return dry * (1 - wet * 0.5) + tail * wet


def write_wav(path: str | Path, audio: np.ndarray, sr: int = SR) -> None:
    data = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(audio.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
