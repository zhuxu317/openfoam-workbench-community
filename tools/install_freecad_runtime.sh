#!/usr/bin/env bash
set -euo pipefail

version="1.1.3"
archive="FreeCAD_${version}-Linux-x86_64-py311.AppImage"
checksum="3a853eb69ee595f779f2255dbf80a765926981d8ff68903cefee4dfb03a8f5ef"
destination="freecad-${version}"
url="https://github.com/FreeCAD/FreeCAD/releases/download/${version}/${archive}"

cd "$(dirname "$0")"
if [[ ! -f "$archive" ]]; then
  curl -fL --retry 3 --retry-delay 5 -o "$archive" "$url"
fi
printf '%s  %s\n' "$checksum" "$archive" | sha256sum -c -
chmod +x "$archive"
if [[ ! -d "$destination" ]]; then
  if [[ -e squashfs-root ]]; then
    echo "tools/squashfs-root already exists; move it before installing FreeCAD" >&2
    exit 2
  fi
  "./$archive" --appimage-extract >/dev/null
  mv squashfs-root "$destination"
fi
"./$destination/usr/bin/freecadcmd" --version
