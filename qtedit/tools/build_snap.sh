#!/bin/sh
# Pack the komodoedit-qt snap from a clean tree: the tracked files of
# qtedit/ plus the staged Komodo data (tools/stage_komodo_data.py), so
# snapcraft does not copy the virtualenvs. The snap lands in qtedit/.
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT="$HERE/build-snap"
rm -rf "$OUT"
mkdir -p "$OUT"
cd "$HERE"
git ls-files -z . | xargs -0 -I{} cp --parents {} "$OUT"
# Uncommitted new files are not part of a snap: commit first.
python3 tools/stage_komodo_data.py "$OUT/build-data/komodo"
cd "$OUT"
snapcraft pack "$@"
mv ./*.snap "$HERE/"
