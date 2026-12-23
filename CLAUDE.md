# CI Tools: notes for Claude

pyRevit extension ("CI Tools" ribbon tab) for MEP Fabrication piping and plumbing in Revit. The repo root IS the
extension folder (`%APPDATA%\pyRevit\Extensions\CI Tools.extension`); only `CI Tools.tab/` and `lib/` load in Revit.

- Rules and decisions (who Chris is, plan-before-build, push approval, cloud only): ceyevee/MASTER-KNOWLEDGE-BASE
  `Shared/Start.md`, then `Shared/Preferences.md` and `Shared/Revit.md`. They win over this file.
- Map, setup, checks, handoff checklist: `QUICKSTART.md`. Read it instead of exploring the repo.
- Skills (build steps, sim testing, fab API): `.claude/skills/*/SKILL.md`. This is the only copy: edit it in the same PR as
  the code it describes. Assistants that don't load them automatically: open the one that fits before building.
- Swap Valve history and Revit-confirmed facts: `docs/swap-valve.md` (read before touching Swap Valve,
  `lib/ci_connect.py` or the Swap Valve Test). Restore points: `docs/restore-points.md`.

## Revit and engine
- Revit 2023 through 2026 (`checks/revit-versions.txt`). Guard version differences: `ElementId.Value` (2024+) vs
  `IntegerValue` (removed in 2026); use `ci_connect.id_value`.
- pyRevit's IronPython 2.7: no f-strings; `u""`, `.format()`, `unicode()`.
- `FabricationPartJustification` is in `DB.Fabrication`, not `DB`.

## Fabrication facts
- Pipes are MEP Fabrication Pipework (`FabricationPart`). Valves are mostly fab parts, sometimes .rfa families.
- The fab config is on a read-only company drive: fix problems in code, never content.
- `eM_Service Type` values: Joint, Coupling (Victaulic grooved), Pipework (pipes AND adapters/nipples), Valve.
  It is EMPTY on parts a script just placed: fall back to `config.GetServiceTypeName(part.ServiceType)`.
- Place by size: `FabricationPart.Create(doc, button, d, d, level)`. The condition overload uses the condition's
  default size.
- Valve swaps copy ONLY parameters whose names start with "PMI".
- Connect like Evolve Connect Elements: move the fixed chain while still attached, then connect. Ids change after
  connects: re-find parts by walking connectors.
- Not automatable: Edit Part dialog, the active palette service, calling Evolve tools.

## Ribbon and windows
- `CI Tools.tab/<Panel>.panel/<Button>.pushbutton/` = `script.py` + `bundle.yaml` + 96x96 `icon.png`. A `layout:`
  HIDES any child it doesn't list: add every new item to its container's layout (`check_ribbon.py` enforces).
  One button per connector type, short names, Dev tools only in `Dev.pulldown`. New items need a Revit restart.
- Icons: flat gray #3a3f45 line art + one blue #1f74c8 accent, Dev orange #e07b24; source in `assets/icons/`.
- Every window goes through `lib/ci_ui.py` (`ui = ci_ui.UI(title)`: message, stop, choice, pick, ask_text, form, toast,
  click_bar, check_list). Never call forms.alert/toast/SelectFromList or print() in a button (`check_ui.py` fails
  CI; a deliberate fallback line is marked `# plain-ok`). A button that shows a toast, the bar or a check list
  sets `__persistentengine__ = True`.
- UI decisions: ribbon blue #1F74C8 (Dev orange), Title Case window titles, toasts only for errors plus one
  end-of-run summary, list search matches the row name only. A PR that adds or changes a window or ribbon item
  updates `lib/ci_ui` (and Dev > UI Preview for a new kind of window) plus the ci-tools-build skill's "Windows and
  ribbon" section, and says so in a "UI" line of the PR description.

## Before handing over
- `checks/run_all.sh --quick` after each edit, full `checks/run_all.sh` once before the PR (CI runs the full set).
- Model new part chains from Chris's latest reports in `checks/sim/fabsim.py` and make the sim reproduce any
  failure he saw: each Revit round trip costs him an Update plus a test run.
- Paste the run's REVIT NOTES (restart / Reload / Update) into the PR and the handoff.
- Retired tools move to `archive/` (never deleted). Check `archive/` and `lib/` before building anything new.
