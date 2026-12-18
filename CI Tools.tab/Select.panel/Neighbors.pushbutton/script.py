# -*- coding: utf-8 -*-
__title__ = "Neighbors"
__persistentengine__ = True     # pyRevit: keep the engine for the toast
__doc__ = ("Adds the elements connected to each selected element to the selection. "
           "If a neighbor is a joint (eM_Service Type = Joint or Coupling or Coupling), keeps going through it "
           "so the pipe/fitting on its far side is selected too. Original selection is kept.")

from System.Collections.Generic import List
from pyrevit import revit, DB
import ci_ui

# ---- Settings ---------------------------------------------------------------
TITLE = "Neighbors"
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
JOINT_VALUES = ["Joint", "Coupling"]   # values of that parameter that count as joints
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
ui = ci_ui.UI(TITLE)


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def is_joint(element):
    """True if the element's JOINT_PARAM is one of JOINT_VALUES (case-insensitive)."""
    try:
        p = element.LookupParameter(JOINT_PARAM)
        if p is None or not p.HasValue:
            return False
        val = p.AsString()
        if val is None:
            val = p.AsValueString()
        return val is not None and val.strip().lower() in [v.lower() for v in JOINT_VALUES]
    except Exception:
        return False


def get_connectors(element):
    """All connectors of an element, or [] if it has none (pipes, fabrication parts, fittings, equipment)."""
    cm = None
    try:
        cm = element.ConnectorManager          # pipes, ducts, fabrication parts
    except Exception:
        cm = None
    if cm is None:
        try:
            mep = element.MEPModel             # family instances (valves, fittings, equipment)
            if mep is not None:
                cm = mep.ConnectorManager
        except Exception:
            cm = None
    if cm is None:
        return []
    return [c for c in cm.Connectors]


sel_ids = list(uidoc.Selection.GetElementIds())
if not sel_ids:
    ui.stop("Select one or more elements first")

selected = set(id_value(i) for i in sel_ids)
new_ids = {}          # id value -> ElementId (added neighbors)
open_ends = 0
no_connectors = 0
joints_passed = 0
chain_limit_hit = 0

# queue of (element, number of joints already passed through to reach it)
queue = []
for eid in sel_ids:
    e = doc.GetElement(eid)
    if e is not None:
        queue.append((e, 0))

while queue:
    e, depth = queue.pop(0)
    conns = get_connectors(e)
    if not conns:
        if depth == 0:
            no_connectors += 1
        continue
    for c in conns:
        if not c.IsConnected:
            open_ends += 1
            continue
        for ref in c.AllRefs:
            # Skip the logical link to the MEP system and anything that isn't a physical connection.
            try:
                if ref.ConnectorType == DB.ConnectorType.Logical:
                    continue
            except Exception:
                pass
            owner = ref.Owner
            if owner is None or isinstance(owner, DB.MEPSystem):
                continue
            ov = id_value(owner.Id)
            if ov == id_value(e.Id) or ov in selected or ov in new_ids:
                continue
            new_ids[ov] = owner.Id
            if is_joint(owner):
                joints_passed += 1
                if depth + 1 < MAX_JOINT_CHAIN:
                    queue.append((owner, depth + 1))   # look through the joint
                else:
                    chain_limit_hit += 1

if new_ids:
    all_ids = List[DB.ElementId](sel_ids)
    for oid in new_ids.values():
        all_ids.Add(oid)
    uidoc.Selection.SetElementIds(all_ids)

msg = ""
if joints_passed:
    msg += " {} joint(s) passed through.".format(joints_passed)
if chain_limit_hit:
    msg += " Stopped at {} joints in a row on {} run(s).".format(MAX_JOINT_CHAIN, chain_limit_hit)
if open_ends:
    msg += " {} open end(s).".format(open_ends)
if no_connectors:
    msg += " {} selected element(s) have no connectors.".format(no_connectors)

if not new_ids:
    ui.message("No new connected elements to add", msg.strip(), kind="info")
else:
    ui.toast("Added {} connected element(s)".format(len(new_ids)), msg.strip(), kind="ok")
