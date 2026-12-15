#!/usr/bin/env bash
# Downloads the Revit API reference DLLs for every version in revit-versions.txt (from NuGet,
# Nice3point.Revit.Api.*) and writes their type/member names to <out-dir>/api-<year>.json.
# Usage: checks/fetch_api.sh <out-dir>     (PyCheck must be built first)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:?usage: fetch_api.sh <out-dir>}"
pycheck="$here/PyCheck/bin/Release/net8.0/PyCheck.dll"
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
grep -v '^#' "$here/revit-versions.txt" | while read -r year pkg; do
  [ -n "$year" ] || continue
  [ -f "$out/api-$year.json" ] && { echo "api-$year.json already there"; continue; }
  dlls=()
  for p in revitapi revitapiui; do
    curl -fsSL -o "$work/$p-$year.nupkg" \
      "https://api.nuget.org/v3-flatcontainer/nice3point.revit.api.$p/$pkg/nice3point.revit.api.$p.$pkg.nupkg"
    mkdir -p "$work/$p-$year"
    unzip -q -o "$work/$p-$year.nupkg" 'ref/*' -d "$work/$p-$year"
    dlls+=("$(find "$work/$p-$year/ref" -iname '*.dll' | head -1)")
  done
  dotnet "$pycheck" api-dump "${dlls[@]}" "$out/api-$year.json"
done
