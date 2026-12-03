#!/usr/bin/env bash
# Apply upstream OpenToonz changes to OAA as a patch.
#
# Usage: tools/upstream_sync.sh [new-upstream-ref]   (default: master)
#
# Reads the imported upstream commit from UPSTREAM.md, fetches upstream into a
# temporary clone, builds a patch from the imported commit to the new ref and
# applies it with --3way. LFS-tracked binaries are excluded, as in the import.
set -euo pipefail

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

new_ref="${1:-master}"
old_sha="$(grep -oE '[0-9a-f]{40}' UPSTREAM.md | head -n1)"
if [[ -z "$old_sha" ]]; then
  echo "error: could not find the imported upstream commit in UPSTREAM.md" >&2
  exit 1
fi

if [[ -n "$(git status --porcelain)" ]]; then
  echo "error: working tree is not clean; commit or stash first" >&2
  exit 1
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "Fetching upstream OpenToonz..."
GIT_LFS_SKIP_SMUDGE=1 git clone --quiet --filter=blob:none --no-checkout \
  https://github.com/opentoonz/opentoonz "$work/upstream"
git -C "$work/upstream" fetch --quiet origin "$new_ref"
new_sha="$(git -C "$work/upstream" rev-parse FETCH_HEAD)"

if [[ "$new_sha" == "$old_sha" ]]; then
  echo "Already at upstream $new_sha"
  exit 0
fi

echo "Building patch $old_sha..$new_sha"
git -C "$work/upstream" diff --binary "$old_sha" "$new_sha" -- . \
  ':(exclude)thirdparty/**/*.lib' ':(exclude)thirdparty/**/*.dll' \
  ':(exclude)README.md' ':(exclude)LICENSE.txt' ':(exclude).github/workflows/**' \
  > "$work/upstream.patch"

if [[ ! -s "$work/upstream.patch" ]]; then
  echo "No applicable changes."
  exit 0
fi

echo "Applying patch with three-way merge..."
if git apply --3way --index "$work/upstream.patch"; then
  echo "Applied cleanly."
else
  echo "Some hunks conflicted. Resolve the conflicts listed by 'git status'." >&2
fi

sed -i "s/$old_sha/$new_sha/" UPSTREAM.md
git add UPSTREAM.md
echo
echo "Upstream $new_sha staged. Review, build, test, then commit with a message like:"
echo "  Sync upstream OpenToonz to ${new_sha:0:7}"
