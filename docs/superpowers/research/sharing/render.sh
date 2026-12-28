#!/bin/sh
# Renders the cards to PNG files beside this script: render.sh CHROMIUM [FONT]
# CHROMIUM is a headless Chromium. FONT is Segoe UI Variable (SegUIVar.ttf, part of Windows 11), for systems without
# it. The font is only read, never copied here.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$here/card.html" "$work/card.html"
if [ $# -gt 1 ]; then
  cp "$2" "$work/font.ttf"
  printf '%s' '<style>@font-face{font-family:"Segoe UI Variable";src:url(font.ttf);font-weight:300 700}</style>' >>"$work/card.html"
fi
for card in result before-after unfinished; do
  for theme in dark light; do
    "$1" --headless --no-sandbox --hide-scrollbars --allow-file-access-from-files --virtual-time-budget=3000 \
      --window-size=1080,1080 --screenshot="$here/$card-$theme.png" "file://$work/card.html?card=$card&theme=$theme"
  done
done
