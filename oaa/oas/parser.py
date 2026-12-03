"""Parser and validator for OAA shot scripts (`.oas`).

A shot script is line based. Whole-line comments start with `#`.

    production "<title>" key:value ...
    char|prop|set|music <id> key:value ...
    scene <n> @<set> key:value ...
    <shot> <duration> <size> [<angle>] [<subject>] [key:value ...] | <who>: <items> | <effects>

Errors carry the line number and, where possible, a suggestion, so an agent
can fix a line for a few tokens instead of rewriting it.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SHOT_SIZES = ("ECU", "CU", "MCU", "MS", "MLS", "LS", "WS", "EWS", "OS", "2S")
ANGLES = ("eye", "low", "high", "dutch")
ANGLE_VARIANTS = ("", ".3q", ".prof")
ENTITY_KINDS = ("char", "prop", "set", "music")
EFFECT_KINDS = ("fx", "sfx", "grammar", "music", "fade")
CHARACTER_KEYS = ("look", "ex", "hold", "key")

_SHOT_ID = re.compile(r"^s\d+[a-z]?$")
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(s|f)$")


class OasError(ValueError):
    """A problem in a shot script, with its line number."""

    def __init__(self, line_no: int, message: str) -> None:
        super().__init__(f"line {line_no}: {message}")
        self.line_no = line_no
        self.message = message


@dataclass
class Item:
    """One thing a character does in a shot.

    kind is "act" (an action, with an optional argument: `turn:rin`), "look",
    "ex" (expression), "hold", "key" (raw channel keys) or "say" (dialogue).
    """

    kind: str
    name: str
    arg: str | None = None


@dataclass
class Part:
    who: list[str]
    items: list[Item]


@dataclass
class Effect:
    kind: str  # fx, sfx, grammar, music, fade
    name: str
    at: float  # seconds from the start of the shot


@dataclass
class Shot:
    id: str
    duration: float  # seconds
    size: str
    angle: str
    subject: str | None
    opts: dict[str, str]
    parts: list[Part]
    effects: list[Effect]
    line_no: int

    @property
    def cam(self) -> str | None:
        return self.opts.get("cam")


@dataclass
class Scene:
    number: int
    set_id: str
    opts: dict[str, str]
    shots: list[Shot]
    line_no: int


@dataclass
class Entity:
    kind: str
    id: str
    opts: dict[str, str]
    line_no: int


@dataclass
class Script:
    title: str
    opts: dict[str, str]
    entities: dict[str, Entity] = field(default_factory=dict)
    scenes: list[Scene] = field(default_factory=list)

    @property
    def fps(self) -> int:
        return int(self.opts.get("fps", "24"))

    @property
    def resolution(self) -> tuple[int, int]:
        w, h = self.opts.get("res", "1920x1080").lower().split("x")
        return int(w), int(h)

    @property
    def duration(self) -> float:
        return sum(shot.duration for scene in self.scenes for shot in scene.shots)

    def entities_of(self, kind: str) -> list[Entity]:
        return [e for e in self.entities.values() if e.kind == kind]

    def shots(self) -> Iterable[tuple[Scene, Shot]]:
        for scene in self.scenes:
            for shot in scene.shots:
                yield scene, shot


# --- tokenizing ---------------------------------------------------------------


def _tokens(text: str, line_no: int) -> list[str]:
    """Split on whitespace and `|`, keeping quoted text (and key:"quoted") whole."""
    tokens: list[str] = []
    current: list[str] = []
    in_quote = False
    for ch in text:
        if in_quote:
            current.append(ch)
            if ch == '"':
                in_quote = False
        elif ch == '"':
            current.append(ch)
            in_quote = True
        elif ch.isspace() or ch == "|":
            if current:
                tokens.append("".join(current))
                current = []
            if ch == "|":
                tokens.append("|")
        else:
            current.append(ch)
    if in_quote:
        raise OasError(line_no, "unclosed quote")
    if current:
        tokens.append("".join(current))
    return tokens


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def _key_value(token: str) -> tuple[str, str] | None:
    if token.startswith('"') or ":" not in token:
        return None
    key, value = token.split(":", 1)
    if not key:
        return None
    return key, _unquote(value)


def parse_time(text: str, fps: int, line_no: int = 0) -> float:
    """`12f`, `1.5s` or a bare number of seconds -> seconds."""
    match = _DURATION.match(text)
    if match:
        value = float(match.group(1))
        return value / fps if match.group(2) == "f" else value
    try:
        return float(text)
    except ValueError:
        raise OasError(line_no, f"bad time '{text}' (use 1.5s or 12f)") from None


def _suggest(word: str, choices: Iterable[str]) -> str:
    close = difflib.get_close_matches(word, list(choices), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


# --- parsing -------------------------------------------------------------------


def parse(text: str) -> Script:
    """Parse a shot script. Raises OasError on the first syntax error."""
    script: Script | None = None
    scene: Scene | None = None

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = _tokens(line, line_no)
        head = tokens[0]

        if head == "production":
            if script is not None:
                raise OasError(line_no, "only one production line is allowed")
            if len(tokens) < 2 or not tokens[1].startswith('"'):
                raise OasError(line_no, 'production needs a quoted title: production "Title" ...')
            script = Script(title=_unquote(tokens[1]), opts=_options(tokens[2:], line_no))
            continue

        if script is None:
            raise OasError(line_no, "the script must start with a production line")

        if head in ENTITY_KINDS:
            if len(tokens) < 2 or ":" in tokens[1]:
                raise OasError(line_no, f"{head} needs an id: {head} <id> key:value ...")
            entity_id = tokens[1]
            if entity_id in script.entities:
                raise OasError(line_no, f"'{entity_id}' is already defined")
            script.entities[entity_id] = Entity(head, entity_id, _options(tokens[2:], line_no), line_no)
            continue

        if head == "scene":
            if len(tokens) < 3 or not tokens[1].isdigit() or not tokens[2].startswith("@"):
                raise OasError(line_no, "scene needs a number and a set: scene 1 @<set> ...")
            scene = Scene(int(tokens[1]), tokens[2][1:], _options(tokens[3:], line_no), [], line_no)
            script.scenes.append(scene)
            continue

        if _SHOT_ID.match(head):
            if scene is None:
                raise OasError(line_no, "a shot must come after a scene line")
            scene.shots.append(_parse_shot(tokens, script.fps, line_no))
            continue

        raise OasError(line_no, f"unknown line type '{head}'")

    if script is None:
        raise OasError(0, "empty script: it must start with a production line")
    return script


def parse_file(path: str | Path) -> Script:
    return parse(Path(path).read_text(encoding="utf-8"))


def _options(tokens: list[str], line_no: int) -> dict[str, str]:
    opts: dict[str, str] = {}
    for token in tokens:
        kv = _key_value(token)
        if kv is None:
            raise OasError(line_no, f"expected key:value, got '{token}'")
        opts[kv[0]] = kv[1]
    return opts


def _split_segments(tokens: list[str]) -> list[list[str]]:
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token == "|":
            segments.append([])
        else:
            segments[-1].append(token)
    return segments


def _parse_shot(tokens: list[str], fps: int, line_no: int) -> Shot:
    segments = _split_segments(tokens)
    header = segments[0]
    if len(header) < 3:
        raise OasError(line_no, "a shot needs an id, a duration and a size: s1 3s MS ...")

    shot_id, duration_text, size = header[0], header[1], header[2]
    if not _DURATION.match(duration_text):
        raise OasError(line_no, f"{shot_id}: bad duration '{duration_text}' (use 3s or 36f)")
    duration = parse_time(duration_text, fps, line_no)
    if duration <= 0:
        raise OasError(line_no, f"{shot_id}: duration must be positive")
    if size not in SHOT_SIZES:
        raise OasError(line_no, f"{shot_id}: unknown shot size '{size}'{_suggest(size, SHOT_SIZES)}")

    angle = "eye"
    subject: str | None = None
    opts: dict[str, str] = {}
    for token in header[3:]:
        kv = _key_value(token)
        if kv is not None:
            opts[kv[0]] = kv[1]
            continue
        base, _, variant = token.partition(".")
        if base in ANGLES:
            if ("." + variant if variant else "") not in ANGLE_VARIANTS:
                raise OasError(line_no, f"{shot_id}: unknown angle variant '{token}' (use .3q or .prof)")
            angle = token
            continue
        if subject is not None:
            raise OasError(line_no, f"{shot_id}: two subjects ('{subject}', '{token}')")
        subject = token

    parts: list[Part] = []
    effects: list[Effect] = []
    for segment in segments[1:]:
        if not segment:
            raise OasError(line_no, f"{shot_id}: empty segment between '|'")
        first = segment[0]
        if first.endswith(":") and len(first) > 1:
            who = [w for w in first[:-1].split(",") if w]
            parts.append(Part(who, [_parse_item(t) for t in segment[1:]]))
        else:
            for token in segment:
                effects.append(_parse_effect(token, shot_id, fps, line_no))

    return Shot(shot_id, duration, size, angle, subject, opts, parts, effects, line_no)


def _parse_item(token: str) -> Item:
    if token.startswith('"'):
        return Item("say", _unquote(token))
    kv = _key_value(token)
    if kv is None:
        return Item("act", token)
    key, value = kv
    if key in CHARACTER_KEYS:
        return Item(key, value)
    return Item("act", key, value)


def _parse_effect(token: str, shot_id: str, fps: int, line_no: int) -> Effect:
    kv = _key_value(token)
    if kv is None or kv[0] not in EFFECT_KINDS:
        hint = _suggest(token.split(":", 1)[0], EFFECT_KINDS) if kv else ""
        raise OasError(line_no, f"{shot_id}: expected an effect like fx:<name>, got '{token}'{hint}")
    kind, rest = kv
    name, _, at_text = rest.partition("@")
    at = parse_time(at_text, fps, line_no) if at_text else 0.0
    return Effect(kind, name, at)


# --- validation ----------------------------------------------------------------


def validate(script: Script, catalog: dict[str, Iterable[str]] | None = None) -> list[OasError]:
    """Check references and, with a catalog, preset names. Returns all problems found.

    catalog maps "act", "ex", "fx", "sfx", "grammar", "cam" and "build" to the
    names the engine knows. Missing keys are not checked.
    """
    catalog = {k: set(v) for k, v in (catalog or {}).items()}
    problems: list[OasError] = []
    chars = {e.id for e in script.entities_of("char")}
    props = {e.id for e in script.entities_of("prop")}
    sets = {e.id for e in script.entities_of("set")}
    music = {e.id for e in script.entities_of("music")}

    def check(name: str, kind: str, line_no: int, label: str) -> None:
        known = catalog.get(kind)
        if known is not None and name not in known:
            problems.append(OasError(line_no, f"unknown {label} '{name}'{_suggest(name, known)}"))

    for entity in script.entities_of("set"):
        if "build" in entity.opts:
            check(entity.opts["build"], "build", entity.line_no, "set builder")

    for scene in script.scenes:
        if scene.set_id not in sets:
            problems.append(OasError(scene.line_no, f"unknown set '{scene.set_id}'{_suggest(scene.set_id, sets)}"))
        if "music" in scene.opts and scene.opts["music"] not in music:
            problems.append(OasError(scene.line_no, f"unknown music '{scene.opts['music']}'"))
        for shot in scene.shots:
            ln = shot.line_no
            if shot.subject:
                for name in re.split(r"[>,]", shot.subject):
                    base = name.split(".", 1)[0]
                    if base not in chars | props:
                        problems.append(OasError(ln, f"{shot.id}: unknown subject '{base}'{_suggest(base, chars | props)}"))
            if shot.cam:
                check(shot.cam, "cam", ln, "camera move")
            for part in shot.parts:
                for who in part.who:
                    if who not in chars:
                        problems.append(OasError(ln, f"{shot.id}: unknown character '{who}'{_suggest(who, chars)}"))
                for item in part.items:
                    if item.kind == "act":
                        check(item.name, "act", ln, f"action ({shot.id})")
                        if item.arg and item.arg not in chars | props:
                            problems.append(OasError(ln, f"{shot.id}: unknown target '{item.arg}'"))
                    elif item.kind == "ex":
                        for name in re.split(r"[>+]", item.name):
                            check(name.split("*", 1)[0], "ex", ln, f"expression ({shot.id})")
                    elif item.kind == "look":
                        if item.name not in chars | props and item.name not in catalog.get("look", {item.name}):
                            problems.append(OasError(ln, f"{shot.id}: unknown look target '{item.name}'"))
                    elif item.kind == "hold":
                        try:
                            parse_time(item.name, script.fps, ln)
                        except OasError as exc:
                            problems.append(exc)
            for effect in shot.effects:
                if effect.kind in ("fx", "sfx", "grammar"):
                    check(effect.name, effect.kind, ln, f"{effect.kind} ({shot.id})")
                if effect.at > shot.duration:
                    problems.append(OasError(ln, f"{shot.id}: {effect.kind}:{effect.name} at {effect.at:g}s is after the shot ends"))
    return problems
