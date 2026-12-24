# CI Tools quickstart (read this instead of exploring)

Read `ceyevee/MASTER-KNOWLEDGE-BASE` on `main` starting with `Shared/Start.md` for Chris's rules and decisions. Use `CLAUDE.md` for technical guidance.
Current: Swap Valve build 22.8 (PR 24, Revit OK 2026-12-21). Shared status for Claude and Codex: ceyevee/MASTER-KNOWLEDGE-BASE `Shared/Revit.md`.

## 0. Set up and check (cloud session)
```bash
command -v dotnet || sudo apt-get install -y -qq dotnet-sdk-8.0   # Claude cloud: setup script normally did this (dot.net is blocked there)
python3 -c "import pyflakes" 2>/dev/null || pip install -q pyflakes
checks/run_all.sh --quick     # ~1 s: every static check + all tests and sims on CPython, IronPython syntax compile
checks/run_all.sh             # ~12 s: the full set on IronPython 2.7.12 too. Once, before the PR. CI = this.
```
Codex (no root, apt unavailable): install .NET 8 per user, best in the Codex environment's Setup script:
```bash
curl -sSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh
bash /tmp/dotnet-install.sh --channel 8.0 --install-dir "$HOME/.dotnet"
export DOTNET_ROOT="$HOME/.dotnet" PATH="$HOME/.dotnet:$PATH"
pip install -q pyflakes
```
Edit loop = `--quick`. Hand over only on a full pass. The output ends with REVIT NOTES: paste them into the PR.

## 1. Map
| Path | What |
|---|---|
| `CI Tools.tab/<Panel>.panel/<Button>.pushbutton/` | `script.py` + `bundle.yaml` (title) + `icon.png` 96x96. Panels: Connector, Navigation, Piping, Select, Dev (`Dev.pulldown`). |
| `CI Tools.tab/**/bundle.yaml` `layout:` | Sets order AND hides anything unlisted: add every new item to its container's layout. |
| `lib/ci_connect.py` | Evolve-style `connect_elements(doc, nb, nconn, vfree, log, problems)` + part helpers (`get_connectors`, `axis_ends`, `service_type`, `join`, `describe`, `id_value`). |
| `lib/ci_ui.py` | EVERY window: `ui = ci_ui.UI(title, build=..., dev=...)` then `message / stop / choice / pick / ask_text / form / toast / click_bar / check_list`. Loads WPF lazily. |
| `lib/ci_endconn.py` | Connector panel logic: `run(button, "Group: Name", undo_name)` sets each selected pipe's free end. Grooved and Weld are 1-line buttons that call it; a new connector type = copy a button folder, new title, icon and name. |
| `lib/ci_ui_text.py` | Pure logic for ci_ui (colors, wording, search `filter_items`, placement). |
| `lib/ci_ptrap.py` | P-Trap Builder numbers: spec-sheet dimensions, sizes, family formulas, expected positions. Pure Python. |
| `lib/ci_disposal.py` | Disposal Builder numbers: Badger 5 sheet dimensions, formulas, expected positions, test poses. Pure Python. |
| `lib/ci_shower.py` | Shower Builder numbers: Moen T8342EP15 sizes, ADA window, formulas, expected positions and faces, hose math, test poses. Pure Python. |
| `lib/ci_famkit.py` | Shared by buttons that build families: report, transactions, family documents, geometry, hinges, sliding parts, connectors, and `press()`, the whole button from question to report. Moved out of the P-Trap Builder. |
| `lib/ci_famparts.py` | On top of `ci_famkit`: solids in any direction, diameters and sides that follow a parameter (else one solid per step), nested parts placed by labeled distances on X, Y and Z, a height drag handle. Not proven in Revit yet. |
| `lib/ci_family.py` | Shared by buttons that build families: `purge_unused(doc, Change, keep)`, Purge Unused in the family editor, at least two full passes per family. Every new family gets it. |
| `lib/ci_valvepicker.py` | Swap Valve's valve list (catalog, recent, same-system filter, search name+palette only). Pure Python. |
| `lib/ci_renumber.py` | Renumber's logic: names, counting, the service check on the prefix, screen order, what each box of its window offers. Pure Python. |
| `CI Tools.tab/Piping.panel/Renumber.pushbutton/script.py` | Reads parts and services, click mode, Auto and selection mode, graying, writing, one undo. Tests: `checks/sim/test_renumber.py`. |
| `CI Tools.tab/Piping.panel/Swap Valve.pushbutton/script.py` | The big tool (~1.7k lines). Test hooks: `__ci_test__`. History: `docs/swap-valve.md`. |
| `CI Tools.tab/Dev.panel/Dev.pulldown/Swap Valve Test.pushbutton/` | In-Revit self-test: builds runs, drives Swap Valve (via `__ci_test__` hooks), checks, rolls back, writes a report. Click = quick (~10 cases), Shift+click = every case. Saves part picks to `Documents\CI Tools Snapshots\SwapValveTest plan.json`. |
| `CI Tools.tab/Dev.panel/Dev.pulldown/P-Trap Builder.pushbutton/` | Builds the rotating chrome P-trap .rfa in new documents, flexes it, saves the family and a report to `Documents\CI Tools Snapshots\P-Trap`. Tries several hinge methods, keeps the first that turns. |
| `CI Tools.tab/Dev.panel/Dev.pulldown/Disposal Builder.pushbutton/` | Builds the Badger 5 disposal .rfa with Stainless Sink and P Trap boxes, on `ci_famkit`. One waste connector jumps between the trap's arm and the bare tube; tested first, and without it the family is built with the tube only. Report in `Documents\CI Tools Snapshots\Disposal`. |
| `CI Tools.tab/Dev.panel/Dev.pulldown/Shower Builder.pushbutton/` | Builds the ADA shower trim .rfa (trim only, no connectors) with check boxes, sizes, a slider drag handle and a hose that keeps its length. Without a working hose it is built without one. Report in `Documents\CI Tools Snapshots\Shower`. |
| `.claude/skills/` | The only copy of the three guides: `ci-tools-build`, `ci-tools-sim-testing`, `revit-fab-api`. Claude loads them; other assistants open them. |
| `archive/` | Retired buttons + table of reusable functions. Never delete a tool, move it here. |
| `assets/icons/` | `icon-source.html` (SVGs) + `render_icons.js <out>` -> 96x96 PNGs. Gray #3a3f45 + blue #1f74c8; Dev orange #e07b24. |
| `checks/run_all.sh` | Runner (parallel; `--quick` / full). |
| `checks/check_api.py` | Every `DB.X.Y` exists in Revit 2023-2026 (`checks/revit-versions.txt`, dumps cached in `checks/.api`). |
| `checks/check_names.py` / `check_ui.py` / `check_xaml.py` / `check_ribbon.py` | pyflakes undefined AND unused names / windows only through ci_ui + `__persistentengine__` for modeless ones / inline XAML handlers+names / ribbon layouts, titles, icons. |
| `checks/revit_notes.py` | Compares the ribbon with main: RESTART REVIT (new/removed item), RELOAD (names, icons, lib, persistent engine) or UPDATE only. |
| `checks/sim/fabsim.py` | Fake Revit fab API + fake pyrevit (`checks/sim/pyrevit`, `Autodesk`). Model new part chains from Chris's reports here. |
| `checks/sim/run.py` | Runs a button (Swap Valve Test) on fabsim; `--shift` = every case, `--expect N`. Counts now: quick 18, full 76. |
| `checks/sim/test_renumber.py` | Renumber: the logic, then the real button on fabsim (form answers and clicks are given by the test). |
| `checks/sim/test_ui.py` / `test_window.py` / `test_picker.py` | Stand-in WPF controls drive ci_ui / Swap Valve's PickerWindow / picker logic. |
| `checks/sim/test_endconn.py` | Clicks Grooved and Weld on simulated pipe runs (changed end, skips, selection, undo). |
| `checks/sim/famsim.py` / `test_ptrap.py` / `test_disposal.py` / `test_shower.py` | Family-editor stand-in (types, formulas, nesting, hinges, labeled diameters, connectors; `BROKEN` switches Revit methods off) / run the three family builders on it. `test_shower.py --part=1/3` runs a third of its cases. |
| `checks/sim/fake_win32.py` | Fake desktop: keys go to the FOREGROUND window. Use it for any keyboard/focus code. |
| `checks/PyCheck/` | C# helper: IronPython 2.7.12 `syntax` / `run`, Revit API `api-dump`. |
| `docs/restore-points.md` | Restore-point branches, retired ones' commits, rollback commands. |
| `/mnt/project-files/ci-tools/` | Chris's Revit test reports (`swap-valve-test/runN*`), mockups, inventory probe. |

