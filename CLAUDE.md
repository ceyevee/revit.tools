# CI Tools: notes for Claude

pyRevit extension ("CI Tools" ribbon tab) for MEP Fabrication piping and plumbing work in Revit.
The repo root IS the extension folder: pyRevit clones it into
`%APPDATA%\pyRevit\Extensions\CI Tools.extension`. Only `CI Tools.tab/` (and later `lib/`) load in Revit.

## Owner and rules (Chris)
- Plan first. Don't build or change tools until a plan is agreed and Chris says go. Small debug fixes to an existing button are fine.
- Test before handing over: `checks/run_all.sh` must pass, and say what still needs a check in Revit.
- Chris's work PC: no new software (no GitHub Desktop, no Claude app). Only pyRevit and a browser.
- Explain changes in plain language. When something needs a Revit test, say exactly what to click and what to expect.
- One button per connector type, each with its own icon. Short button names.

## Revit and engine
- Must work on Revit 2023 through the newest Chris uses (now 2026). Versions live in `checks/revit-versions.txt`.
- Scripts run in pyRevit's IronPython 2.7: no f-strings, use `unicode()`, `.format()`.
- Version differences must be guarded. Example: `ElementId.Value` (2024+) vs `IntegerValue` (removed in 2026).
- `FabricationPartJustification` is in `DB.Fabrication`, not `DB`.

## Fabrication facts
- Pipes are MEP Fabrication Pipework (`FabricationPart`). Valves are mostly fabrication parts, sometimes .rfa families. Detect both.
- The fab config is on a read-only company drive. Fix problems in code, not content.
- `eM_Service Type` values: Joint, Coupling (Victaulic grooved), Pipework (pipes AND adapters/nipples), Valve.
  It is EMPTY on parts a script just placed, so fall back to `config.GetServiceTypeName(part.ServiceType)`.
- Place parts by size with `FabricationPart.Create(doc, button, d, d, level)`. The condition overload uses the
  condition's default size, which may not match the pipe.
- When swapping valves, copy ONLY parameters whose names start with "PMI".
- Connect like Evolve Connect Elements: move the fixed chain while still attached, then connect. Ids change after connects, so re-find parts by walking connectors.
- Not automatable: Edit Part dialog, the active palette service, calling Evolve tools.

## Layout
- `CI Tools.tab/<Panel>.panel/<Button>.pushbutton/script.py` (+ `bundle.yaml`, `icon.png` 96x96).
- `checks/`: cloud checks. `PyCheck` (C#) compiles scripts with IronPython 2.7.12 and dumps Revit API names
  from the Nice3point reference packages. `check_api.py` checks every `DB.X.Y` against each Revit version.
- `checks/sim/`: a small fab simulator (fake pyrevit + Revit API) that runs the Swap Valve Test button end to end.
  It is NOT Revit: it catches script errors and logic slips. run_all.sh runs it on IronPython 2.7.12 (via
  `PyCheck run`, with the real .NET System namespace, like pyRevit) and on CPython 3 (`checks/sim/cpython`
  holds a fake System module for that). Real results come from Chris running the button.
- Before any handoff to Chris: model every part chain from his latest real reports in `checks/sim/fabsim.py`
  (RULES, valves, reducers) and confirm the simulator reproduces any failure he saw. Each round trip costs him
  a pyRevit Update plus a Revit run, so catch test-side bugs here.
- `CI Tools.tab/Tests.panel/Swap Valve Test`: click = quick (one case per service, about 7), Shift+click = every
  case. Saves its part picks to `Documents\CI Tools Snapshots\SwapValveTest plan.json` and reuses them. builds pipe-valve-pipe runs, drives the real Swap Valve script
  through its `__ci_test__` hooks, checks results, rolls everything back, writes a report.
- Run everything: `checks/run_all.sh` (needs .NET 8 and Python 3). CI runs the same on every push and PR.

## Git
- Work on a branch, open a PR, and Chris merges. Never push to `main` directly.
