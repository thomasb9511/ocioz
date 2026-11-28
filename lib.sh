#!/usr/bin/env bash
# Shared helpers for build.sh / gret.sh
LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLONE_ROOT="${CLONE_ROOT:-$HOME/ghq}"      # same host/owner/repo layout ghq used
OUTDIR="${OUTDIR:-$(pwd)/ocio_output}"
JOBS="${JOBS:-$(nproc)}"
# per-config safety net only (big LUT sets can take many minutes); 0 disables
ARCHIVE_TIMEOUT="${ARCHIVE_TIMEOUT:-3600}"
export CLONE_ROOT OUTDIR
export GIT_TERMINAL_PROMPT=0               # dead/private repo = fast failure, not a credential prompt

setup_ocio() {
  pip install --quiet opencolorio || pip install --quiet --break-system-packages opencolorio
  ociocpuinfo
  mkdir -p "$OUTDIR" "$CLONE_ROOT"
}

clone_one() {
  local url="$1" path dest
  path="${url#*://}"; path="${path%.git}"; path="${path%/}"    # host/owner/repo
  dest="$CLONE_ROOT/$path"
  [ -d "$dest/.git" ] && return 0
  if timeout 600 git clone --quiet --depth 1 --single-branch --no-tags \
       --no-recurse-submodules "$url" "$dest" 2>/dev/null; then
    echo "✔ cloned $path"
  else
    rm -rf "$dest"
    echo "⚠️  Clone failed: $url"
  fi
}

clone_list() {   # clone_list <file> — blank lines and #comments ignored
  grep -v -e '^[[:space:]]*$' -e '^[[:space:]]*#' "$1" | tr -d '\r' \
    | xargs -P 6 -I{} bash -c 'clone_one "$1"' _ {}
}

archive_one() {   # arg: "<archive-name>\t<path>"  (names come from names.py)
  local name ocio out
  IFS=$'\t' read -r name ocio <<< "$1"
  if out=$(timeout "$ARCHIVE_TIMEOUT" ocioarchive "$name" --iconfig "$ocio" 2>&1 </dev/null) \
     && [ -s "$name.ocioz" ]; then
    mv "$name.ocioz" "$OUTDIR/"
    echo "✔ $name  <-  ${ocio#./}"
  else
    rm -f "$name.ocioz"
    echo "⚠️  Failed: ${ocio#./} — ${out:+$(printf '%s' "$out" | tail -n1)}${out:-timed out after ${ARCHIVE_TIMEOUT}s or empty output}"
  fi
}

archive_all() {
  cd "$CLONE_ROOT"
  local plan; plan="$(mktemp)"
  find . -type f -name '*.ocio' ! -path '*/.git/*' ! -path './ocio_output/*' | sort \
    | python3 "$LIB_DIR/names.py" plan > "$plan"
  xargs -d '\n' -r -P "$JOBS" -I{} bash -c 'archive_one "$1"' _ {} < "$plan"
  python3 "$LIB_DIR/names.py" manifest "$plan" "$OUTDIR" > "$OUTDIR/${CHUNK:-chunk}.manifest.tsv"
  rm -f "$plan"
  echo
  echo "✔ $(find "$OUTDIR" -name '*.ocioz' | wc -l) archives in $OUTDIR"
}

export -f clone_one archive_one
