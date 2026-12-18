# -*- coding: utf-8 -*-
__title__ = "Pin\nEnds"
__doc__ = ("Select the element(s) you plan to replace (e.g. a valve), then click. "
           "Pins the first non-joint element on each side, looking through joints "
           "(eM_Service Type = Joint or Coupling or Coupling). The selected elements and the joints are NOT pinned.")

from pyrevit import revit, DB, forms

# ---- Settings ---------------------------------------------------------------
TITLE = "Pin Ends"
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
JOINT_VALUES = ["Joint", "Coupling"]   # values of that parameter that count as joints
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc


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
    """All connectors of an element, or [] if it has none."""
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
    forms.alert("Select the element(s) you plan to replace first (for example a valve).",
                title=TITLE, exitscript=True)

selected = set(id_value(i) for i in sel_ids)
visited = set(selected)          # never walk into the selection again
to_pin = {}                      # id value -> element
joints_passed = 0
chain_limit_hit = 0

queue = []
for eid in sel_ids:
    e = doc.GetElement(eid)
    if e is not None:
        queue.append((e, 0))

while queue:
    e, depth = queue.pop(0)
    for c in get_connectors(e):
        if not c.IsConnected:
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
            if ov in visited:
                continue
            visited.add(ov)
            if is_joint(owner):
                joints_passed += 1
                if depth + 1 < MAX_JOINT_CHAIN:
                    queue.append((owner, depth + 1))   # look through the joint, don't pin it
                else:
                    chain_limit_hit += 1
            else:
                to_pin[ov] = owner                      # first real element: pin it, stop here

if not to_pin:
    forms.alert("No elements found to pin. The selection may have open ends or only joints "
                "around it.", title=TITLE, exitscript=True)

pinned = 0
already = 0
failed = []

with revit.Transaction(TITLE):
    for e in to_pin.values():
        try:
            if e.Pinned:
                already += 1
            else:
                e.Pinned = True
                pinned += 1
        except Exception as ex:
            failed.append((e, str(ex).strip().split("\n")[0]))

msg = "Pinned {}.".format(pinned)
if already:
    msg += " {} already pinned.".format(already)
if joints_passed:
    msg += " {} joint(s) passed through (not pinned).".format(joints_passed)
if chain_limit_hit:
    msg += " Stopped at {} joints in a row on {} run(s).".format(MAX_JOINT_CHAIN, chain_limit_hit)
if failed:
    msg += " {} could not be pinned.".format(len(failed))

if failed:
    from pyrevit import script
    output = script.get_output()
    output.print_md("### Could not be pinned")
    for e, reason in failed:
        try:
            ref = output.linkify(e.Id)
        except Exception:
            ref = "ID {}".format(id_value(e.Id))
        output.print_md("- {}: {}".format(ref, reason))
    forms.alert(msg + "\n\nDetails are in the output window.", title=TITLE)
else:
    try:
        forms.toast(msg, title=TITLE)
    except Exception:
        pass
