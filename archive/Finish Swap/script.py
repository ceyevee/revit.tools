# -*- coding: utf-8 -*-
__title__ = "Finish\nSwap"
__doc__ = ("Run after Swap Valve, once you've rotated the new valve. Unpins the elements "
           "Swap Valve pinned, then connects the other side to the new valve: a straight "
           "pipe is stretched to meet it. If that side is a fitting, or stretching would "
           "disconnect anything, it stops and tells you.")

import json
import os
import tempfile
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script

# ---- Settings ---------------------------------------------------------------
TITLE = "Finish Swap"
GAP_TOL_FT = 0.002        # connectors closer than this (feet) count as touching
LATERAL_TOL_FT = 0.01     # how far the valve may sit off the pipe's centerline
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc


def state_path():
    try:
        return script.get_document_data_file("swap_valve", "json", add_cmd_name=False)
    except Exception:
        return os.path.join(tempfile.gettempdir(), "ci_tools_swap_valve_{}.json".format(
            abs(hash(doc.Title))))


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def get_element(n):
    try:
        return doc.GetElement(DB.ElementId(n))
    except Exception:
        return None


def get_connectors(element):
    cm = None
    try:
        cm = element.ConnectorManager
    except Exception:
        cm = None
    if cm is None:
        try:
            mep = element.MEPModel
            if mep is not None:
                cm = mep.ConnectorManager
        except Exception:
            cm = None
    if cm is None:
        return []
    return sorted([c for c in cm.Connectors], key=lambda c: c.Id)


def connector_by_id(element, cid):
    for c in get_connectors(element):
        if c.Id == cid:
            return c
    return None


def inches(feet):
    return round(feet * 12.0, 3)


def snapshot(element, skip_id):
    """What every connector except skip_id is connected to (to detect new disconnects)."""
    snap = {}
    for c in get_connectors(element):
        if c.Id == skip_id:
            continue
        owners = set()
        if c.IsConnected:
            for ref in c.AllRefs:
                try:
                    if ref.ConnectorType == DB.ConnectorType.Logical:
                        continue
                except Exception:
                    pass
                if ref.Owner is not None and not isinstance(ref.Owner, DB.MEPSystem):
                    owners.add(id_value(ref.Owner.Id))
        snap[c.Id] = owners
    return snap


def connector_gap(nb, nconn_id, vfree):
    c = connector_by_id(nb, nconn_id)
    return c.Origin.DistanceTo(vfree.Origin) if c is not None else 1e9


def length_dimension(part):
    """The 'Length' dimension of a straight, or None."""
    try:
        for d in part.GetDimensions():
            if str(d.Name).strip().lower() == "length":
                return d
    except Exception:
        pass
    return None


def try_stretch(nb, nconn_id, vfree, gap):
    """Stretch the straight so its free end meets vfree. Returns (ok, why)."""
    before = snapshot(nb, nconn_id)

    def by_end_length(amount):
        c = connector_by_id(nb, nconn_id)
        try:
            if not nb.CanAdjustEndLength(c):
                raise Exception("end can't be adjusted")
        except AttributeError:
            pass
        nb.AdjustEndLength(c, amount, False)

    def by_length_dim(amount):
        d = length_dimension(nb)
        if d is None:
            raise Exception("no Length dimension")
        nb.SetDimensionValue(d, nb.GetDimensionValue(d) + amount)

    why = "stretching didn't close the gap"
    for method in (by_end_length, by_length_dim):
        for sign in (1.0, -1.0):
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                method(sign * gap)
                doc.Regenerate()
                closed = connector_gap(nb, nconn_id, vfree) <= GAP_TOL_FT
                intact = snapshot(nb, nconn_id) == before
                if closed and intact:
                    sub.Commit()
                    return True, ""
                if closed and not intact:
                    why = "stretching would disconnect the pipe from what it's attached to"
                sub.RollBack()
            except Exception as ex:
                why = str(ex).strip().split("\n")[0]
                try:
                    sub.RollBack()
                except Exception:
                    pass
    return False, why


