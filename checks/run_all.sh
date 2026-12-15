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
echo "== Simulated run: Swap Valve Test (fab simulator, not Revit)"
simhome="$(mktemp -d)"
sv="CI Tools.tab/Tests.panel/Swap Valve Test.pushbutton/script.py"
for args in "--expect 7" "--expect 7" "--shift --expect 48"; do   # quick, quick from saved plan, full
    echo "-- $args"
    HOME="$simhome" PYTHONPATH="$root/checks/sim" python3 checks/sim/run.py "$sv" $args | tail -2 || status=1
done
grep -h "^Mode:" "$simhome/Documents/CI Tools Snapshots/"*.txt
rm -rf "$simhome"
exit $status
