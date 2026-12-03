# OAA — Open Art Animation: AI-driven anime production engine (OpenToonz fork)

## Context

We are building **OAA**, a Windows-first desktop app. In it, AI agents produce production-quality, hand-drawn-looking 2D anime **entirely through code**, with no image or video generation models. It covers story, storyboard, animatic, layout, key animation and inbetweens, ink & paint, 3D backgrounds, compositing, editing and sound.

The base is **OpenToonz** (BSD-3, C++17/Qt5, upstream `7dc5546`, Dec 1 2026), modified and optimised for agent use. The target studio look is hand-drawn characters over 3D environments rendered to look hand-drawn, plus CG/VFX compositing (撮影, *satsuei*).

Agents connect through OAA's own **MCP server** and a **built-in multi-agent orchestrator**. Humans can step in at any stage, and can supply their own story, script, storyboard, animatic or voiceovers. Every action, by AI or human, is retained so a custom model can be trained later. The architecture must scale to **30+ minute** productions with consistent characters and continuity. Development demos stay **≤30 s**.

OAA supports both 2D and 3D: hand-drawn anime, toon-shaded CG, and full 3D, all from one description (§18.5). A 30-minute production must fit in about **400k–1M input tokens and 50–100k output tokens** (§18.6).

All work happens on branch `claude/beautiful-darwin-jk6tqq` of `qsynk/OAA_OpenArtAnimation`.

### Decisions
| Topic | Decision |
|---|---|
| Base | Fork OpenToonz and keep Qt5 (QtScript stays as legacy; Python becomes the main automation surface). |
| Characters | Hybrid: a **3D proxy** posed in Blender (perspective and turnarounds), with lines extracted and redrawn as hand-drawn strokes, plus **2D model-sheet templates** for face, eyes, mouth and hair cheats. 100% procedural. |
| Agents | MCP server (any client: Claude Code, Claude Desktop, …) **plus** a built-in orchestrator that calls the Claude API. |
| Blender | **Embedded in-process**: CPython is embedded in OAA and runs `import bpy` (Blender-as-a-Python-module). As a result, **OAA is licensed GPL-3.0-or-later**, with OpenToonz BSD notices kept. Get a legal review before any commercial plans. |
| Layers | Strict: every element is drawn on its own layer. Agents cannot merge or mix layers (see §9). |
| Lighting | Lights, cel shadows, highlights, rim light and cast shadows come from a single light rig per shot. |
| Voices | **Pluggable TTS, optional.** At kickoff the AI asks the user first: TTS provider, custom voiceovers, or none. |
| Music/SFX | Composed by code (notation DSL → MIDI → soundfont synth). SFX are synthesized procedurally, and user libraries can be imported. |

---

## 1. Architecture

```
┌──────────────────────────── OAA.exe (one process) ─────────────────────────────┐
│ Qt GUI: OpenToonz viewer/xsheet/timeline + OAA panels (AI Production, Bible,   │
│         Storyboard, Shots, Review, Data)                                         │
│ C++: toonzlib · stdfx · oaafx (anime FX) · oaacore (command API, stroke engine,  │
│      layer schema, edit hooks) ── pybind11 `_oaacore` ──┐                        │
│ Embedded CPython 3.13 ──────────────────────────────────┴──────────────────┐   │
│   oaa.mcp (Streamable HTTP 127.0.0.1) ◄────────── external MCP clients       │   │
│   oaa.orchestrator (Claude API; uses same tools as MCP clients)              │   │
│   oaa.blender (bpy on dedicated thread) · oaa.character · oaa.story          │   │
│   oaa.audio · oaa.review · oaa.datalake                                      │   │
└──────────────────────────────────────────────────────────────────────────────────┘
Project folder: scenes/*.tnz · levels/ · assets/sets/*.blend · passes/ · bible/ · oaa_data/{events.sqlite, blobs/}
```
- **Headless mode**: `OAA.exe --headless --serve` runs the same core with no GUI, for autonomous long runs and batch renders. It initialises the way `toonz/sources/tcomposer/tcomposer.cpp:694-799` does: TEnv, ToonzFolder, `initImageIo`, `Tiio::defineStd`, `initSoundIo`, `initStdFx`, `initColorFx`, `loadShaderInterfaces`. It uses an offscreen QPA for GL FX.
- **Threading**:
  - Python threads (MCP asyncio and orchestrator) call `_oaacore`, which marshals each call onto the Qt main thread with `QMetaObject::invokeMethod(..., Qt::BlockingQueuedConnection)` and releases the GIL while blocked.
  - All `bpy` calls run on a single dedicated "Blender thread" through a job queue, because Blender allows one bpy state per process.
- **External MCP clients and the internal orchestrator use the same tool layer**, so behaviour and logging are identical.

## 2. Repository layout (new parts)
```
toonz/sources/oaacore/        C++: command registry, stroke engine (oaadraw), layer schema, hooks
toonz/sources/include/oaa/    public headers
toonz/sources/oaapy/          pybind11 module `_oaacore` + embedded-Python host (startup, venv, GIL)
toonz/sources/oaafx/          new C++ compositing FX (stdfx-style registration)
toonz/sources/toonz/oaa_*.cpp GUI panels (TPanelFactory pattern in toonz/sources/toonz/tpanels.cpp)
stuff/library/shaders/oaa_*   GLSL shader FX (5-file format, see stuff/library/shaders/readme.txt)
oaa/                          Python package (runs embedded): mcp, orchestrator, agents/prompts,
                              knowledge/, blender/, character/, story/, audio/, review/, datalake/
tests/                        pytest + C++ (gtest) + golden-image tests
packaging/windows/            installer, embedded Python 3.13 + bpy wheel + Rhubarb + FFmpeg
.github/workflows/            oaa-linux.yml (build+tests), oaa-windows.yml (build+package)
UPSTREAM.md, tools/upstream_sync.sh, LICENSE (GPL-3.0-or-later), licenses/, NOTICE
```

## 3. Fork, license, build (Phase 0)
- **Import** OpenToonz `7dc5546` as a snapshot commit.
  - Record the upstream SHA in `UPSTREAM.md`. `tools/upstream_sync.sh` applies future upstream diffs as patches.
  - **Leave out the Git-LFS binaries** (`thirdparty/**/*.lib|*.dll`); this session cannot fetch them. Windows CI downloads the prebuilt third-party zip, as upstream's `.github/workflows/workflow_windows.yml` already does.