## 2. Write code that survives Revit
- IronPython 2.7: no f-strings, `u""` + `.format()`, `unicode()`. `ElementId`: `.Value` (2024+) else `.IntegerValue`.
- Keep Revit/WPF imports out of `lib/` modules the tests import (or load them lazily like ci_ui).
- Windows: only through `ci_ui`. Toast / click bar / Check These need `__persistentengine__ = True` (check_ui enforces).
- Keys and focus: a key press lands on the foreground window. Bring Revit's `uiapp.MainWindowHandle` forward first
  (`ci_ui._Wpf.send_esc`); test with `fake_win32`.
- Search boxes match only what the row shows (name, palette), never hidden text (service). Tests check every word.
- Fab: place by size `FabricationPart.Create(doc, button, d, d, level)`; `eM_Service Type` is empty on new parts
  (fall back to the config's service type); ids change after connects (re-find by walking connectors); copy only PMI*.
- Version guards for API differences; `FabricationPartJustification` is in `DB.Fabrication`.

## 3. Handoff checklist (each Revit round trip costs Chris an Update + a Revit run)
1. `checks/run_all.sh` full pass. New Revit behavior modeled in fabsim / fakes first, and the sim reproduces any failure Chris saw.
2. Mutation check: break the fix on purpose, see a check fail, restore.
3. PR: attribution lines, a "UI" line, and a "Revit test" section = REVIT NOTES + exact clicks and expected result.
4. New ribbon item: tell Chris to close and reopen Revit (Update/Reload don't show it).
