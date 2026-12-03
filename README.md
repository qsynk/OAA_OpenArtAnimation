# OAA — Open Art Animation

OAA is an animation production engine in which AI agents make hand-drawn-looking
2D anime **entirely through code**. It covers story, storyboard, animatic, layout,
key animation and inbetweens, ink & paint, toon-shaded 3D backgrounds rendered with
an embedded Blender, compositing (撮影), editing and sound.

OAA is a fork of [OpenToonz](https://github.com/opentoonz/opentoonz), extended with:

- **An MCP server**, so any AI client (Claude Code, Claude Desktop, …) can drive the
  app through tools, and **a built-in multi-agent orchestrator** for autonomous
  productions.
- **A hand-drawn stroke engine**: line weight, taper, wobble and line boil,
  generated procedurally.
- **Hybrid characters**: a 3D proxy for pose and perspective, redrawn as 2D line
  art, plus 2D model-sheet templates for faces, eyes, mouths and hair.
- **Embedded Blender** (`bpy`) for 3D environments, rendered as passes and turned
  into a painted, hand-drawn look by OAA's own compositing FX.
- **Strict layers**: every element lives on its own layer (line, paint, shadow,
  highlight, rim, BG passes, effects).
- **Total data retention**: every AI action and human edit is logged with
  before/after state, so a custom model can be trained later.
- **Three looks from one script**: `anime2d` (hand-drawn characters over
  painted 3D sets), `cgx` (toon-shaded 3D characters with matching lines) and
  `film3d` (full 3D), all driven by the same characters, actions and shots.
- **A token budget built in**: agents write compact shot scripts (`.oas`,
  about 10 tokens per second of film) and a reusable engine does the craft.
  A 30-minute production is designed to fit in about 1M input and 100k output
  tokens. See [section 18 of the design](doc/oaa/DESIGN.md).

Humans can step in at any stage, or supply their own story, script, storyboard,
animatic or voiceovers.

## Status

Phase 0 (foundation) is complete on Linux; Windows is built by CI. See
[doc/oaa/DESIGN.md](doc/oaa/DESIGN.md) for the full design and roadmap.

| Phase | Topic | State |
|---|---|---|
| 0 | Fork, license, builds, embedded Python + Blender spike, MCP stub | done |
| 1 | Core command API + data lake | planned |
| 2 | MCP tools, review tools, shot script (`.oas`) | planned |
| 3 | Hand-drawn stroke engine + 2D templates | planned |
| 4 | Blender environments + compositing FX | planned |
| 5 | Characters, motion library, lighting, layer schema, `cgx` look | planned |
| 6 | Story → storyboard → animatic → edit, audio | planned |
| 7 | Orchestrator, system prompts, knowledge base | planned |
| 8 | GUI panels, Windows installer, `film3d` look, ≤30 s demo | planned |
| 9 | Long-form (30+ min) hardening | planned |

### Early demo: a previs from a shot script

`oaa.previs` already turns the example shot script
([doc/oaa/examples/rooftop_demo.oas](doc/oaa/examples/rooftop_demo.oas):
7 shots, 23 seconds, about 220 tokens) into a finished animatic with no
hand-written timing:

- **Layout and acting**: cameras are placed from shot size and angle (headroom,
  the 180° line, the fence). Characters act with anticipation, overshoot and
  settle, a head that leads the turn, moving holds, blinks, a distance-driven
  walk with footsteps, and lip flaps. Drawings are on twos.
- **Set**: the rooftop and city are built and rendered as passes in the
  embedded Blender.
- **Look**: the passes are painted with cel shading, a dusk sky, haze, ink
  lines with boil, petals, focus lines and 撮影 finishing.
- **Sound**: the score, wind, the door, footsteps and a chime are composed by
  code from the same event timeline as the picture.

Characters are simple 3D stand-ins until the hand-drawn character pipeline
(phases 3–5) replaces them.

```bash
python -m oaa.previs doc/oaa/examples/rooftop_demo.oas -o out/previs --width 1280 --height 720
```

## Repository layout

| Path | Contents |
|---|---|
| `toonz/sources/` | C++ application (OpenToonz base plus new `oaa*` modules) |
| `oaa/` | Python package that runs inside OAA (MCP server, orchestrator, Blender bridge, data lake) |
| `stuff/` | Runtime data: shaders, FX layouts, brushes, profiles |
| `doc/oaa/` | OAA design documents |
| `tools/` | Developer scripts, including `upstream_sync.sh` |
| `thirdparty/` | Vendored third-party libraries from OpenToonz |

## Building

- Linux: [doc/oaa/BUILD.md](doc/oaa/BUILD.md)
- Windows: built by GitHub Actions (`.github/workflows/oaa-windows.yml`); local
  steps are in [doc/oaa/BUILD.md](doc/oaa/BUILD.md).

## License

OAA is released under **GPL-3.0-or-later** (see [LICENSE](LICENSE)), because it
embeds Blender. Code inherited from OpenToonz remains under its BSD 3-Clause
license, kept in [licenses/](licenses/). See [NOTICE](NOTICE) for details, and
[UPSTREAM.md](UPSTREAM.md) for how upstream changes are tracked.