- **License**:
  - `LICENSE` becomes GPL-3.0-or-later.
  - Keep the OpenToonz BSD text in `licenses/` and `NOTICE`.
  - Audit third-party licenses (LZO GPL, libusb LGPL, Qt LGPL, bpy GPL, FluidSynth LGPL, soundfont licenses).
- **Branding**: change the app, organisation and exe names, title, icons and stuff-folder name. Keep C++ namespaces and class names unchanged so upstream merges stay easy.
- **Builds**:
  - **Linux** (dev and CI in the cloud container): Ubuntu packages from upstream `workflow_linux.yml`, then `cmake -G Ninja`.
  - **Windows** (CI): adapt `workflow_windows.yml` (VS2022 `-T v142`, Qt 5.15.2 WinTab, Boost 1.87, OpenCV, thirdparty zip). Add embedded Python 3.13, the bpy wheel, pybind11, the `oaa/` package, Rhubarb and FFmpeg, and produce a zip and an installer artifact.
- **CMake**: new targets `oaacore`, `oaafx`, `_oaacore`, and option `WITH_OAA_PYTHON=ON` to link embedded Python into the `toonz` target.

## 4. oaacore — command API and Python bindings
- **`oaa::CommandRegistry`**: named commands with JSON-schema params, executed on the GUI thread.
  - Every mutation runs inside a `TUndoScopedBlock` labelled **"AI: <command>"**, so humans can undo AI edits in the History panel. This also gives one uniform logging point.
  - After each command, the matching TApp handle signals are emitted (`TXsheetHandle::xsheetChanged`, `TSceneHandle::sceneChanged`, …) so the GUI updates live. The existing script `setCell` path does not do this.
- **Reuse, not rewrite**:

  | Area | Existing code |
  |---|---|
  | Scene and file I/O | `ToonzScene::load/save` (`toonzlib/toonzscene.cpp`), `IoCmd::saveScene` (`toonz/iocommand.cpp:1430`) |
  | Xsheet | `TXsheet::setCell/insertCells/removeCells` |
  | Stage objects | `tstageobjectcmd.h`, `TStageObject` channels and keyframes, `TDoubleKeyframe` types |
  | FX | `fxcommand.h`, `FxDag` |
  | Levels | `TXshSimpleLevel::setFrame/save`, `TLevelWriter` |
  | Vector drawing | `TVectorImage::addStroke/group/fill/selectFill`, `TPalette::Page::addStyle` (note: `TVectorImage::autoFill` is commented out upstream) |
  | Render one frame | `toonzlib/scriptbinding_renderer.cpp:46-124` with `buildSceneFx` (`toonzlib/scenefx.cpp`) |
  | Render a sequence | `MovieRenderer` |
  | Safe menu commands | `CommandManager::execute(MI_*)` (`toonzqt/menubarcommand.cpp:205`), non-modal commands only |
- **New coverage**: keyframes, FX, stage objects, camera, strokes, regions and palettes. The current QtScript bindings (`toonzlib/scriptbinding*.cpp`) cover none of these.
- **Python escape hatch**: a `run_python` tool runs code in a restricted namespace exposing `oaa.*` and `bpy`. The full source of every call is logged.

## 5. Data retention — the training lake (built in from day one)
- **Storage, per project, in `oaa_data/`**:
  - `events.sqlite` (WAL mode, append-only).
  - `blobs/sha256/..`: content-addressed and zstd-compressed (scenes, PLI/TLV frames, `.blend` files, renders, audio, prompts).
  - Nothing is ever auto-deleted. There is a storage dashboard and a per-project "exclude from training" flag.
- **Event record fields**:
  - ULID, timestamp, session.
  - Production, episode, scene and shot IDs.
  - Actor: `human:<user>`, `agent:<role>@<model>` or `system`.
  - Kind, payload JSON, parent event.
  - State-before and state-after hashes, blob refs.
  - App version and git SHA, seeds, prompt-version IDs.
- **What gets captured**:
  - Every MCP tool call and result, including returned images.
  - Every orchestrator LLM call in full: system prompt, messages, tools, response text, tool_use, thinking blocks when returned, usage, latency and model ID.
  - **Human GUI edits**:
    - Add an `undoAdded(TUndo*)` signal in `TUndoManager::add` (`common/tcore/tundo.cpp:326`). Record `getHistoryString`/`getHistoryType` plus a debounced snapshot of the scene and changed frames, so every human action becomes a before/after pair. Undo and redo are logged too.
    - Log raw **human drawing input**: x, y, pressure, tilt and time samples, plus the final fitted stroke. Hook points are `tnztools/toonzvectorbrushtool.cpp` and `toonzrasterbrushtool.cpp`. This is gold data for a future stroke model.
  - Renders (frame hashes), critic reviews, human ratings, approvals and rejections with reasons, and final exports.
  - Asset provenance: creator, the exact generating code, parent versions, license.
- **Exporters**:
  - JSONL agent trajectories.
  - Parquet tables.
  - WebDataset shards of image pairs: proxy lines → final strokes, and AI → human-corrected frames.
  - A dataset card.
- **Replay**: any logged state can be rebuilt and re-rendered deterministically (seeded).
- **Note**: check each AI provider's terms on training with its outputs. Human data and render data are unaffected.

