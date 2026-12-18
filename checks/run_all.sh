#!/usr/bin/env bash
# Runs every cloud check on the CI Tools scripts. Same steps as .github/workflows/checks.yml.
# Usage: checks/run_all.sh [api-cache-dir]
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
api="${1:-$root/checks/.api}"
cd "$root"
dotnet build checks/PyCheck -c Release -nologo -v q || exit 1
checks/fetch_api.sh "$api" || exit 1
mapfile -d '' scripts < <(find "CI Tools.tab" lib -name '*.py' -print0 | sort -z)
status=0
echo "== IronPython 2.7 syntax"
dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll syntax "${scripts[@]}" || status=1
echo "== Revit API names"
python3 -I checks/check_api.py "$api" "${scripts[@]}" || status=1
echo "== Undefined names (pyflakes; reaches Revit-only code too)"
python3 -I checks/check_names.py "${scripts[@]}" || status=1
echo "== UI rule (every window through lib/ci_ui.py)"
python3 -I checks/check_ui.py "${scripts[@]}" || status=1
echo "== Window layouts (XAML)"
python3 -I checks/check_xaml.py "${scripts[@]}" || status=1
echo "== Ribbon layout (bundle.yaml layouts, titles, 96x96 icons)"
python3 -I checks/check_ribbon.py "$root" || status=1
echo "== Valve picker logic (lib/ci_valvepicker.py)"
python3 checks/sim/test_picker.py || status=1
dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll run checks/sim/test_picker.py || status=1
echo "== Valve window code (Swap Valve PickerWindow, stand-in controls)"
python3 checks/sim/test_window.py || status=1
dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll run checks/sim/test_window.py || status=1
echo "== CI Tools windows (lib/ci_ui.py, stand-in controls)"
python3 checks/sim/test_ui.py || status=1
dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll run checks/sim/test_ui.py || status=1
echo "== Simulated run: Swap Valve Test (fab simulator, not Revit)"
sv="CI Tools.tab/Dev.panel/Dev.pulldown/Swap Valve Test.pushbutton/script.py"
pycheck="dotnet checks/PyCheck/bin/Release/net8.0/PyCheck.dll"
for engine in ironpython cpython; do
    simhome="$(mktemp -d)"
    for args in "--expect 18" "--expect 18" "--shift --expect 76"; do   # quick, quick from saved plan, full
        echo "-- $engine $args"
        if [ "$engine" = ironpython ]; then
            # IronPython 2.7.12 with the real .NET System namespace, like pyRevit
            HOME="$simhome" IRONPYTHONPATH="$root/checks/sim" $pycheck run checks/sim/run.py "$sv" $args \
                | tail -2 | tee /dev/stderr | grep -q "SIM PASS" || status=1
        else
            HOME="$simhome" PYTHONPATH="$root/checks/sim:$root/checks/sim/cpython" python3 checks/sim/run.py \
                "$sv" $args | tail -2 | tee /dev/stderr | grep -q "SIM PASS" || status=1
        fi
    done
    rm -rf "$simhome"
done
exit $status
