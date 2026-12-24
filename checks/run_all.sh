#!/usr/bin/env bash
# Runs every cloud check on the CI Tools scripts. Same steps as .github/workflows/checks.yml.
#
# Usage: checks/run_all.sh [--quick] [api-cache-dir]
#   (no flag)  FULL: everything, on IronPython 2.7.12 AND CPython 3. Run once before every PR (CI runs it too).
#   --quick    EDIT LOOP (~2 s): every static check + every test and simulator run on CPython only.
#              IronPython still COMPILES every script (catches f-strings and other 2.7 syntax), but the
#              slow IronPython test/sim runs are skipped. Never hand over on a quick pass alone.
#
# Steps run in parallel; each one's output is printed in order with its time. Exit 0 = all passed.
# PyCheck is rebuilt only when its source changed (CI keeps the build in its cache). The Revit API name lists are cached in checks/.api
# (or reused from ~/.cache/ci-tools/api, which the cloud environment's setup script fills).
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
quick=0
if [ "${1:-}" = "--quick" ]; then quick=1; shift; fi
api="${1:-$root/checks/.api}"
warm="$HOME/.cache/ci-tools/api"
if [ ! -d "$api" ] && [ -d "$warm" ]; then mkdir -p "$api" && cp "$warm"/api-*.json "$api"/ 2>/dev/null; fi

dll=checks/PyCheck/bin/Release/net8.0/PyCheck.dll
src_hash="$(cat checks/PyCheck/*.cs checks/PyCheck/*.csproj | sha1sum | cut -c1-40)"   # not file times: CI restores
stamp=checks/PyCheck/bin/src.sha1                                                       # the build from a cache
if [ ! -f "$dll" ] || [ "$(cat "$stamp" 2>/dev/null)" != "$src_hash" ]; then
    dotnet build checks/PyCheck -c Release -nologo -v q || exit 1
    echo "$src_hash" > "$stamp"
fi
checks/fetch_api.sh "$api" > /dev/null || exit 1
pycheck="dotnet $dll"
export DOTNET_TieredPGO=0          # ~15% faster IronPython runs, same results
mapfile -d '' scripts < <(find "CI Tools.tab" lib -name '*.py' -print0 | sort -z)
sv="CI Tools.tab/Dev.panel/Dev.pulldown/Swap Valve Test.pushbutton/script.py"

