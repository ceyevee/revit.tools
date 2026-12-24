# CI Tools

pyRevit tools for MEP Fabrication piping and plumbing in Revit 2023 and newer.

| Panel | Button | What it does |
|---|---|---|
| Connector | Grooved | Changes the free end of each selected fabrication pipe to a grooved end. |
| Connector | Weld | Changes the free end of each selected fabrication pipe to a bevel (weld) end. |
| Navigation | Zoom Selection | Zooms the active view to the selected elements. |
| Piping | Renumber | Numbers parts (L2-DCW-01) in the order you click them, or a selection or the whole view at once, each service on its own. Never gives a part another service's name; asks before replacing a value. |
| Piping | Swap Valve | Replaces valves (selected, schedule rows, or clicked one by one) and reconnects both sides, keeping size, rotation, PMI values and tags. |
| Select | Assemblies | Selects every assembly in the active view. |
| Select | Neighbors | Adds connected parts to the selection, looking through joints. |
| Dev (pulldown) | Swap Valve Test | Builds test runs, drives Swap Valve, checks the results, undoes everything and writes a report. |
| Dev (pulldown) | Inventory | Read-only report of loaded fabrication services and the parts in the model. |
| Dev (pulldown) | Snapshot | Writes the selected parts and their connections to Documents\CI Tools Snapshots, to compare before and after a manual change. |
| Dev (pulldown) | P-Trap Builder | Builds the rotating chrome P-trap family (.rfa), tests it and writes a report. |
| Dev (pulldown) | Disposal Builder | Builds the Badger 5 garbage disposal family (.rfa) with Stainless Sink and P Trap check boxes, tests it and writes a report. |
| Dev (pulldown) | Shower Builder | Builds the ADA shower trim family (.rfa): valve, diverter, slide bar, hand shower with hose, fixed showerhead and the blue ADA window. Tests it and writes a report. |
| Dev (pulldown) | UI Preview | Shows every CI Tools window with sample text; changes nothing in the model. |

Retired buttons are kept in [archive/](archive/README.md), which pyRevit doesn't load.
Icons are drawn in `assets/icons/icon-source.html` (one SVG per button, rendered to 96x96 `icon.png`).

## Checks
Every push and pull request runs `checks/run_all.sh` on GitHub:
1. Compiles every script with IronPython 2.7 (pyRevit's engine).
2. Checks every Revit API name against Revit 2023, 2024, 2025 and 2026.
3. Checks the ribbon layout: every button is listed where a `bundle.yaml` layout exists, and has a title and a 96x96 icon.
4. Undefined names (pyflakes), the window rule (every window through `lib/ci_ui.py`), inline XAML.
5. Runs the tests and the fab simulator (Swap Valve Test end to end, Grooved, Weld and Renumber) on IronPython 2.7 and CPython 3,
   plus a fake Windows desktop for keyboard and focus code.

For quick feedback while editing: `checks/run_all.sh --quick` (about 1 s). See [QUICKSTART.md](QUICKSTART.md).
