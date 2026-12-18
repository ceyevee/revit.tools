# Archive: retired CI Tools buttons

Retired buttons live here, outside `CI Tools.tab`, so pyRevit never loads them. Nothing is deleted:
to bring one back, move its folder into a panel as `<Name>.pushbutton` (and add it to that container's
`bundle.yaml` layout, if it has one).

Before planning or building a new tool, check this folder and `lib/` for code to reuse.

| Tool | What it did | Worked? | Why retired |
|---|---|---|---|
| [Pin Ends](Pin%20Ends/script.py) | With the parts you plan to replace selected, pins the first non-joint part on each side, looking through joints and couplings. | Yes (Revit 2024, 2026-12-11). | Swap Valve does the whole job now. Retired 2026-12-18. |
| [Place Valve](Place%20Valve/script.py) | Select the old valve, click the side to keep, pick a valve from any service: deletes the old valve and its joints, places the new one on that side and connects it. The other side was left open. | Yes on threaded, but it placed the valve with `Create(button, condition)`, which uses the condition's default size, not the pipe's. | Merged into Swap Valve (2026-12-15). Never in this repo; copied from Chris's PC scripts. |
| [Finish Swap](Finish%20Swap/script.py) | Run after an early Swap Valve: unpins what it pinned, stretches the straight on the other side to the new valve and connects it. | Partly: straight pipe only, stopped at fittings. | Superseded by Swap Valve's automatic two-side connect (`lib/ci_connect.py`). Never in this repo. |

## Reusable functions

Most of these already have a newer version in `lib/ci_connect.py` or Swap Valve. Use the newer one.

| Function | Where | What it does | Newer version |
|---|---|---|---|
| `id_value(eid)` | all three | ElementId to int on 2023 (`IntegerValue`) and 2024+ (`Value`). | `lib/ci_connect.py` |
| `get_connectors(element)` | all three | Connectors of a fab part (`ConnectorManager`) or a family (`MEPModel.ConnectorManager`). | `lib/ci_connect.py` |
| `is_joint(element)` | Pin Ends, Place Valve | `eM_Service Type` is Joint or Coupling. Empty on just-placed parts. | `ci_connect.is_joint` / `service_type` (fall back to the config's service type name) |
| breadth-first walk through joints | Pin Ends | Finds the first real part on each side, skips the MEP system's logical refs, stops after 5 joints. | `ci_connect.partners_of`, Swap Valve |
| `far_side(vconn)` | Place Valve | From a valve end, walks through joints to the neighbor part and its connector. | Swap Valve |
| `pick_condition(button, dia)` | Place Valve | Button condition whose size range holds a diameter (tries feet and inches). | Don't: place by size with `FabricationPart.Create(doc, button, d, d, level)`. |
| `fit_size(part, conn_id, dia)` | Place Valve | Steps through product-list entries until the connector size matches. | Placing by size makes it unneeded. |
| `SideFilter` + `side_for_click` | Place Valve | ISelectionFilter limited to the valve, its joints and neighbors; maps a click to the nearest side. | Swap Valve's click filter |
| `try_stretch(nb, conn_id, vfree, gap)` | Finish Swap | Stretches a straight with `AdjustEndLength`, then the `Length` dimension, both signs, in SubTransactions; keeps it only if the gap closes and nothing else disconnects. | `ci_connect.try_stretch` |
| `snapshot(element, skip_id)` | Finish Swap | Records an element's other connections, to prove a change didn't disconnect anything. | `ci_connect.snapshot` |
| `state_path()` | Finish Swap | Per-document JSON file via `script.get_document_data_file`, with a temp-folder fallback. | |

## Lessons from these tools
- Placing by button condition gives the condition's default size: place by size instead.
- `CanAdjustEndLength` is False on a connected end, and `AdjustEndLength` was refused on Chris's straights. Setting the straight's `Length` dimension keeps connector 0 fixed and moves the far end.
- Deleting the valve's joints, then placing and connecting, re-creates parts with new ids: re-find parts by walking connectors.
- Two-button workflows (Swap, then Finish Swap) need saved state between runs and are easy to run out of order. One button that does both is better.
- The MEP system shows up in `AllRefs` as a logical connector: skip `ConnectorType.Logical` and `MEPSystem` owners when walking.
