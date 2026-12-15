# CI Tools

pyRevit tools for MEP Fabrication piping and plumbing in Revit 2023 and newer.

| Panel | Button | What it does |
|---|---|---|
| Connector | Grooved End | Changes the free end of each selected fabrication pipe to a grooved end. |
| Connector | Weld End | Changes the free end of each selected fabrication pipe to a bevel (weld) end. |
| Navigation | Zoom to Selection | Zooms the active view to the selected elements. |
| Piping | Swap Valve | Replaces a valve and reconnects both sides. Works on threaded and welded/flanged. ProPress, Victaulic and reducer chains are still in progress. |
| Select | Inventory | Read-only report of loaded fabrication services and the parts in the model. |
| Select | Pin Ends | Pins the first non-joint part on each side of the selection. |
| Select | Select Assembly Shells | Selects every assembly instance visible in the active view. |
| Select | Select Neighbors | Adds connected parts to the selection, looking through joints. |
| Select | Snapshot | Writes the selected parts and their connections to Documents\CI Tools Snapshots, to compare before and after a manual change. |

## Checks
Every push and pull request runs `checks/run_all.sh` on GitHub:
1. Compiles every script with IronPython 2.7 (pyRevit's engine).
2. Checks every Revit API name against Revit 2023, 2024, 2025 and 2026.
