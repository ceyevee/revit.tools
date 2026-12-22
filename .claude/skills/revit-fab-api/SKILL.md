---
name: "revit-fab-api"
description: "Reference of proven Revit MEP Fabrication (FabricationPart) API patterns and gotchas for Chris's config, for any tool that places, swaps, moves, connects or reads fab parts."
---

# Revit MEP Fabrication API: what works (Revit 2023 to 2026)

Proven in Chris's Revit 2024 runs unless marked UNVERIFIED. Check the version-correct API docs for anything new.

## Placing parts
- Place by size: `FabricationPart.Create(doc, button, width, depth, levelId)`. The condition overload makes the condition's DEFAULT size (caused wrong-size valves).
- `FabricationServiceButton.IsExcluded` is True for every button in Chris's config: never filter on it. Skip `IsAHanger` and `IsStraight` when listing fittings/valves.
- Services: `config.GetAllLoadedServices()`; palettes via `PaletteCount/GetPaletteName` (fallback `GroupCount/GetGroupName`), `GetButtonCount(g)`, `GetButton(g, b)`. Reading every button is slow (~16k): cache.
- Valve list rule: palette or button name contains "valve". Projects load only their trade's services.

## Classifying parts
- Use `config.GetServiceTypeName(part.ServiceType)` (Pipework, Valve, Joint, Coupling, Weld...). `eM_Service Type` is EMPTY on new parts.
- "Pipework" covers pipes AND adapters, nipples, bolt sets, flanges, reducers, tees, plugs. Straight pipe: `isinstance(part.Location, LocationCurve)`, `IsAStraight()` as backup.
- Pipes can have 3+ connectors. Connector names: `config.GetFabricationConnectorGroup/Name(conn.GetFabricationConnectorInfo().BodyConnectorId)`; ": None" = open/unknown.
- System = the `eM_Service Abbreviation` parameter, EXACT match (always filled; fallback: first word of the service name). A system's services: name after "Group: " begins with the abbreviation plus space or "(" (DHW vs DHWR). `part.ServiceName` has NO "Mechanical Piping: " prefix. Cross-service swaps are fine if the system matches.

## Connecting and moving
- Use `connect_elements(doc, nb, nconn, vfree, log=None)` in `lib/ci_connect.py`; don't write new connect code.
- Services are coupling (grooved), joint (soldered, welded, threaded) or none (press). `AlignPartByConnectors(doc, mover, fixed, 0)` then `ConnectAndCouple(doc, a, b)` lets the service add what belongs; never add joints yourself.
- ConnectAndCouple RETURNS FALSE when parts mate directly with nothing between (cap screw set or plug to valve, reducer to press valve). Then `a.ConnectTo(b)` ONLY if the connectors coincide, face each other and match size. A real gap or mismatch is left open, the run continues, and it's listed at the end in the "Check These" window (`ci_ui.check_list`: row click = select + zoom). Never a silent ConnectTo fallback (build 22.4 went 7/18).
- Evolve "Connect Elements" acts like Revit Move: the far end can move and take everything connected, or it errors if pinned. Our method: `MoveElements` the rigid chain while still attached so Revit stretches the pipe, reject far-end movement, then connect. Disconnecting first re-creates parts with NEW ids.
- Ids change after connects: re-find parts by walking connectors (`AllRefs`, skip Logical refs and MEPSystem owners).
- Free parts (plug, cap, adapter+plug) have nothing to stretch: slide the group with `MoveElements`, then connect. Plugs can have 2 connectors with the far one open. Pinned free parts: unpin, slide, pin again.
- Lug bolt-ups added during the connect can leave a ~1/32 in gap between pipe and solder joint, both connected. Accepted; tests note it if under 1/16 in.
- Rotate: `RotateConnectedPartByConnector(doc, conn, angle)`; sign is undocumented (measured opposite to ours): rotate, measure, correct. `GetTransform()` shows roll. Align can leave a valve 90 deg off: check and correct.
- Change an end connector (free end only): `info = conn.GetFabricationConnectorInfo()`, `IsBodyConnectorLocked = False`, set `BodyConnectorId`.

## Parameters and tags
- Copy only `PMI*` parameters (String, Integer, Double, ElementId): read before deleting, write on the new part.
- Tags die with the element. Record `GetTypeId`, `OwnerViewId`, `TagHeadPosition`, `HasLeader`, `TagOrientation`, leader end/elbow, then `IndependentTag.Create(doc, typeId, viewId, Reference(newPart), leader, orientation, head)`. A leader tag's head lands away from the point given: compare against the old tag's real head.
- Use `ProductLongDescription` for part names (`Name` can be "Default").

## Version and API gotchas
- `ElementId.Value` 2024+, `IntegerValue` removed in 2026: try one, then the other.
- `FabricationPartJustification` is in `DB.Fabrication`. `GetAllFabricationBodyConnectorDefinitions` is 2026+ only. `GetTransform`, 7-arg `IndependentTag.Create`, `DB.Reference(element)` exist 2023 to 2026.
- pyRevit keeps lib modules loaded between clicks: pass `doc` in, cache per document.
- Can't automate: the Edit Part dialog, the active palette service, Evolve tools.
- Fab config is read-only: fix problems in code, not content.
- Undo: TransactionGroup + Assimilate = one undo; nest for per-item rollback. Ask Chris per tool which he wants.