## 6. MCP server and agent tools
- **Transport and auth**: Python `mcp` SDK, Streamable HTTP on `127.0.0.1:<port>`, bearer token in the project config, and an `oaa-mcp-stdio` shim for stdio-only clients.
- **Token rules** (§18.6): every tool returns compact JSON by default (about 200 tokens at most); images only on request, at an explicit size; `get_state` returns a digest. A `verbose` flag gives full detail when needed.
- **Tool groups** (all return structured JSON, plus PNGs where visual):
  - `production.*`: submit, validate and patch shot scripts (`.oas`, §18.3) a scene at a time; the main way agents work.
  - `catalog.*`: search presets (archetypes, actions, expressions, sets, light rigs, effects, looks) by name or tag; returns names and one-line descriptions.
  - `project.*`: open, create, save, and `get_state` (JSON summary of xsheet, layers, levels, camera, FX graph).
  - `bible.*`: characters, locations, props, style guide, continuity facts.
  - `story.*`: logline, synopsis, beat sheet, scene list, screenplay; import Fountain/text.
  - `board.*`: storyboard panels (shot size, angle, camera move, action, dialogue, duration, transition, drawing); import user boards.
  - `animatic.*`: build from boards, retime, attach scratch audio.
  - `shot.*`: create a shot with the standard layer schema, layout, camera.
  - `draw.*`: tagged strokes into the stroke engine; fills, regions, palettes, levels and frames; inbetween.
  - `char.*`: define a character (proxy spec and templates), pose keys, expressions, mouth shapes, generate drawings for a frame range, light layers.
  - `env3d.*`: set builders, sandboxed bpy code, materials and light presets, camera sync, render passes, "Open in Blender".
  - `anim.*`: keyframes on any parameter; exposure on 1s, 2s or 3s; spacing charts; camera moves (PAN, T.U./T.B., follow, shake).
  - `fx.*`: add, connect and configure FX; apply look presets.
  - `audio.*`: music DSL compose and render, SFX synth and import, dialogue (TTS provider or imported voiceover), lip sync.
  - `edit.*`: assemble sequences, transitions, titles, EDL.
  - `render.*`: preview frames, final MP4/PNG sequence, progress.
  - **`review.*`** (how agents see their work, frame by frame):
    - `get_frame`, `contact_sheet`, `flipbook` (GIF/MP4 preview), `onion_view`, `layer_solo`.
    - `timesheet` (xsheet as text), `spacing_chart`, `arcs_overlay`, `compare_versions`.
    - `model_sheet_check`, `layer_audit`.
  - `data.*`: rate, annotate, export dataset; `data.budget` (token usage against the production budget).
- **Resources**: the knowledge base, project bible and current shot state. **Prompts**: the role system prompts.

## 7. Hand-drawn stroke engine (`oaadraw`, C++ in oaacore, Python API)
- **Input**: clean polylines or Béziers with semantic tags (silhouette, inner/crease, detail, hair, face feature, shadow boundary, highlight boundary, effect), occlusion, z-order, part/region IDs, and a style profile.
- **Line quality**:
  - Fit into `TStroke` and `TThickPoint` (reuse `StrokeGenerator`, `include/toonz/strokegenerator.h`).
  - Pressure-to-width uses the human curve from `toonzvectorbrushtool.cpp:688`.
  - Weight rules: outer silhouette thick, inner lines thin, the shadow side heavier relative to the light direction, thickening at overlaps and T-junctions, taper in and out.
  - Human imperfection: low-frequency wobble, slight overshoot at ends and corners, long lines split into overlapping strokes.
  - **Seeded line boil**: each drawing gets new variation while the shape stays the same.
- **Ink & paint**:
  - Auto-close gaps (`TL2LAutocloser`), then `computeRegions`.
  - Fill regions with palette styles by region tag: skin, hair, cloth_n, eyes…
    - The engine knows each region's geometry, so it calls `TVectorImage::fill(interiorPoint, styleId)` once per tagged region.
    - `tnztools/autofill.h` (`autofillpli.cpp`) carries fills across consecutive drawings.
  - Output to **PLI vector levels**, which humans can edit afterwards.
  - Optional Toonz raster output via `addInkStroke` (`include/toonz/toonzimageutils.h:39`) for pencil-textured lines (MyPaint styles).
- **Inbetweens**: keys come from the same proxy and templates, so the correspondence is known. Interpolate in **pose space** and re-synthesize, which avoids fragile stroke matching. `TInbetween` (`include/tinbetween.h`) covers inbetweens between human-drawn keys.
- **Style presets**: TV-anime clean line, film thick-thin line, rough pencil for storyboards.

## 8. Characters (hybrid 3D proxy + 2D model sheet)
- **`CharacterSpec`** (versioned in the bible):
  - Proportions (heads tall).
  - **Procedural proxy mesh** built in Blender: lofted or capsule body parts on a standard humanoid armature, clothing shells with fold hints, hair-clump volumes. Each part is tagged through vertex groups or materials.
  - **Landmark empties** for eye corners, nose, chin, ears and hairline.
  - A palette (base, 1–2 hue-shifted shadow tones, highlight, time-of-day variants) and a voice profile.
- **2D model-sheet templates** (vector template DSL):
  - Eyes (open, half, closed, expressions), brows, nose, ears, hair silhouettes and strands.
  - **Mouths A–H and X**, matching Rhubarb's mouth shapes.
  - Defined per view (front, ¾ L/R, profile L/R, back, up/down tilt), interpolated by head yaw and pitch, and anchored to the projected landmarks. This keeps anime facial cheats while staying on-model.
- **Auto-generated model sheets** (turnaround and expression sheets) are stored as references for on-model critique.
- **Per-frame pipeline** (drawn frames only, on 2s or 3s):
  1. Armature pose.
  2. Evaluate the proxy in the shot camera.
  3. Extract lines with the **Line Art** modifier (bake and read GPv3 stroke points). Fallback: our own silhouette and crease extraction from the evaluated mesh with numpy.
  4. Merge with the anchored 2D templates.
  5. Run the stroke engine and write to the character layers.
- **Animation craft**: key poses → breakdowns → inbetweens. Agents write timing charts with ease in/out spacing.
  - Secondary motion (hair, cloth) uses spring bones on the proxy.
  - Smears and multiples come from templates.
  - Moving holds, blinks and lip flaps are generated automatically.

## 9. Strict layer schema (each shot's xsheet, top to bottom)
```
FX_screen        (flare, grain, para gradients, vignette)
FG_book          (3D foreground pass)
CHR_<name>/      sub-xsheet per character: highlight · shadow · rim · line · paint · fx (blush, sweat…)
CHR_<name>_cast  (cast shadow onto environment)
FX_mid           (particles, dust, speed lines, impact frames)
BG_3d/           sub-xsheet: color · light · shadow · ao · lines · sky
BG_paint         (painted overlays)
```
- Each column's role and owner are stored in its metadata.
- `draw.*`, `char.*` and `fx.*` require a `layer` argument and **reject** writes to the wrong layer type.
- Merging layers is not exposed.
- `review.layer_audit` runs at every stage gate.

