---
name: "ci-tools-sim-testing"
description: "Use when adding or changing tests for a CI Tools button: the fab simulator in checks/sim, the in-Revit test button with __ci_test__ hooks, and mutation checks."
---

# Testing CI Tools without Revit, then with one Revit run

Each Revit round costs Chris a pyRevit Update and a test run (the full Swap Valve Test is ~15 min). Catch everything possible in the cloud first.

## Layers
1. **Cloud checks** (`checks/run_all.sh checks/.api`, also GitHub Actions on every push and PR):
   - `checks/PyCheck` (C#, .NET 8): `syntax` compiles every script with IronPython 2.7.12; `run <file.py>` runs a script on IronPython 2.7.12 with the real .NET System namespace; `api-dump` reads the Revit API from Nice3point reference packages.
   - `checks/check_api.py`: every `DB.X.Y` must exist in every Revit version listed in `checks/revit-versions.txt` (NOTEs for version-only members used inside try).
   - `checks/check_xaml.py`: inline `NAME_XAML = u"""..."""` must be well-formed and every handler must exist.
   - Unit tests for pure `lib/` modules (example: `checks/sim/test_picker.py`), run on CPython and on IronPython via PyCheck.
   - Button tests on fabsim for small tools: `checks/sim/test_endconn.py` builds pipe runs, clicks Grooved and Weld via runpy, and records ci_ui calls by patching `ci_ui.UI.toast/check_list/stop`. `test_renumber.py` also answers a form and choices, feeds PickObject clicks through the real selection filter, and checks view colors and undo; fabsim has FamilyInstance, AssemblyInstance and view overrides for it.
   - The simulator run of the test button, quick and full, both engines, with `--expect N` case counts.
2. **The test button in Revit** (e.g. `Dev.panel/Dev.pulldown/Swap Valve Test`): builds real runs in Chris's services, runs the real tool through its `__ci_test__` hooks, checks the results, rolls everything back, writes `.txt` + `.json` reports to `Documents\CI Tools Snapshots`. Click = quick, Shift+click = full. Part picks are cached in a plan JSON.
3. **Chris's hands-on check** for what can't be automated (WPF windows, PickObject clicks): give a 1-minute checklist.

## The simulator (`checks/sim/`)
- `fabsim.py` fakes just enough of the Revit fab API: XYZ, ElementId, connectors with frames, parts with their own axes (`GetTransform`), rotation (Rodrigues), `AlignPartByConnectors`, `ConnectAndCouple` (adds the per-service RULES chains from real reports and trims a straight to make room), `MoveElements` (straights stretch behind moved parts), transactions with snapshot/restore, IndependentTag, views, collectors.
- `pyrevit/__init__.py` fakes pyrevit (forms, script, revit). `cpython/System` fakes System for CPython. `run.py` runs a button and fails unless every case passed, 0 elements and tags are left, and the failure handlers were removed.
- It is NOT Revit. It catches script errors, logic slips and test-side bugs. Mark anything Revit-specific as unverified until Chris's run proves it; make the in-Revit test report the uncertain fact (example: "the test could turn the old valve" proves whether GetTransform shows roll).
- Where Revit's behavior is unknown (example: the sign of `RotateConnectedPartByConnector`), make the tool measure and correct, and make the sim use the less convenient convention so the correction path is exercised.
- Model real data: services, buttons, connector names and part chains copied from Chris's Inventory and test reports (`/mnt/project-files/ci-tools/`). Give parts realistic variety (different valve lengths, tees, plugs with an open second connector, caps with one connector).

## Adding a case type
1. Teach the sim the parts and behavior it needs.
2. In the test button: a finder that probes buttons in a rolled-back SubTransaction, a builder, a `make_*_case`, checks via `Checks.safe(...)` so one broken check doesn't hide the others, and cache picks in the plan file under a new key (old plan files must still load).
3. Update `--expect` counts in `run_all.sh` and the counts in QUICKSTART.md.
4. **Mutation check:** break the feature in the tool on purpose (one line), run the sim, and confirm the new case fails. Restore and confirm it passes. Report this to Chris.
5. Replay past real failures where possible (the sim should reproduce what Chris saw).

## Test hooks pattern (in the tool)
- `_T = globals().get("__ci_test__")`. When set, prompts read answers from it (`select`, `side`, `loop_ids`, `repeat_last`), messages go to `_T["final"]`/`_T["shown"]`, results to `_T["results"]`/`_T["skipped"]`, and no user files are touched (no recent-list or report writes).
- The test button execs the tool's code with `__ci_test__` in its namespace, inside a TransactionGroup it rolls back.

## Running locally
- Quick sim: `HOME=$(mktemp -d) PYTHONPATH=checks/sim:checks/sim/cpython python3 checks/sim/run.py "CI Tools.tab/Dev.panel/Dev.pulldown/<Test>.pushbutton/script.py" --expect N` (add `--shift` for full). The report lands in `$HOME/Documents/CI Tools Snapshots/`.
- After a failure, re-run only that mode while fixing; run everything once at the end.