out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
names=()
step() {   # step "<title>" <command...>: start in the background, output to its own file
    local n=${#names[@]}
    names+=("$1"); shift
    ( s=$(date +%s%N); "$@" > "$out/$n.log" 2>&1; rc=$?
      echo "$rc $(( ($(date +%s%N) - s) / 1000000 ))" > "$out/$n.rc" ) &
}
sim() {    # sim <engine> <args...>: the Swap Valve Test run against the fab simulator; needs "SIM PASS"
    local engine=$1; shift
    local home; home="$(mktemp -d)"
    for args in "$@"; do
        echo "-- $engine $args"
        if [ "$engine" = ironpython ]; then
            # IronPython 2.7.12 with the real .NET System namespace, like pyRevit
            HOME="$home" IRONPYTHONPATH="$root/checks/sim" $pycheck run checks/sim/run.py "$sv" $args | tail -2 > "$home/r"
        else
            HOME="$home" PYTHONPATH="$root/checks/sim:$root/checks/sim/cpython" python3 checks/sim/run.py "$sv" $args | tail -2 > "$home/r"
        fi
        cat "$home/r"; grep -q "SIM PASS" "$home/r" || { rm -rf "$home"; return 1; }
    done
    rm -rf "$home"
}
QUICK="--expect 18"; FULL="--shift --expect 76"   # quick run, quick again from the saved plan, every case

step "IronPython 2.7 syntax" $pycheck syntax "${scripts[@]}"
step "Revit API names (2023-2026)" python3 -I checks/check_api.py "$api" "${scripts[@]}"
step "Undefined and unused names (pyflakes; reaches Revit-only code too)" python3 -I checks/check_names.py "${scripts[@]}"
step "UI rule (windows through lib/ci_ui.py, persistent engine)" python3 -I checks/check_ui.py "${scripts[@]}"
step "Window layouts (XAML)" python3 -I checks/check_xaml.py "${scripts[@]}"
step "Ribbon layout (bundle.yaml layouts, titles, 96x96 icons)" python3 -I checks/check_ribbon.py "$root"
step "Valve picker logic [CPython]" python3 checks/sim/test_picker.py
step "Valve window code [CPython]" python3 checks/sim/test_window.py
step "CI Tools windows + fake Win32 focus [CPython]" python3 checks/sim/test_ui.py
step "Connector buttons: Grooved, Weld [CPython]" python3 checks/sim/test_endconn.py
step "Renumber: logic and simulated runs [CPython]" python3 checks/sim/test_renumber.py
step "P-Trap Builder: numbers and family stand-in [CPython]" python3 checks/sim/test_ptrap.py
step "Disposal Builder: numbers and family stand-in [CPython]" python3 checks/sim/test_disposal.py
for part in 1/2 2/2; do
    step "Shower Builder: numbers and family stand-in, part $part [CPython]" python3 checks/sim/test_shower.py --part=$part
done
step "Simulated Swap Valve Test [CPython]" sim cpython "$QUICK" "$QUICK" "$FULL"
if [ $quick = 0 ]; then
    step "Valve picker logic [IronPython]" $pycheck run checks/sim/test_picker.py
    step "Valve window code [IronPython]" $pycheck run checks/sim/test_window.py
    step "CI Tools windows + fake Win32 focus [IronPython]" $pycheck run checks/sim/test_ui.py
    step "Connector buttons: Grooved, Weld [IronPython]" $pycheck run checks/sim/test_endconn.py
    step "Renumber: logic and simulated runs [IronPython]" $pycheck run checks/sim/test_renumber.py
    step "P-Trap Builder: numbers and family stand-in [IronPython]" $pycheck run checks/sim/test_ptrap.py
    step "Disposal Builder: numbers and family stand-in [IronPython]" $pycheck run checks/sim/test_disposal.py
    for part in 1/3 2/3 3/3; do
        step "Shower Builder: numbers and family stand-in, part $part [IronPython]" $pycheck run checks/sim/test_shower.py --part=$part
    done
    for part in 1/2 2/2; do
        step "Shower Builder: a fault at every stage, part $part [CPython]" python3 checks/sim/test_shower.py --faults=$part
        step "Disposal Builder: a fault at every stage, part $part [CPython]" python3 checks/sim/test_disposal.py --faults=$part
        step "P-Trap Builder: a fault at every stage, part $part [CPython]" python3 checks/sim/test_ptrap.py --faults=$part
    done
    step "Simulated Swap Valve Test, quick x2 [IronPython]" sim ironpython "$QUICK" "$QUICK"
    step "Simulated Swap Valve Test, every case [IronPython]" sim ironpython "$FULL"
fi
wait

status=0
for i in "${!names[@]}"; do
    read -r rc ms < "$out/$i.rc"
    mark=PASS; [ "$rc" = 0 ] || { mark=FAIL; status=1; }
    printf '== %s  [%s, %d.%01ds]\n' "${names[$i]}" "$mark" $((ms / 1000)) $((ms % 1000 / 100))
    if [ "$rc" = 0 ]; then tail -3 "$out/$i.log"; else cat "$out/$i.log"; fi
done
echo
python3 -I checks/revit_notes.py 2>/dev/null
echo
if [ $quick = 1 ]; then
    [ $status = 0 ] && echo "QUICK PASS (CPython + IronPython syntax). Run checks/run_all.sh (full) before the PR." \
                    || echo "QUICK FAIL"
else
    [ $status = 0 ] && echo "ALL CHECKS PASS" || echo "CHECKS FAIL"
fi
exit $status