## 10. 3D environments with embedded Blender
- Embedded CPython 3.13 (pinned to the bpy wheel's Python; verify the exact bpy version at implementation time) runs `import bpy` on the Blender thread.
- **`oaa.blender` API**:
  - Set builders: rooms, streets, facades, terrain, sky, scatter, procedural props.
  - Material presets: 2–3 tone toon, painted-texture, flat.
  - Light rigs, with time-of-day presets.
  - Shot camera sync: focal length, sensor, 3D moves.
  - Raw bpy through the sandbox.
- **Storage**: each set is a versioned `.blend` file in `assets/sets/`, saved together with the bpy source that generated it.
- **Rendering**:
  - Cycles CPU is deterministic and works headless on CI. EEVEE is used when a Windows GPU is available.
  - **Per-pass image sequences** via the File Output node: color, diffuse light, shadow, AO, normal, depth, object/material ID, sky mask, emission, and foreground collections. Each pass imports into its own `BG_3d` column as a raster level (OpenToonz reads EXR single-layer, so passes are written as separate sequences).
- **The hand-drawn BG look is built in OAA's compositor (§12)**, so the look does not depend on EEVEE availability.
- **Human editing**: "Open in Blender" launches the full Blender GUI on the `.blend` file. File changes are watched, re-imported and logged as new asset versions.

## 11. Lighting and shadows (one light rig per shot)
- The shot's light rig drives the environment render, character shading and compositing alike.
- **Character cel shadows**:
  1. Compute N·L on the proxy and threshold it into 1–2 tones.
  2. Clean the shadow shapes: smooth, remove slivers, apply design rules such as hair shadow on the forehead, under the chin and in cloth folds.
  3. Draw color-trace boundary strokes and fill them on the **shadow** layer.
- **Highlights**: hair bands, eye glints from templates, and specular threshold on the proxy, on the **highlight** layer.
- **Rim light** comes from proxy normals relative to back lights, on the **rim** layer.
- **Cast shadows**: the proxy is rendered as a shadow-catcher-only pass in the set, then posterized onto the `CHR_*_cast` layer. Contact shadows are included.
- **Compositing light**: scene ambient tint, diffusion, rays and flares.

## 12. Compositing (撮影) FX pack — `oaafx`
- **Reuse existing FX**: `GlowFx`, `Iwa_BloomFx`, `Iwa_GlareFx`, `RaylitFx`, `LightSpotFx`, the blur family, `Iwa_BokehFx`, `ParticlesFx`, gradients, tone curve, `DropShadowFx`, and the `sunflare` shader.
- **New C++ FX** (multi-port and multi-pass; registered with `FX_PLUGIN_IDENTIFIER`, `stuff/profiles/layouts/fxs/fxs.lst` and `stuff/config/current.txt`):
  - `toonShade`: light pass → N tones with designed shadow tint colors.
  - `passEdges`: depth, normal and ID → variable-width hand-like lines with wobble and seeded boil.
  - `painterly`: anisotropic Kuwahara plus paper and brush texture.
  - `animeDiffusion`.
  - `para` gradient overlays with blend modes.
  - `chromaticAberration`, `filmGrain`, `vignette`.
  - `speedLines` and `impactFrame` generators.
  - `cameraShake`.
  - `colorScript` (per-scene LUT).
  - `lineBoil`.
- Single-pass effects can be GLSL shader FX instead.
- **Look presets** are saved FX-graph templates, for example "TV anime day exterior" or "night interior".

## 13. Story → storyboard → animatic → shots → edit; long-form consistency
- **Hierarchy**: Production → Episode → Sequence → Scene → Shot. Everything is versioned in the DB, and each shot is a sub-xsheet.
- **Bible** (the single source of truth): characters, locations (3D sets with lighting and time variants), props, style guide (line style, color script), **continuity state per scene** (outfits, props held, injuries, time and weather), glossary.
- **Writing chain**: logline → synopsis → beat sheet → scene list → screenplay. Users may supply any stage, and the pipeline resumes from there.
- **Storyboards** are drawn by code, either in rough-pencil style from proxies or as 3D previs with line extraction. Users can import their own boards as reference panels.
- **The animatic** is assembled automatically from boards, with timing and scratch audio, then reviewed and approved.
- **Editing**: an episode scene is a sequence of shot child-levels with transitions. EDL export. Final render via `MovieRenderer`/tcomposer, with MP4 through the external ffmpeg.
- **Consistency at 30+ minutes**:
  - Agents get **scoped context** (episode, scene, shot) plus bible excerpts retrieved for the task.
  - A continuity-checker agent, on-model checks against model sheets, and palette-usage audits.
  - Automatic scene summaries feed later context.
  - The production state machine is resumable across sessions and days.
  - Shots render in parallel headless OAA processes (one bpy per process). toonzfarm or tcomposer can scale out later.

## 14. Audio
- **Kickoff question**: the orchestrator first asks the user which voice source to use: TTS provider, custom voiceovers, or none.
- **Voices**: a `VoiceProvider` interface. TTS is optional (a local engine or a cloud API). Imported voiceovers are always supported.
- **Lip sync**: **Rhubarb**, which OpenToonz already runs via `QProcess` in `toonz/autolipsyncpopup.cpp`, maps audio to mouths A–H and X, which map to the model-sheet mouth templates.
- **Music by code**: a notation DSL (melody, chords, instruments, tempo) → MIDI → FluidSynth with a bundled GM soundfont (license checked).
- **SFX**: procedural numpy synth (whooshes, impacts, ambience) plus an importable library.
- **Mixing**: `TXshSoundColumn`, with the final mix through ffmpeg.

## 15. Orchestrator, system prompts and knowledge base
- **Runtime**: Python with the Anthropic SDK. The model is configurable per role (for example Opus for director and critic, Sonnet or Haiku for bulk work). Load the `claude-api` skill at implementation time for current model IDs and features.
- **Credentials**: the API key comes from the user's settings and is never logged.
- **Roles**: Showrunner/Director, Writer, Storyboard, Layout/Cinematographer, Character Designer, Key Animator, Inbetweener/Timing, Color Designer, BG/3D Set, Lighting, Compositor, Editor, Composer/Sound, Continuity Supervisor, QA Critic.
  - **Under the token budget (§18.6), most roles are deterministic engine stages**, not LLM calls: inbetween, color, lighting, compositing, editing, mixing, continuity tracking and automated QC.
  - LLM calls are used for judgment only: Director (kickoff, bible), Writer (story, then shot scripts a scene at a time), Composer (themes and cues), and Critic (escalated QC failures).
- **State machine**: bible → script → boards → animatic → layout → key → inbetween → ink & paint → BG → lighting → comp → edit → sound → QC.
  - Each gate is either *auto* (the critic must pass) or *human approval*, set per stage in the UI.
  - The critic loop is render → review (vision on frames, contact sheets and flipbooks, plus structured checks) → revise, with a maximum iteration count before escalating to the human.
- **Context engineering**:
  - A per-task "context pack": role prompt, relevant knowledge docs, bible excerpts and shot state.
  - Prompt caching on stable prefixes, compaction, persistent memory in the DB, and cost and budget tracking.
  - Context packs follow the token budget in §18.6: a ~9k cached prefix plus a ~2–3k scoped pack per call, and no growing chat history.
- **System prompts** (`oaa/agents/prompts/`, versioned, with the version ID logged on every call):
  - A long master **OAA Production System Prompt**: the studio pipeline, rules (layers, on-model, review discipline) and how to use the tools. Calls carry a short digest of it; the full text is an MCP prompt for clients that want it.
  - One prompt per role.
  - All exposed as MCP prompts.
- **Knowledge base** (`oaa/knowledge/*.md`, exposed as MCP resources):
  - The 12 principles of animation, each mapped to concrete tool usage.
  - Drawing fundamentals: construction, gesture, line of action, perspective, proportion, silhouette, line weight, anatomy, hands and faces.
  - The anime pipeline and its terms: 絵コンテ, レイアウト, 原画, 第二原画, 動画, 仕上げ, 背景, 撮影, 編集, ダビング.
  - Timing: xsheets, 1s/2s/3s, limited animation, holds, lip flaps, blinks, hair and cloth, smears, impact frames.
  - Sakuga effects: fire, water, smoke, explosions, debris, lightning.
  - Cinematography and staging: shot sizes, the 180° rule, screen direction, camera moves, composition.
  - Acting.
  - Color and lighting: color scripts, anime shadow colors.
  - Compositing look-dev, editing grammar and sound.
  - Review checklists for each stage.

## 16. GUI (new dockable panels, TPanelFactory in `toonz/tpanels.cpp`)
- **AI Production**: chat with the Director, stage board, approvals, live agent activity, pause, stop and budget.
- **Bible**: characters, locations, continuity. **Storyboard**: script, panel grid, timing. **Shots**: status per shot and stage.
- **Review**: critic notes pinned to frames, plus rating buttons that feed the data lake. **Data**: dataset size, export, exclude flags.
- AI edits appear in the History panel as "AI: …" and can be undone by the human.

## 17. OpenToonz optimisations for agent workloads
- Profile and optimise scene load, region computation (upstream just made it 50× faster; extend that to autoclose and fill), vector render with many columns, and preview render.
- Add a **content-hash render cache** for previews and passes, so unchanged layers and frames are never re-rendered.
- Batch command execution (one GUI notification per batch), and parallel headless shot renders.

## 18. Dual 2D/3D production on a fixed token budget

The user's target: a **30-minute** production that looks production-level, made with about **400k–1M tokens of context and 50–100k output tokens** in total, while the data lake keeps everything for training. This section shows how OAA meets that, using what two code-only films got right.

### 18.1 Lessons from two code-only films

Both films were written entirely in code by a Claude model, with no image or video generation models. Token counts were measured with a public BPE tokenizer (o200k) as a proxy for Claude's.

| | keep-warm (3D) | don-film (2D) |
|---|---|---|
| Film | 21 s; stylised-photoreal 3D penguin (Blender Cycles, groomed fur) | 106 s, 44 shots; cel/gouache 2.5D, 1080p24 |
| Code written | ~4.8k lines, ~102k tokens | ~28.9k lines, ~1.38M tokens; shot files alone ~8.5k lines (~190 per shot), ~474k tokens |
| Tokens per film-second | ~4,900 | ~13,000 overall; ~4,500 for the shot files alone |
| What made it look good | named-channel keys with monotone-spline interpolation (no overshoot) over a fixed control vocabulary (~55 channels); the character built once as an asset (SDF modelling, groomed fur); a secondary-motion library (`spring`, `pulse`, `drift`, `walk`, `aim_eyes`); QC metrics (penetration, foot slide, jerk, fireflies, flicker); finishing (bloom, vignette, AgX, grain, motion-compensated temporal stabiliser); a time-budgeted, resumable renderer with a per-shot cost model; audio cues taken from frame numbers | a front-view head projected to any yaw, pitch and roll; expressions as named parameter dicts; lighting palettes per context; animation on twos; one `EVENTS` list per shot read by both picture and audio; one-line anime grammar (impact frame, smear, shake, speed and focus lines, zoom blur); a finishing pass (bloom, halation, chromatic aberration, film weave, grain, tone curve, dither); QA with contact sheets and frame strips |
| What does not scale | about 230 lines of code per film-second; 20 s took 2 h 37 min to render | imperative shot code; manual cache invalidation |

At these rates a 30-minute film would need about **8–9M output tokens**, roughly 100× the budget. The engines were not the problem. The problem was that each film re-wrote its craft (poses, timing, staging, effects) as new code, shot by shot.

### 18.2 The rule: the engine is amortised, productions are declarative

- **The engine library** is written once by OAA's developers, versioned, and tested. It is not counted against any production. It includes:
  - character archetypes and the rig control vocabulary;
  - actions, expressions, the motion library and the staging solver;
  - set builders, light rigs and palettes;
  - anime grammar effects, finishing looks and QC.
- **Per production, agents write only decisions**: the bible, a short story outline, and one compact shot script per scene (`.oas`, §18.3). The engine expands these deterministically, with seeds.
- **Craft knowledge lives in code, not in prompts.** Animation principles, cinematography rules and anime timing are built into the presets as defaults:
  - principles: anticipation, follow-through, arcs, ease, moving holds;
  - cinematography: the 180° line, headroom, lead room, eyelines;
  - timing: twos, holds, blink rules.

  The knowledge base (§15) stays available as MCP resources for the rare cases that need it. The system prompt carries only a short digest.
- **Escape hatch**: a shot may call custom code. Code used more than once must be registered as a named preset with parameters. It is then a one-time cost, and each later use costs 2–5 tokens. Custom code is capped per production, for example at most 5% of shots, and counts against the budget.

### 18.3 The shot script (`.oas`)

The ≤30 s development demo, as an agent writes it (`doc/oaa/examples/rooftop_demo.oas`):

```
production "Last Day" look:anime2d fps:24 res:1920x1080 grade:tv.warm line:tv.clean

char kai base:teen.m h:7.2 hair:spiky.short#2b2f3a eyes:#4a6fa5 outfit:gakuran voice:v1
char rin base:teen.f h:6.9 hair:long.straight#5a3a2a eyes:#7a4a2a outfit:sailor voice:v2
prop letter base:envelope.small col:#f3ead8
set roof build:rooftop.school fence:chainlink props:water_tank,bench,door.metal
music m1 mood:bittersweet key:Dm bpm:84 inst:piano,strings motif:"D4 F4 A4 G4|F4 E4 D4"

scene 1 @roof tod:dusk wind:.3 music:m1
s1 4s WS eye cam:pan.r.slow | kai: stand.fence look:far ex:pensive | fx:petals.light
s2 3s MS low.3q | kai: lean.fence ex:sigh "So this is the last day."
s3 2.5s OS kai>rin | rin: enter.l walk.stop ex:smile.soft | sfx:door.metal@0
s4 3s CU kai | kai: turn:rin ex:surprised>soft hold:12f
s5 4s 2S eye | rin: offer:letter "You forgot this." | kai: look:letter
s6 1.5s ECU kai.eyes | kai: ex:tear.well | grammar:focuslines.soft
s7 5s WS high cam:crane.out | kai,rin: stand.fence | music:swell@1s | fade:out@4s
```

**Measured:** the seven shot lines (23 s of film) are about 220 tokens, about **10 tokens per film-second**. The bible lines are about 180 tokens and are written once per production. The budget below adds 30% for tokenizer differences.

**Grammar (summary)**

- One line per shot: `<id> <duration> <size> [<angle>] [<subject>] [cam:<move>] | <who>: <items> | <effects>`.
  - Shot sizes: `ECU CU MCU MS MLS LS WS EWS OS 2S`.
  - Angles: `eye low high dutch`, each with `.3q` and `.prof` variants.
  - Times: `@1s` or `@12f`, relative to the start of the shot.
- Character items:
  - actions with parameters (`turn:rin`, `offer:letter`);
  - `look:<target>`;
  - expressions: `ex:<name>`; `ex:a>b` blends from a to b across the shot; `ex:a*.6+b*.4` mixes two.
  - `hold:<time>`;
  - dialogue in quotes.
- Dialogue is written **once**, inline. With a user-supplied screenplay, `"@L118"` refers to its line 118, so nothing is retyped. The screenplay and storyboard views are *rendered* from the shot scripts, not written separately.
- Raw keys are available when needed: `key:head.yaw 0:0 12:-30`. Interpolation is monotone cubic, so there is no overshoot unless a preset adds it on purpose.
- `look:<anime2d|cgx|film3d>` is set per production and can be overridden per shot (§18.5).
- The validator gives short, fixable errors, for example `s4: unknown expression 'surpised' (did you mean 'surprised'?)`. A failed line costs a few tokens to fix, not a rewrite.

### 18.4 What the engine expands from one shot line

| Shot-line element | Engine work (zero tokens) |
|---|---|
| `kai: turn:rin` | The eyeline solver splits the turn between head and eyes, with the eyes leading by 2–4 frames. Adds anticipation, overlap on hair and clothes (springs), a settle, and a blink on the turn. |
| `"So this is the last day."` | Voice comes from the TTS provider or the user's voiceover. Rhubarb drives the mouth shapes. Breathing and head accents follow stressed syllables. If the line does not fit the shot, it is flagged. |
| No action given | A moving hold: breath (`pulse`), `drift`, seeded stochastic blinks and eye saccades. A hold never goes dead. |
| `rin: enter.l walk.stop` | A parametric walk cycle with planted feet (no foot slide), and a stop with a settle. |
| `MS low.3q`, `OS kai>rin` | The layout solver places the camera and picks the lens. It applies rule-of-thirds framing, headroom and lead room. It takes the 180° line from the scene's first wide shot and frames over-the-shoulder shots. |
| `@roof tod:dusk` | A light-rig preset drives the BG passes; the character shadow, highlight and rim layers; cast shadows; the dusk palette set (don-film's lighting palettes); and the grade. |
| `fx:` `grammar:` `sfx:` `music:` | Layered presets on the right layers (§9): `FX_mid` and `FX_screen` for picture effects, sound columns for audio. |
| Timing | Each shot compiles to one **event timeline**: dialogue, action beats, SFX and music hits. Picture and sound both read it (don-film's `EVENTS`), so footsteps, door slams and camera shakes stay in sync without being written. |
| Exposure | Twos by default. Ones automatically for fast moves and camera moves. Threes for slow holds. |

### 18.5 Dual 2D/3D: one description, three looks

| `look` | Characters | Environments | Use |
|---|---|---|---|
| `anime2d` (default) | The 3D proxy is posed. Its lines are extracted and redrawn by the stroke engine together with the 2D templates. Cel shadow, highlight and rim layers (§7–§11). | Blender sets rendered to passes, made painterly or toon in OAA's compositor | The TV and film anime look |
| `cgx` | The same rig rendered in 3D with toon shading. Line Art goes through the same stroke engine, so lines match the 2D shots. | Same as `anime2d` | Crowds, vehicles, mecha, complex camera moves (the studio CG-cut style) |
| `film3d` | A hero mesh: SDF-modelled (smooth unions, then remesh and subdivision), with a hair and fur groom and stylised PBR materials | PBR sets with volumetrics, depth of field and AgX | Full 3D films in the keep-warm style |

- All three looks share the CharacterSpec, the control vocabulary, actions, expressions, cameras, light rigs and the shot script. Switching a shot's look costs about 2 tokens. A production can mix looks, for example 2D acting with `cgx` crowd shots.
- One CharacterSpec parameter set produces three levels of detail:
  - the proxy, for `anime2d` lines and lighting;
  - a toon mesh, for `cgx`;
  - a hero mesh, for `film3d`.

  Model sheets and turnarounds are rendered from it once.
- **The control vocabulary** has about 60 standard humanoid channels:
  - root, spine and neck;
  - head yaw, pitch and roll;
  - eye aim, lids and brows;
  - mouth viseme, smile, open, and the jaw;
  - IK targets for arms and legs, and named hand poses.

  Each archetype adds its own extras (tail, ears, wings, hair springs). Actions and expressions are presets over these channels, so they work in every look.
- **Finishing per look**:
  - `anime2d` and `cgx` get 撮影 (*satsuei*) compositing: diffusion, bloom, para, halation, chromatic aberration, grain, weave and the tone curve.
  - `film3d` gets AgX, bloom, vignette, grain, and a motion-compensated temporal stabiliser for render noise.

### 18.6 Token budget for a 30-minute production

The targets are **≤ 100k output tokens** (nominal about 70k) and **≤ 1M total input tokens** (nominal about 800k). The following design choices make that possible:

1. **Few, large LLM calls.** An agent writes a whole scene per call (8–15 shots), not one shot per call. Most §15 roles become deterministic engine stages: inbetween, color, lighting, comp, edit and mix. LLM judgment is used only for kickoff, the bible, the story, shot scripts, music cues, and escalated problems.
2. **A small cached prefix** (~9k tokens), identical on every call: the system-prompt digest, the `.oas` reference, the preset catalog index (names only), and 4–6 orchestrator tools. Prompt caching keeps it cheap.
3. **Scoped context packs** (~2–3k tokens) instead of chat history:
   - a bible digest (one line per entity);
   - the synopsis;
   - this scene's outline and its neighbours;
   - the previous scene's last shot;
   - the **continuity state computed by the engine** (who holds what, outfits, injuries, time). Consistency across 30 minutes comes from the bible and this state, not from a long context window. No single call needs more than ~20k tokens.
4. **Dialogue is written once**, inline in the shot script (§18.3).
5. **Zero-token QC first** (§18.7). Only failures reach an agent, as a ~100-token text report. A contact-sheet image is sent only when text is not enough, and these are capped per production.
6. **Revisions are patches.** The agent sends only the changed shot lines, never a rewrite.
7. **Tool results are terse.** Every MCP tool returns compact JSON by default: IDs, hashes and counts, at most ~200 tokens. Images are returned only on request, at an explicit small size, and `get_state` returns a digest. External MCP clients such as Claude Code get the same efficiency.
8. **Thinking counts as output.** The orchestrator sets thinking effort per call. It is low for scene writing, because the presets carry the craft, and higher only for story structure and hard reviews.

Nominal budget, assuming 30 min ≈ 40 scenes ≈ 400 shots:

| Stage | LLM calls | Input, including the cached prefix | Output |
|---|---|---|---|
| Kickoff (audio choice first, §14) and bible | 3 | 35k | 5k |
| Story: logline, synopsis, beat sheet, scene list | 3 | 35k | 6k |
| Shot scripts, one call per scene, with dialogue | 40 | 440k (11k each) | 35k (~20 per film-second) |
| Music themes and cue sheet | 2 | 25k | 3k |
| QC fixes from text reports, batched per scene | ~15 | 150k | 4k |
| Vision spot checks, one contact sheet each | ≤ 8 | 100k | 2k |
| Thinking reserve | | | 15k |
| **Total** | **~70** | **~785k** | **~70k** |

- That is about **40 output tokens per film-second all-in**, against about 4,500–4,900 for the two reference films.
- **Lean mode** (a user-supplied script and boards, fewer spot checks) is about 400k input and 45k output.
- Most input is cache reads of the shared prefix.

### 18.7 Zero-token quality control (runs on every shot)

The checks combine both reference films' metrics with anime-specific ones:

- **Motion**: foot slide; penetration of the proxy against the set and against other characters; jerk spikes on control channels; pops across cuts.
- **Image**: flicker in static regions, fireflies (3D), line-boil amplitude outside bounds, banding.
- **Model**: on-model checks (landmark ratios against the model sheet), a palette-usage audit, and the layer audit (§9).
- **Staging**: subjects inside the safe area, headroom, the 180° line and screen direction, and eyeline match across cuts.
- **Continuity**: props, outfits and injuries against the engine's continuity state.
- **Timing and audio**: dialogue fits the shot, lip-sync offset, loudness (LUFS) and clipping.

Each shot gets a score and a compact text report. The Review panel shows the same data to humans, with contact sheets and frame strips (don-film's QA tools) generated on demand.

### 18.8 Rendering at scale

- **Content-hash caching.** A shot's key is a hash of:
  - its shot line;
  - the versions of the bible entries and presets it references;
  - the engine version and the seed.

  Each layer is cached separately. For example, BG passes are reused by every shot with the same set, time of day and camera. Editing one shot line re-renders only that shot's changed layers, which replaces don-film's manual cache invalidation.
- **Reuse.** Drawings on twos and holds are rendered once. 30 minutes at 24 fps is about 43k frames, but there are far fewer unique drawings.
- **Quality tiers.** `preview` is half resolution, flat lighting, EEVEE or no 3D BG, and no finishing, for review. `final` is for delivery.
- **A time-budgeted, resumable scheduler** with a per-shot cost model (from keep-warm). It estimates each shot's cost, picks samples and tier to meet a wall-clock budget, renders in parallel headless processes, and resumes after an interruption.

### 18.9 Training data from the compact pipeline

For every shot, the data lake (§5) keeps:

- the shot line and every revision, with who made it and why;
- the compiled control curves and drawings (as blobs);
- QC metrics and render hashes;
- human edits, linked back to the shot line that produced the frame;
- the token ledger.

This yields aligned pairs: (story context → shot script), (shot script → engine output), and (engine output → human correction). Shot scripts are short and structured, so they are an efficient target for a custom model. A model trained on this data only has to learn to write shot scripts; the engine does the rest.

**Token ledger.**
- The `llm_usage` table records, for each call: role, stage, scene, model, input, cached input, output and thinking tokens, and latency.
- Each production has a `budget` with caps per stage. The orchestrator warns at 80%, never overruns silently, and asks the human before exceeding a cap.
- MCP exposes `data.budget`. Tool results can report their own size, so external clients can track usage too.

---

## Roadmap (each phase ends with a demo and tests)

| Phase | Deliverables | Exit criteria |
|---|---|---|
| **0 Foundation & spikes** | Import, license, branding; Linux build plus CI; Windows CI artifact. Spikes: embedded Python + `import bpy` in the OAA process, a Cycles render in-process, Qt GL coexistence, headless init, a Claude Code connection to a stub MCP server. | OAA builds on Linux and Windows CI; a Python console in OAA imports bpy and renders a cube; Claude Code lists OAA tools. |
| **1 Core API + data lake** | `oaacore` commands (scene, xsheet, levels, strokes, palettes, keyframes, FX, camera, render) with AI undo blocks; pybind11 `_oaacore`; headless mode; event store, blobs, undo hook, stroke-input logging; token ledger tables. | A scripted session builds a scene; a human undoes an AI edit; every action appears in `events.sqlite`; replay re-renders identical hashes. |
| **2 MCP + review tools + shot script** | Full MCP surface for the implemented tools, with the terse-result rules; `review.*` (frames, contact sheets, flipbook, timesheet, spacing, layer audit); `.oas` parser, validator and compiler skeleton (timing, camera, event timeline, layer schema); `catalog.*`. | Claude Code creates a shot, then inspects its frames one by one via MCP. |
| **3 Stroke engine + 2D templates** | `oaadraw` (weights, taper, wobble, boil, autoclose, fill); template DSL; style presets; pose-space inbetween; anime grammar effects (impact, smear, speed and focus lines). | Golden-image tests; a template face turns and blinks with hand-drawn line quality. |
| **4 Blender environments + compositing** | `oaa.blender` set builders, materials, light-rig and time-of-day presets, camera sync, pass rendering; `oaafx` toonShade, passEdges, painterly, diffusion and others; finishing looks; content-hash layer cache. | A procedural street renders to passes and composites into a hand-painted-looking BG. |
| **5 Characters + lighting + layers** | CharacterSpec and archetypes with the ~60-channel control vocabulary; proxy generator (SDF); Line Art extraction; template anchoring; actions, expressions and the motion library (spring, pulse, drift, walk, aim, blink); layout solver; shadow, highlight, rim and cast layers; strict layer schema; the `cgx` look; zero-token QC metrics. | One character walks and talks over the BG on 2s, with clean separate layers and a passing layer audit. |
| **6 Story → edit + audio** | Story chain, code-drawn boards, animatic, shots, editing; music DSL, SFX, VoiceProvider, Rhubarb lip sync. | A user-supplied or AI-written script becomes an animatic with sound. |
| **7 Orchestrator + knowledge** | Roles, state machine, gates, critic loop, context packs, bible memory, token budgets (§18.6); master and role system prompts; knowledge base. | A single prompt autonomously produces a ≤30 s multi-shot short. |
| **8 GUI, packaging, demo** | Panels, Windows installer, docs, dataset export; the `film3d` look (hero mesh, groom, PBR look-dev, temporal stabiliser); time-budgeted render scheduler. | **Demo**: a ≤30 s video with story, storyboard, animatic, several shots, a hand-drawn character over a toon BG, compositing, editing and sound, plus a complete dataset export and a token report. The same shot script also renders as `film3d`. |
| **9 Long-form hardening** | Multi-episode bible, continuity tooling, parallel rendering, storage scale tests. | A 30+ min production runs end to end within ≤ 1M input and ≤ 100k output tokens (your later test). |

## Working agreement (development process)
- **Subagents**: exploration and analysis use Haiku. Code is written by me (the main session) or a Sonnet subagent.
- **Pace**: implementation starts with **Phase 0**. Each phase is committed and pushed to `claude/beautiful-darwin-jk6tqq`, and I pause for your review before the next phase.
- **No pull requests** unless you ask for one.

## Verification
- **Unit**:
  - pytest for `oaa/`.
  - gtest for `oaacore`: command semantics, undo and redo, layer-schema rejection.
- **Golden images**: deterministic seeded renders of stroke-engine output, FX and passes, compared with perceptual-diff tolerance.
- **Integration (Linux CI)**: a scripted MCP client runs a headless mini-production at low resolution on Cycles CPU, then asserts:
  - layers exist and pass the audit;
  - frames render;
  - every tool call has an event;
  - a simulated human undo is logged;
  - replay reproduces the hashes.
- **Windows**: CI builds and packages, and a headless smoke render of a 2 s shot runs on the Windows runner. You test the GUI, EEVEE and the installer manually on your machine.
- **Demo acceptance**: the Phase 8 criteria, a layer-audit pass, and a dataset export that validates against its schema.
- **Token budget**: a CI test parses the example shot scripts and checks tokens per film-second; the demo's ledger must stay within its share of the §18.6 budget.

## Risks and mitigations
- **In-process bpy**: one state per process, threading and GL-context conflicts, about 400 MB, locked to Python 3.13.
  - The Phase 0 spike validated it on Linux, in both `oaa-headless` and the GUI. One clash was found and fixed: bpy's newer oneTBB versus the system copy loaded by OpenCV (see `doc/oaa/BUILD.md`).
  - Fallback if it is unstable: the same `oaa.blender` API runs in a child worker process with no API change. GPL applies either way.
- **EEVEE headless is limited.** The NPR look lives in our compositor, and CI uses Cycles CPU.
- **Drawing quality from LLMs.** Agents choose poses, timing and parameters; procedural systems produce the geometry, so agents never hand-place raw strokes for characters.
- **Scale.** A 30 min production is about 43k frames at 24 fps. Mitigations: holds and 2s/3s reuse, content-addressed dedupe, render cache, parallel processes.
- **Output quality depends on the preset library.** Agents choose; the library performs. Mitigations: presets are designed with the animation principles built in, golden-image tests, human review of new presets, and the custom-code escape hatch (§18.2) for what the library lacks.
- **Token overrun.** Mitigations: the ledger and per-stage caps (§18.9), terse tools, patches instead of rewrites, and a human prompt before any cap is exceeded.
- **Windows cannot be built in the cloud container.** Rely on GitHub Actions plus your manual testing.
- **Upstream drift.** Patch-based sync recorded in `UPSTREAM.md`.
- **Licensing.** GPL-3.0-or-later for the whole app, a third-party audit, soundfont and TTS licenses, and AI provider terms for training data.
