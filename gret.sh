#!/usr/bin/env bash
# Archives the colormanagement configs shipped inside Blender releases.
# Streams each tarball and keeps only */datafiles/colormanagement/* (no 1+ GB extracts).
set -euo pipefail
source "$(dirname "$0")/lib.sh"

BLENDER_URLS=(
  https://mirror.clarkson.edu/blender/release/Blender5.2/blender-5.2.0-linux-x64.tar.xz
  https://download.blender.org/release/Blender5.0/blender-5.0.1-linux-x64.tar.xz
  https://download.blender.org/release/Blender5.0/blender-5.0.0-linux-x64.tar.xz
  https://download.blender.org/release/Blender4.5/blender-4.5.5-linux-x64.tar.xz
  https://download.blender.org/release/Blender4.5/blender-4.5.0-linux-x64.tar.xz
  https://download.blender.org/release/Blender3.6/blender-3.6.23-linux-x64.tar.xz
  https://download.blender.org/release/Blender3.2/blender-3.2.1-linux-x64.tar.xz
  https://download.blender.org/release/Blender3.2/blender-3.2.2-linux-x64.tar.xz
  # add more (e.g. 4.0.x, 4.2.x LTS) after verifying the URL
)

setup_ocio
echo "== Fetching Blender colormanagement dirs =="
for url in "${BLENDER_URLS[@]}"; do
  file="${url##*/}"; name="${file%-linux-x64.tar.xz}"
  dest="$CLONE_ROOT/$name"; mkdir -p "$dest"
  echo "→ $name"
  curl -fsSL --retry 3 "$url" \
    | tar -xJ -C "$dest" --wildcards --wildcards-match-slash '*/datafiles/colormanagement/*' \
    || echo "⚠️  Failed: $url"
done
echo
echo "== Archiving .ocio files =="
archive_all
