# Building and running OAA

OAA builds like OpenToonz, plus an optional embedded Python runtime
(`-DWITH_OAA_PYTHON=ON`). That runtime provides the MCP server, the agent tools
and Blender (`bpy`). The authoritative build steps are the CI workflows:
`.github/workflows/oaa-linux.yml` and `.github/workflows/oaa-windows.yml`.

## Requirements

- Everything OpenToonz needs (Qt 5.15, Boost, OpenCV, …). See the workflows.
- **Python 3.13** with development files (headers and shared library). Python
  3.13 is required because the Blender module `bpy` 5.3 is built for it.
- The Python packages in `requirements-dev.txt`: `bpy`, `mcp`, `pybind11`,
  `numpy`, `pytest` and `httpx`.

## Linux (Ubuntu 24.04)

```bash
# 1. System packages: copy the apt-get line from .github/workflows/oaa-linux.yml.

# 2. Python environment (Python 3.13 with its shared library)
python3.13 -m venv ~/oaa-venv
~/oaa-venv/bin/pip install -r requirements-dev.txt

# 3. Bundled libtiff
(cd thirdparty/tiff-4.0.3 && CFLAGS=-fPIC CXXFLAGS=-fPIC ./configure --disable-jbig && make -j"$(nproc)")

# 4. Configure and build
mkdir -p toonz/build && cd toonz/build
cmake ../sources -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DWITH_TRANSLATION=OFF \
  -DWITH_OAA_PYTHON=ON \
  -DPython_EXECUTABLE="$(command -v python3.13)" \
  -Dpybind11_DIR="$(~/oaa-venv/bin/python -m pybind11 --cmakedir)"
ninja
```

The executables are written to `toonz/build/bin/`:

| Executable | Purpose |
|---|---|
| `OpenToonz` | The OAA GUI (the executable has not been renamed yet) |
| `oaa-headless` | Engine plus Python runtime without a GUI: self-test, MCP server, scripts |
| `tcomposer`, `tcleanup`, `tconverter` | OpenToonz command-line tools |

### Running from the build tree

Point the embedded interpreter at the venv's packages:

```bash
export OAA_PYTHONPATH=~/oaa-venv/lib/python3.13/site-packages
cd <repo root>

# Self-test: engine, embedded Python, Blender render and Line Art, MCP server
toonz/build/bin/oaa-headless --stuff-dir stuff --selftest

# GUI: the OAA menu has "OAA Self-Test"
toonz/build/bin/OpenToonz
```

`oaa-headless` finds the source tree's `stuff/` folder on its own, so
`--stuff-dir` is optional there. It also accepts `-m MODULE`, `-c CODE` or a
script path, like `python`.

## Windows

GitHub Actions builds Windows (`oaa-windows.yml`) and uploads a ready-to-run,
portable folder named `OAA-Windows-<commit>`. The folder contains:

- `OpenToonz.exe` (the GUI) and `oaa-headless.exe`.
- `python\`: the official embeddable Python 3.13, plus `python313.dll` next to
  the executables.
- `oaa-python\site-packages\`: `bpy`, `mcp`, `numpy` and the other runtime packages.
- `oaa-python\oaa\`: the OAA Python package.
- `portablestuff\`: settings, shaders, brushes and the other runtime data.

To build locally, follow the workflow's steps in order: Visual Studio 2022 with
the v142 toolset, the WinTab Qt 5.15.2 build, Boost 1.87, OpenCV 4.13, the
prebuilt third-party zip, and Python 3.13 with `requirements-dev.txt`.

## The MCP server

```bash
export OAA_MCP_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
toonz/build/bin/oaa-headless --serve-mcp            # http://127.0.0.1:8765/mcp

# In another terminal: connect Claude Code
claude mcp add --transport http oaa http://127.0.0.1:8765/mcp \
  --header "Authorization: Bearer $OAA_MCP_TOKEN"
```

`--serve-mcp --stdio` serves over stdio instead, for clients that launch local
servers. The server only listens on `127.0.0.1`, and every HTTP request must
carry the bearer token.

## Tests

```bash
~/oaa-venv/bin/python -m pytest tests/python -q
```
