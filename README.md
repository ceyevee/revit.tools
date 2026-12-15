# CI Tools

pyRevit tools for MEP Fabrication piping and plumbing in Revit 2023 and newer.

| Panel | Button | What it does |
|---|---|---|
| Piping | Grooved End | Changes the free end of each selected fabrication pipe to a grooved end. |
| Piping | Weld End | Changes the free end of each selected fabrication pipe to a bevel (weld) end. |
| Piping | Place Valve | Replaces the selected valve, connecting one side. The other side is left open. |
| Piping | Swap Valve | Replaces a valve and reconnects both sides. Works on threaded and welded/flanged. ProPress, Victaulic and reducer chains are still in progress. |
| Select | Select Neighbors | Adds connected parts to the selection, looking through joints. |
| Select | Pin Ends | Pins the first non-joint part on each side of the selection. |
| Select | Snapshot | Writes the selected parts and their connections to Documents\CI Tools Snapshots, to compare before and after a manual change. |
| Select | Inventory | Read-only report of loaded fabrication services and the parts in the model. |

## Checks
Every push and pull request runs `checks/run_all.sh` on GitHub:
1. Compiles every script with IronPython 2.7 (pyRevit's engine).
2. Checks every Revit API name against Revit 2023, 2024, 2025 and 2026.
