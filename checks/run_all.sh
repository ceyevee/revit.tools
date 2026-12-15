#!/usr/bin/env bash
# Runs every cloud check on the CI Tools scripts. Same steps as .github/workflows/checks.yml.
# Usage: checks/run_all.sh [api-cache-dir]
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
api="${1:-$root/checks/.api}"
cd "$root"
dotnet build checks/PyCheck -c Release -nologo -v q || exit 1
checks/fetch_api.sh "$api" || exit 1
mapfile -d '' scripts < <(find "CI Tools.tab" -name '*.py' -print0 | sort -z)
status=0
echo "== IronPython 2.7 syntax"
dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll syntax "${scripts[@]}" || status=1
echo "== Revit API names"
python3 -I checks/check_api.py "$api" "${scripts[@]}" || status=1
exit $status
