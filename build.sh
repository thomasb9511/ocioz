#!/usr/bin/env bash
# usage: build.sh [list.txt]   (default: repos.txt)
set -euo pipefail
source "$(dirname "$0")/lib.sh"

LIST="${1:-repos.txt}"
setup_ocio
echo "== Cloning repositories from $LIST =="
clone_list "$LIST"
echo
echo "== Archiving .ocio files =="
archive_all
