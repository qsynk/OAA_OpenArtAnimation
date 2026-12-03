# Upstream tracking

OAA is a fork of [OpenToonz](https://github.com/opentoonz/opentoonz).

| Field | Value |
|---|---|
| Upstream repository | https://github.com/opentoonz/opentoonz |
| Upstream branch | `master` |
| Imported commit | `7dc554613a3a2254128cc854c61d0db152143743` (2026-12-01, "Speed up vector region computation (50x)") |
| Import method | Snapshot of the tracked files (no upstream history) |

## What was left out of the snapshot

Git-LFS-tracked prebuilt Windows binaries (`thirdparty/**/*.lib`, `thirdparty/**/*.dll`)
were not imported. Windows CI downloads prebuilt third-party libraries instead
(see `.github/workflows/oaa-windows.yml`), as upstream CI already does.

## Pulling in upstream changes

Upstream fixes are brought in as patches, so OAA's own history stays linear:

```bash
tools/upstream_sync.sh <new-upstream-commit>   # default: upstream master
```

The script diffs the recorded imported commit against the new one, applies the
patch with a three-way merge, and prints the files that conflict. After
resolving conflicts, update the "Imported commit" row above in the same commit.

## Rules that keep merges easy

- Do not rename OpenToonz C++ namespaces, classes or files.
- Put new OAA code in new files and folders (`toonz/sources/oaa*`, `oaa/`).
- Keep edits to upstream files small, and mark them with an `// OAA:` comment.