def connect_other(nb, nconn, vfree):
    """Stretch a straight to the valve and connect. Returns (ok, message)."""
    if nconn.IsConnected:
        return False, "the pipe end is already connected."
    nconns = get_connectors(nb)
    if len(nconns) != 2:
        return False, "the element next to it isn't a straight pipe (it has {} connectors).".format(len(nconns))
    a, b = nconns
    za, zb = a.CoordinateSystem.BasisZ, b.CoordinateSystem.BasisZ
    span = b.Origin.Subtract(a.Origin)
    is_straight = (abs(za.DotProduct(zb) + 1.0) < 1e-3
                   and abs(a.Radius - b.Radius) < 1e-4
                   and span.GetLength() > 1e-6
                   and span.Normalize().CrossProduct(za).GetLength() < 1e-3)
    if not is_straight:
        return False, "the element next to it is a fitting, not a straight pipe."

    axis = nconn.CoordinateSystem.BasisZ
    delta = vfree.Origin.Subtract(nconn.Origin)
    gap = delta.DotProduct(axis)
    lateral = delta.Subtract(axis.Multiply(gap)).GetLength()
    if lateral > LATERAL_TOL_FT:
        return False, "the valve isn't in line with the pipe ({} in off). Rotate or move it.".format(inches(lateral))
    if vfree.CoordinateSystem.BasisZ.DotProduct(axis) > -0.99:
        return False, "the valve's open end isn't facing the pipe. Rotate it."
    if abs(vfree.Radius - nconn.Radius) > 1e-3:
        return False, "the valve end is {} in and the pipe is {} in.".format(
            inches(vfree.Radius * 2), inches(nconn.Radius * 2))

    if abs(gap) > GAP_TOL_FT:
        ok, why = try_stretch(nb, nconn.Id, vfree, gap)
        if not ok:
            return False, why
    fixed = connector_by_id(nb, nconn.Id)

    connected = False
    try:
        connected = DB.FabricationPart.ConnectAndCouple(doc, vfree, fixed)
    except Exception:
        connected = False
    if not connected:
        try:
            vfree.ConnectTo(fixed)
            connected = True
        except Exception:
            connected = False
    if not connected:
        return False, "the pipe now reaches the valve, but Revit wouldn't connect them."
    return True, ""


# ---- Load what Swap Valve saved ----------------------------------------------
try:
    with open(state_path(), "r") as fh:
        state = json.load(fh)
except Exception:
    state = None

if not state or state.get("doc") != doc.Title:
    forms.alert("Nothing to finish in this model. Run Swap Valve first.",
                title=TITLE, exitscript=True)

valve = get_element(state["valve"])
if valve is None:
    forms.alert("The new valve from Swap Valve is no longer in the model.",
                title=TITLE, exitscript=True)

vfree = None
for c in get_connectors(valve):
    if c.Id != state["attach_conn"]:
        vfree = c
        break

other_nb = get_element(state["other_nb"]) if state.get("other_nb") is not None else None
other_nconn = connector_by_id(other_nb, state["other_conn"]) if other_nb is not None else None

# ---- Do it, in one undo step ---------------------------------------------------
unpinned = 0
result_ok = None
result_msg = ""

try:
    with revit.Transaction(TITLE):
        # unpin everything Swap Valve pinned (other side first isn't needed - all go)
        for n in state.get("pinned", []):
            e = get_element(n)
            if e is None:
                continue
            try:
                if e.Pinned:
                    e.Pinned = False
                    unpinned += 1
            except Exception:
                pass

        if other_nb is None or other_nconn is None or vfree is None:
            result_ok = None
        elif vfree.IsConnected:
            result_ok, result_msg = None, "the valve's other end is already connected."
        else:
            result_ok, result_msg = connect_other(other_nb, other_nconn, vfree)
except Exception as ex:
    forms.alert("Nothing was changed.\n\nRevit reported:\n{}".format(str(ex).strip().split("\n")[0]),
                title=TITLE, exitscript=True)

# ---- Report --------------------------------------------------------------------
msg = "Unpinned {} element(s).".format(unpinned)
if result_ok:
    msg += "\nConnected the other side to the new valve."
    try:
        os.remove(state_path())
    except Exception:
        pass
elif result_ok is False:
    msg += "\nDidn't connect the other side: {}".format(result_msg)
    msg += "\nThe elements are unpinned so you can finish by hand."
else:
    if result_msg:
        msg += "\nNo connection made: {}".format(result_msg)
    else:
        msg += "\nThere was no other side to connect."

forms.alert(msg, title=TITLE)
