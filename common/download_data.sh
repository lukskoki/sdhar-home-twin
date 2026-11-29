#!/usr/bin/env bash
# Downloads the whole SDHAR-HOME dataset (62 daily zips, ~900 MB) into data/raw/SDHAR-HOME
# (or $DTE_DATA_DIR/raw/SDHAR-HOME), for training. The replay downloads only its own days.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${DTE_DATA_DIR:-$ROOT/data}/raw/SDHAR-HOME"
URL="https://github.com/raugom13/SDHAR-HOME-A-Sensor-Dataset-for-Human-Activity-Recognition-at-Home"
if [ -d "$DEST/.git" ] || ls "$DEST"/DAY_*.zip >/dev/null 2>&1; then
  echo "Dataset already at $DEST"
else
  mkdir -p "$(dirname "$DEST")"
  git clone --depth 1 "$URL" "$DEST"
fi
echo "Done: $(ls "$DEST"/DAY_*.zip | wc -l) day zips in $DEST (python -m common.data reads the zips directly)"
