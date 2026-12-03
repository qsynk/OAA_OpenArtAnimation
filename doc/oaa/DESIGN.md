# OAA — Open Art Animation: AI-driven anime production engine (OpenToonz fork)

## Context

We are building **OAA**, a Windows-first desktop app. In it, AI agents produce production-quality, hand-drawn-looking 2D anime **entirely through code**, with no image or video generation models. It covers story, storyboard, animatic, layout, key animation and inbetweens, ink & paint, 3D backgrounds, compositing, editing and sound.

The base is **OpenToonz** (BSD-3, C++17/Qt5, upstream `7dc5546`, Dec 1 2026), modified and optimised for agent use. The target studio look is hand-drawn characters over 3D environments rendered to look hand-drawn, plus CG/VFX compositing (撮影, *satsuei*).

Agents connect through OAA's own **MCP server** and a **built-in multi-agent orchestrator**. Humans can step in at any stage, and can supply their own story, script, storyboard, animatic or voiceovers. Every action, by AI or human, is retained so a custom model can be trained later. The architecture must scale to **30+ minute** productions with consistent characters and continuity. Development demos stay **≤30 s**.

The repo `qsynk/OAA_OpenArtAnimation` is empty. All work happens on branch `claude/beautiful-darwin-jk6tqq`.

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
- **Tool groups** (all return structured JSON, plus PNGs where visual):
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
  - `data.*`: rate, annotate, export dataset.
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
- **State machine**: bible → script → boards → animatic → layout → key → inbetween → ink & paint → BG → lighting → comp → edit → sound → QC.
  - Each gate is either *auto* (the critic must pass) or *human approval*, set per stage in the UI.
  - The critic loop is render → review (vision on frames, contact sheets and flipbooks, plus structured checks) → revise, with a maximum iteration count before escalating to the human.
- **Context engineering**:
  - A per-task "context pack": role prompt, relevant knowledge docs, bible excerpts and shot state.
  - Prompt caching on stable prefixes, compaction, persistent memory in the DB, and cost and budget tracking.
- **System prompts** (`oaa/agents/prompts/`, versioned, with the version ID logged on every call):
  - A long master **OAA Production System Prompt**: the studio pipeline, rules (layers, on-model, review discipline) and how to use the tools.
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

---

## Roadmap (each phase ends with a demo and tests)

| Phase | Deliverables | Exit criteria |
|---|---|---|
| **0 Foundation & spikes** | Import, license, branding; Linux build plus CI; Windows CI artifact. Spikes: embedded Python + `import bpy` in the OAA process, a Cycles render in-process, Qt GL coexistence, headless init, a Claude Code connection to a stub MCP server. | OAA builds on Linux and Windows CI; a Python console in OAA imports bpy and renders a cube; Claude Code lists OAA tools. |
| **1 Core API + data lake** | `oaacore` commands (scene, xsheet, levels, strokes, palettes, keyframes, FX, camera, render) with AI undo blocks; pybind11 `_oaacore`; headless mode; event store, blobs, undo hook, stroke-input logging. | A scripted session builds a scene; a human undoes an AI edit; every action appears in `events.sqlite`; replay re-renders identical hashes. |
| **2 MCP + review tools** | Full MCP surface for the implemented tools; `review.*` (frames, contact sheets, flipbook, timesheet, spacing, layer audit). | Claude Code creates a shot, then inspects its frames one by one via MCP. |
| **3 Stroke engine + 2D templates** | `oaadraw` (weights, taper, wobble, boil, autoclose, fill); template DSL; style presets; pose-space inbetween. | Golden-image tests; a template face turns and blinks with hand-drawn line quality. |
| **4 Blender environments + compositing** | `oaa.blender` set builders, materials, lights, camera sync, pass rendering; `oaafx` toonShade, passEdges, painterly, diffusion and others; look presets. | A procedural street renders to passes and composites into a hand-painted-looking BG. |
| **5 Characters + lighting + layers** | CharacterSpec, proxy generator, Line Art extraction, template anchoring, shadow, highlight, rim and cast layers, strict layer schema. | One character walks and talks over the BG on 2s, with clean separate layers and a passing layer audit. |
| **6 Story → edit + audio** | Story chain, code-drawn boards, animatic, shots, editing; music DSL, SFX, VoiceProvider, Rhubarb lip sync. | A user-supplied or AI-written script becomes an animatic with sound. |
| **7 Orchestrator + knowledge** | Roles, state machine, gates, critic loop, context packs, bible memory, budgets; master and role system prompts; knowledge base. | A single prompt autonomously produces a ≤30 s multi-shot short. |
| **8 GUI, packaging, demo** | Panels, Windows installer, docs, dataset export. | **Demo**: a ≤30 s video with story, storyboard, animatic, several shots, a hand-drawn character over a toon BG, compositing, editing and sound, plus a complete dataset export. |
| **9 Long-form hardening** | Multi-episode bible, continuity tooling, parallel rendering, storage scale tests. | A 30+ min production runs end to end (your later test). |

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

## Risks and mitigations
- **In-process bpy**: one state per process, threading and GL-context conflicts, about 400 MB, locked to Python 3.13.
  - The Phase 0 spike validates it first.
  - Fallback if it is unstable: the same `oaa.blender` API runs in a child worker process with no API change. GPL applies either way.
- **EEVEE headless is limited.** The NPR look lives in our compositor, and CI uses Cycles CPU.
- **Drawing quality from LLMs.** Agents choose poses, timing and parameters; procedural systems produce the geometry, so agents never hand-place raw strokes for characters.
- **Scale.** A 30 min production is about 43k frames at 24 fps. Mitigations: holds and 2s/3s reuse, content-addressed dedupe, render cache, parallel processes.
- **Windows cannot be built in the cloud container.** Rely on GitHub Actions plus your manual testing.
- **Upstream drift.** Patch-based sync recorded in `UPSTREAM.md`.
- **Licensing.** GPL-3.0-or-later for the whole app, a third-party audit, soundfont and TTS licenses, and AI provider terms for training data.
