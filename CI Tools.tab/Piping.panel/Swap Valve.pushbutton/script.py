# -*- coding: utf-8 -*-
__title__ = "Swap\nValve"
__doc__ = ("Click it. With valves selected (in the model or as schedule rows) they are all swapped "
           "(one undo); with nothing selected, click the valves to swap. Pick the new valve once per "
           "system: it replaces each old one at the same size and rotation, keeps the PMI values and "
           "tags, and connects both sides (a valve with nothing connected is swapped in place). "
           "Keep clicking valves; Esc stops.")

__persistentengine__ = True     # pyRevit: keep the engine for the toasts and the "Check these" window

from System.Collections.Generic import List
import math
import os
import datetime
import traceback
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from pyrevit import revit, DB, forms, script
from pyrevit.framework import Windows, Controls, Media
import ci_valvepicker as vp
import ci_ui
import ci_connect as cx
from ci_connect import (JOINT_PARAM, SERVICE_TYPE_RULES, MAX_JOINT_CHAIN, LATERAL_TOL_FT, MAX_CHAIN,
                        id_value, get_connectors, diameter, inches, describe, get_element,
                        connector_by_id, service_type, is_joint, axis_ends, is_straight_part,
                        is_stretchable_straight, connected_ref, join, loose_group, connect_elements)

# ---- Settings ---------------------------------------------------------------
TITLE = "Swap Valve"
BUILD = "build 22.6 (new CI Tools windows: toasts, click-mode bar, Check these list)"
ABBR_PARAM = "eM_Service Abbreviation"   # the system, exactly (e.g. "CHWR")
SIZE_TOL_FT = 0.002               # diameters closer than this (feet) count as the same size
VALVE_WORD = "valve"              # a part/button with this word in its description or palette is a valve
LIST_WIDTH = 900                  # size of the plain valve list (used if the window can't open)
LIST_HEIGHT = 700
ROLL_TOL_DEG = 0.5                # rotation closer than this counts as matched
SKIP_LIST_MAX = 15                # skipped valves listed in the final message
PMI_PREFIX = "PMI"
# Joint rules, tolerances and chain limits for connecting are in lib/ci_connect.py.
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc

# The "Swap Valve Test" button runs this script with __ci_test__ set, to answer the prompts itself.
# In normal use it is None and every prompt shows as usual.
_T = globals().get("__ci_test__")
ui = ci_ui.UI(TITLE, build=BUILD)     # every message, toast and list window (lib/ci_ui.py)
last_report = {"path": None}           # the report written this run, for the Open report button


def ui_alert(msg, exitscript=False):
    if _T is not None:
        _T.setdefault("alerts", []).append(msg)
        if exitscript:
            raise SystemExit(msg)
        return
    if exitscript:
        ui.stop(msg)
    ui.message(msg)


def ui_select(items, **kwargs):
    if _T is not None:
        return _T["select"](items)
    return forms.SelectFromList.show(items, **kwargs)


def inline_pair(part):
    """A valve's two in-line ends (facing opposite ways on one axis), sorted by id. A side port,
    like the 1 in connector on a Milwaukee ML233E lug valve, is left out. None if there are none."""
    cs = get_connectors(part)
    if len(cs) == 2:
        return cs
    for i in range(len(cs)):
        for j in range(i + 1, len(cs)):
            a, b = cs[i], cs[j]
            za = a.CoordinateSystem.BasisZ
            if za.DotProduct(b.CoordinateSystem.BasisZ) > -0.99:
                continue
            off = b.Origin.Subtract(a.Origin)
            if off.Subtract(za.Multiply(off.DotProduct(za))).GetLength() <= LATERAL_TOL_FT:
                return [a, b]
    return None


def far_side(vconn):
    """Follow a valve connector outward through joints.
    Returns (neighbor, neighbor_connector, joints_on_the_way) or None."""
    joints = []
    cur = vconn
    for _ in range(MAX_JOINT_CHAIN + 1):
        nxt = None
        for ref in cur.AllRefs:
            try:
                if ref.ConnectorType == DB.ConnectorType.Logical:
                    continue
            except Exception:
                pass
            owner = ref.Owner
            if owner is None or isinstance(owner, DB.MEPSystem):
                continue
            if id_value(owner.Id) == id_value(cur.Owner.Id):
                continue
            nxt = ref
            break
        if nxt is None:
            return None
        owner = nxt.Owner
        if not is_joint(doc, owner):
            return owner, nxt, joints
        joints.append(owner)
        others = [c for c in get_connectors(owner) if c.Id != nxt.Id and c.IsConnected]
        if not others:
            return None
        cur = others[0]
    return None


def fit_size(part, conn_id, target_dia):
    """If the part's connector isn't the target size, try its product-list entries.
    Returns True if the size matches afterwards."""
    def current():
        for c in get_connectors(part):
            if c.Id == conn_id:
                return diameter(c)
        return 0.0

    if abs(current() - target_dia) <= SIZE_TOL_FT:
        return True
    try:
        if not part.IsProductList():
            return False
        original = part.ProductListEntry
        for i in range(part.GetProductListEntryCount()):
            try:
                part.ProductListEntry = i
                doc.Regenerate()
            except Exception:
                continue
            if abs(current() - target_dia) <= SIZE_TOL_FT:
                return True
        part.ProductListEntry = original
        doc.Regenerate()
    except Exception:
        pass
    return False


stretch_log = []   # one line per attempt, printed to the output window if stretching fails


# ---- Describing parts for the report --------------------------------------------------------
def _u(v):
    try:
        return unicode(v)
    except Exception:
        return str(v)


def _conn_label(c):
    try:
        cfg = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
        cid = c.GetFabricationConnectorInfo().BodyConnectorId
        return u"{}: {}".format(cfg.GetFabricationConnectorGroup(cid), cfg.GetFabricationConnectorName(cid))
    except Exception:
        return u"?"


def _partners(c):
    res = []
    if not c.IsConnected:
        return res
    for ref in c.AllRefs:
        try:
            if ref.ConnectorType == DB.ConnectorType.Logical:
                continue
        except Exception:
            pass
        o = ref.Owner
        if o is None or isinstance(o, DB.MEPSystem) or id_value(o.Id) == id_value(c.Owner.Id):
            continue
        res.append(ref)
    return res


def snapshot_lines(starts, hops=4, limit=60):
    """Describe the given elements and the parts connected to them, a few hops out."""
    seen, order, frontier = {}, [], []
    for e in starts:
        if e is not None and id_value(e.Id) not in seen:
            seen[id_value(e.Id)] = 0
            order.append(e)
            frontier.append(e)
    for hop in range(1, hops + 1):
        nxt = []
        for e in frontier:
            for c in get_connectors(e):
                for r in _partners(c):
                    o = r.Owner
                    if id_value(o.Id) not in seen and len(order) < limit:
                        seen[id_value(o.Id)] = hop
                        order.append(o)
                        nxt.append(o)
        frontier = nxt
    out = []
    for e in order:
        try:
            nm = e.Name
        except Exception:
            nm = "-"
        out.append(u"ELEMENT {}  [{}]  {}  (hops: {})".format(
            id_value(e.Id), e.Category.Name if e.Category else "-", _u(nm), seen[id_value(e.Id)]))
        try:
            out.append(u"  pinned: {}".format(e.Pinned))
        except Exception:
            pass
        out.append(u"  {}: {}".format(JOINT_PARAM, service_type(doc, e)))
        for label, attr in (("product list entry", "ProductListEntry"), ("centerline length (in)", "CenterlineLength")):
            try:
                v = getattr(e, attr)
                if "length" in label:
                    v = inches(v)
                out.append(u"  {}: {}".format(label, v))
            except Exception:
                pass
        try:
            out.append(u"  shape: {}".format("line (straight)" if isinstance(e.Location, DB.LocationCurve) else "point"))
        except Exception:
            pass
        try:
            for d in e.GetDimensions():
                nm2 = _u(d.Name)
                if "length" in nm2.lower() or "extension" in nm2.lower():
                    out.append(u"  dimension '{}': {} in".format(nm2, inches(e.GetDimensionValue(d))))
        except Exception:
            pass
        for c in get_connectors(e):
            z = c.CoordinateSystem.BasisZ
            to = [u"{}.{}".format(id_value(r.Owner.Id), r.Id) for r in _partners(c)]
            out.append(u"  connector {}: ({}, {}, {}) in | dir ({}, {}, {}) | size {} in | {} | connected to: {}".format(
                c.Id, inches(c.Origin.X), inches(c.Origin.Y), inches(c.Origin.Z),
                round(z.X, 3), round(z.Y, 3), round(z.Z, 3), inches(diameter(c)),
                _conn_label(c), u", ".join(to) if to else u"nothing"))
        out.append(u"")
    return out


# ---- Sides of the old valve -----------------------------------------------------------------
class Skip(Exception):
    """This valve is left as it was, for this reason."""


def valve_sides(old):
    conns = inline_pair(old)
    if conns is None:
        raise Skip("it doesn't have two in-line ends.")
    pair_ids = [c.Id for c in conns]
    for c in get_connectors(old):
        if c.Id not in pair_ids and c.IsConnected:
            ref = connected_ref(c)
            raise Skip("its side port is connected{}; swap it by hand.".format(
                " to " + describe(ref.Owner) if ref is not None else ""))
    sides = []
    for i, vc in enumerate(conns):
        found = far_side(vc) if vc.IsConnected else None
        if found is None:
            continue
        nb, nconn, joints = found
        label = "Side {}: {} ({} in){}".format(
            i + 1, describe(nb), inches(diameter(nconn)), "" if nb.Pinned else "  [NOT PINNED]")
        sides.append({"label": label, "nb": nb, "nconn": nconn, "joints": joints, "vc": vc, "index": i})
    return conns, sides


def classify_side(side, old):
    """'loose' (a free plug/cap group), 'pipe' (a straight that can stretch behind rigid parts) or
    'fixed' (a tee, elbow, equipment: can't move). Read only."""
    blocked = set([id_value(old.Id)] + [id_value(j.Id) for j in side["joints"]])
    group, pinned = loose_group(side["nb"], blocked)
    if group is not None:
        return "loose"          # a dead end (plug, cap...), pinned or not: it can be slid
    part, near = side["nb"], side["nconn"].Id
    for _ in range(MAX_CHAIN * 3 + 3):
        ends = axis_ends(part, near)
        if ends is None:
            return "fixed"
        if is_stretchable_straight(doc, part, near, stretch_log):
            return "pipe"
        extras = [c for c in get_connectors(part) if c.Id not in (near, ends[1].Id) and c.IsConnected]
        if extras:
            return "fixed"
        nref = connected_ref(ends[1])
        if nref is None:
            return "loose"
        part, near = nref.Owner, nref.Id
    return "fixed"


def auto_side(classes):
    """Which side to attach to: the one that can't move; never a free plug side; else the first."""
    if len(classes) == 1:
        return 0
    a, b = classes[0], classes[1]
    if a == "loose" and b != "loose":
        return 1
    if b == "loose" and a != "loose":
        return 0
    if a == "pipe" and b == "fixed":
        return 1
    return 0


# ---- Rotation: which way the old valve's stem points around the pipe ------------------------
BASIS_NAMES = ("BasisZ", "BasisY", "BasisX")


def frame_of(part):
    """The part's own axes {name: XYZ}, or None if Revit doesn't give them."""
    try:
        t = part.GetTransform()
        return dict((n, getattr(t, n)) for n in BASIS_NAMES)
    except Exception:
        return None


def across(v, axis):
    """v with its part along axis removed, as a unit vector (None if v runs along the axis)."""
    p = v.Subtract(axis.Multiply(v.DotProduct(axis)))
    n = p.GetLength()
    return p.Multiply(1.0 / n) if n > 0.5 else None


def roll_to(new_frame, old_frame, axis):
    """Angle (radians) that turns the new part about axis to match the old one, or None."""
    for n in BASIS_NAMES:
        a = across(new_frame[n], axis)
        b = across(old_frame[n], axis)
        if a is None or b is None:
            continue
        s = a.CrossProduct(b).DotProduct(axis)
        return math.atan2(s, max(-1.0, min(1.0, a.DotProduct(b))))
    return None


def turn(part, conn_id, ang):
    """Turn the part about one end's axis: as a connected part, or (nothing connected) as an element."""
    c = connector_by_id(part, conn_id)
    if c.IsConnected:
        DB.FabricationPart.RotateConnectedPartByConnector(doc, c, ang)
    else:
        DB.ElementTransformUtils.RotateElement(
            doc, part.Id, DB.Line.CreateUnbound(c.Origin, c.CoordinateSystem.BasisZ), ang)


def match_roll(part, conn_id, old_frame, log):
    """Turn the new valve about its attached end so it sits like the old one. Returns a note."""
    if old_frame is None:
        return "Rotation: Revit didn't give the old valve's axes, so it wasn't matched."
    conn = connector_by_id(part, conn_id)
    axis = conn.CoordinateSystem.BasisZ
    nf = frame_of(part)
    if nf is None:
        return "Rotation: Revit didn't give the new valve's axes, so it wasn't matched."
    ang = roll_to(nf, old_frame, axis)
    if ang is None:
        return "Rotation: couldn't compare the two valves' axes."
    log.append("Rotation: new valve is {} deg off the old one".format(round(math.degrees(ang), 2)))
    if abs(math.degrees(ang)) <= ROLL_TOL_DEG:
        return None
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        # Revit's sign for this rotation isn't documented: try it, measure, and turn back the
        # other way if it went the wrong way.
        for attempt in (ang, -2.0 * ang):
            turn(part, conn_id, attempt)
            doc.Regenerate()
            left = roll_to(frame_of(part), old_frame, connector_by_id(part, conn_id).CoordinateSystem.BasisZ)
            log.append("Rotation: turned {} deg, now {} deg off".format(
                round(math.degrees(attempt), 2), None if left is None else round(math.degrees(left), 2)))
            if left is not None and abs(math.degrees(left)) <= ROLL_TOL_DEG:
                sub.Commit()
                return None
        raise Exception("the valve didn't end up matching")
    except Exception as ex:
        try:
            sub.RollBack()
        except Exception:
            pass
        return "Rotation: couldn't match the old valve ({}).".format(str(ex).strip().split("\n")[0])


# ---- Tags on the old valve: recorded, then made again on the new valve ----------------------
def collect_tags(old):
    out, notes_ = [], []
    oid = id_value(old.Id)
    try:
        tags = list(DB.FilteredElementCollector(doc).OfClass(DB.IndependentTag))
    except Exception as ex:
        return out, ["Tags: couldn't look for tags ({}).".format(str(ex).strip().split("\n")[0])]
    for t in tags:
        try:
            ids = [id_value(x) for x in t.GetTaggedLocalElementIds()]
        except Exception:
            continue
        if oid not in ids:
            continue
        if len(ids) > 1:
            notes_.append("Tags: a tag in view {} also tags other elements; it wasn't re-created.".format(
                id_value(t.OwnerViewId)))
            continue
        info = {"type": t.GetTypeId(), "view": t.OwnerViewId, "head": t.TagHeadPosition,
                "leader": bool(t.HasLeader), "orient": t.TagOrientation, "cond": None,
                "end": None, "elbow": None, "angle": None}
        try:
            info["angle"] = t.RotationAngle
        except Exception:
            pass
        if info["leader"]:
            try:
                ref = list(t.GetTaggedReferences())[0]
                try:
                    info["cond"] = t.LeaderEndCondition
                except Exception:
                    pass
                try:
                    if t.HasLeaderElbow(ref):
                        info["elbow"] = t.GetLeaderElbow(ref)
                except Exception:
                    pass
                try:
                    if info["cond"] == DB.LeaderEndCondition.Free:
                        info["end"] = t.GetLeaderEnd(ref)
                except Exception:
                    pass
            except Exception:
                pass
        out.append(info)
    return out, notes_


def recreate_tags(part, infos):
    """Returns (made, [failure notes])."""
    made, failed = 0, []
    for info in infos:
        sub = DB.SubTransaction(doc)
        sub.Start()
        try:
            t = DB.IndependentTag.Create(doc, info["type"], info["view"], DB.Reference(part),
                                         info["leader"], info["orient"], info["head"])
            try:
                t.TagHeadPosition = info["head"]
            except Exception:
                pass
            if info["leader"]:
                try:
                    ref = list(t.GetTaggedReferences())[0]
                    if info["cond"] is not None:
                        t.LeaderEndCondition = info["cond"]
                    if info["end"] is not None:
                        t.SetLeaderEnd(ref, info["end"])
                    if info["elbow"] is not None:
                        t.SetLeaderElbow(ref, info["elbow"])
                except Exception:
                    pass
            if info["angle"]:
                try:
                    t.RotationAngle = info["angle"]
                except Exception:
                    pass
            sub.Commit()
            made += 1
        except Exception as ex:
            try:
                sub.RollBack()
            except Exception:
                pass
            failed.append("Tags: one in view {} couldn't be re-created ({}).".format(
                id_value(info["view"]), str(ex).strip().split("\n")[0]))
    return made, failed


# ---- PMI values: read from the old valve, written onto the new one ---------------------------
def read_pmi(old):
    vals = []
    try:
        for p in old.Parameters:
            try:
                name = p.Definition.Name
                if not name.startswith(PMI_PREFIX) or p.IsReadOnly or not p.HasValue:
                    continue
                st = p.StorageType
                if st == DB.StorageType.String:
                    v = p.AsString()
                    if v is None or v == "":
                        continue
                elif st == DB.StorageType.Integer:
                    v = p.AsInteger()
                elif st == DB.StorageType.Double:
                    v = p.AsDouble()
                elif st == DB.StorageType.ElementId:
                    v = p.AsElementId()
                else:
                    continue
                vals.append((name, st, v))
            except Exception:
                pass
    except Exception:
        pass
    return vals


def copy_pmi(part, values):
    copied, failed = [], []
    for name, st, v in values:
        try:
            p = part.LookupParameter(name)
            if p is None:
                failed.append("{} (the new valve doesn't have it)".format(name))
                continue
            if p.IsReadOnly:
                failed.append("{} (read-only on the new valve)".format(name))
                continue
            if p.StorageType != st:
                failed.append("{} (different value type on the new valve)".format(name))
                continue
            p.Set(v)
            copied.append(name)
        except Exception as pex:
            failed.append("{} ({})".format(name, str(pex).strip().split("\n")[0]))
    return copied, failed


# ---- Swapping one valve ----------------------------------------------------------------------
notes = []          # per valve: things worth telling (cleared for each valve)
problems = []       # per valve: connections Revit refused, left open (cleared for each valve)
level_fallback = DB.ElementId.InvalidElementId
try:
    level_fallback = doc.ActiveView.GenLevel.Id
except Exception:
    pass


def first_line(ex):
    return str(ex).strip().split("\n")[0]


class Txn(object):
    """A plain Revit transaction: rolled back (and the error passed on) if anything fails inside,
    and an error too if Revit itself rolls it back on commit."""
    def __init__(self, name):
        self.t = DB.Transaction(doc, name)
        self.name = name

    def __enter__(self):
        self.t.Start()
        return self.t

    def __exit__(self, et, ev, tb):
        if et is not None:
            try:
                if self.t.HasStarted() and not self.t.HasEnded():
                    self.t.RollBack()
            except Exception:
                pass
            return False
        self.t.Commit()
        if self.t.GetStatus() != DB.TransactionStatus.Committed:
            raise Exception("Revit undid the step '{}' (an error came up when it was saved).".format(self.name))
        return False


def swap_one(old, entry):
    """Replace one valve. Returns a result dict. Raises Skip (nothing changed) when it can't."""
    del stretch_log[:]
    del notes[:]
    del problems[:]
    res = {"old_id": id_value(old.Id), "old": describe(old), "status": None, "reason": "",
           "new_id": None, "result_ok": None, "result_msg": "", "side": "", "pmi_copied": [],
           "pmi_failed": [], "tags_made": 0, "log": stretch_log, "notes": notes, "before": [], "open": []}
    try:
        res["before"] = snapshot_lines([old])
    except Exception as ex:
        res["before"] = [u"(couldn't record the before state: {})".format(_u(ex))]

    conns, sides = valve_sides(old)
    if sides:
        classes = [classify_side(s, old) for s in sides]
        stretch_log.append("Sides: " + "; ".join("{} = {}".format(s["label"], c) for s, c in zip(sides, classes)))
        # which side to attach to: never a free plug/cap side; a fixed fitting beats a pipe
        chosen = sides[0] if len(sides) == 1 else sides[auto_side(classes)]
        res["side"] = chosen["label"]
        others = [s for s in sides if s is not chosen]
        target_dia = diameter(chosen["nconn"])
        attach_index = chosen["index"]          # same end as the old valve: keeps flow direction
    else:
        chosen, others = None, []
        target_dia = diameter(conns[0])
        attach_index = 0
        res["side"] = "nothing connected: swapped in place"
    other_nb_id = id_value(others[0]["nb"].Id) if others else None
    other_conn_id = others[0]["nconn"].Id if others else None
    joint_ids = [j.Id for s in sides for j in s["joints"]]

    level_id = DB.ElementId.InvalidElementId
    try:
        level_id = old.LevelId
    except Exception:
        pass
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        level_id = level_fallback

    pmi_values = read_pmi(old)
    tag_infos, tag_notes = collect_tags(old)
    notes.extend(tag_notes)
    old_frame = frame_of(old)
    old_mid = conns[0].Origin.Add(conns[1].Origin).Multiply(0.5)
    old_end_id = conns[0].Id
    pinned_ids = []
    cur = {"part": None, "conn": None}

    def new_valve():
        try:
            part = DB.FabricationPart.Create(doc, entry.button, target_dia, target_dia, level_id)
        except Exception as cex:
            raise Skip("the new valve isn't made in {} in ({}).".format(inches(target_dia), first_line(cex)))
        pc = inline_pair(part)
        if pc is None:
            raise Skip("the new valve doesn't have two in-line ends.")
        if not fit_size(part, pc[attach_index].Id, target_dia):
            notes.append("Size: couldn't match the {} in neighbor automatically "
                         "(new valve connector is {} in).".format(
                             inches(target_dia), inches(diameter(inline_pair(part)[attach_index]))))
        return part

    def attach(part):
        """Align the new valve's end to the neighbor and connect it."""
        mover = inline_pair(part)[attach_index]
        fixed = connector_by_id(doc.GetElement(chosen["nb"].Id), chosen["nconn"].Id)
        if fixed is None:
            raise Exception("Couldn't find the neighbor's connector after deleting the valve.")
        if not DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0):
            raise Exception("Revit couldn't align the new valve to the neighbor.")
        mover = connector_by_id(part, mover.Id)
        if not join(doc, mover, fixed, problems):
            notes.append("Placed and aligned, but couldn't connect the first side.")
        return mover.Id

    def in_place(part):
        """Nothing connected: put the new valve on the old one's axis, centered where it was."""
        old_end = connector_by_id(old, old_end_id)
        pc = inline_pair(part)
        # the new valve's far end faces the old valve's end, then it slides back by its own length
        if not DB.FabricationPart.AlignPartByConnectors(doc, pc[1], old_end, 0.0):
            raise Exception("Revit couldn't line the new valve up with the old one.")
        doc.Regenerate()
        pc = inline_pair(part)
        mid = pc[0].Origin.Add(pc[1].Origin).Multiply(0.5)
        DB.ElementTransformUtils.MoveElement(doc, part.Id, old_mid.Subtract(mid))
        doc.Regenerate()
        return inline_pair(part)[0].Id

    tg = DB.TransactionGroup(doc, TITLE)
    tg.Start()
    try:
        # a. place the new valve: attached to one side, or where the old one was
        try:
            with Txn("Swap Valve - place"):
                for s in sides:
                    nb = s["nb"]
                    try:
                        if not nb.Pinned:
                            nb.Pinned = True
                            pinned_ids.append(id_value(nb.Id))
                    except Exception as pex:
                        notes.append("Couldn't pin {}: {}".format(describe(nb), first_line(pex)))
                part = new_valve()
                if chosen is None:
                    cur["conn"] = in_place(part)
                    doc.Delete(old.Id)
                else:
                    to_delete = List[DB.ElementId]()
                    to_delete.Add(old.Id)
                    for jid in joint_ids:
                        to_delete.Add(jid)
                    doc.Delete(to_delete)
                    cur["conn"] = attach(part)
                cur["part"] = part
        except Skip:
            raise
        except Exception as ex:
            raise Skip("couldn't place the new valve: {}".format(first_line(ex)))
        res["new_id"] = id_value(cur["part"].Id)

        # b. match the old valve's rotation
        try:
            with Txn("Swap Valve - rotation"):
                rn = match_roll(cur["part"], cur["conn"], old_frame, stretch_log)
            if rn:
                notes.append(rn)
        except Exception as ex:
            notes.append("Rotation: {}".format(first_line(ex)))

        # c. unpin, copy PMI values, connect the other side, re-create tags
        with Txn("Swap Valve - connect other side"):
            for n in pinned_ids:
                e = get_element(doc, n)
                try:
                    if e is not None and e.Pinned:
                        e.Pinned = False
                except Exception:
                    pass
            part = cur["part"]
            res["pmi_copied"], res["pmi_failed"] = copy_pmi(part, pmi_values)
            other_nb = get_element(doc, other_nb_id) if other_nb_id is not None else None
            other_nconn = connector_by_id(other_nb, other_conn_id) if other_nb is not None else None
            vfree = [c for c in inline_pair(part) if c.Id != cur["conn"]][0]
            if other_nb is None or other_nconn is None:
                res["result_ok"] = None
            elif vfree.IsConnected:
                res["result_ok"], res["result_msg"] = None, "the valve's other end is already connected."
            else:
                res["result_ok"], res["result_msg"] = connect_elements(
                    doc, other_nb, other_nconn, vfree, stretch_log, problems)
            if tag_infos:
                res["tags_made"], tfail = recreate_tags(part, tag_infos)
                notes.extend(tfail)
        res["new_id"] = id_value(cur["part"].Id)

        if res["result_ok"] is False:
            tg.RollBack()
            raise Skip("the other side didn't connect: {}".format(res["result_msg"]))
        tg.Assimilate()
    except Exception:
        try:
            if tg.HasStarted() and not tg.HasEnded():
                tg.RollBack()
        except Exception:
            pass
        raise
    res["status"] = "swapped"
    return res


# ---- The valve list ------------------------------------------------------------------------
class ValveList(object):
    """The fab buttons the window can show. Reading all ~16,000 buttons of a big config is slow,
    so only the services of the systems being swapped are read, and the rest only if
    'All services' is picked."""
    def __init__(self, config):
        self.services = list(config.GetAllLoadedServices())
        self.catalog = vp.Catalog([], [x.Name for x in self.services])
        self.read = set()

    def _read(self, service):
        if service.Name in self.read:
            return
        self.read.add(service.Name)
        if _T is not None:
            _T.setdefault("read_services", []).append(service.Name)
        try:
            palette_count = service.PaletteCount          # Revit 2021+
            get_palette_name = service.GetPaletteName
        except AttributeError:
            palette_count = service.GroupCount            # older Revit versions
            get_palette_name = service.GetGroupName
        entries = []
        for g in range(palette_count):
            gname = get_palette_name(g)
            for b in range(service.GetButtonCount(g)):
                try:
                    button = service.GetButton(g, b)
                    if button.IsAHanger or button.IsStraight:
                        continue
                except Exception:
                    continue
                entries.append(vp.Entry(service.Name, gname, button.Name, g, b, button))
        self.catalog.add(entries)

    def read_names(self, names):
        for service in self.services:
            if service.Name in names:
                self._read(service)

    def read_all(self):
        for service in self.services:
            self._read(service)


PICKER_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Swap Valve" Width="1100" Height="860" FontSize="18" FontFamily="Segoe UI"
        Background="#F5F6F8" Foreground="#1D2330"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False">
  <Window.Resources>
    <SolidColorBrush x:Key="Blue" Color="#1F74C8"/>
    <SolidColorBrush x:Key="Muted" Color="#6B7585"/>
    <SolidColorBrush x:Key="Line" Color="#E4E7EC"/>
    <Style x:Key="Chip" TargetType="Border">
      <Setter Property="CornerRadius" Value="14"/>
      <Setter Property="Padding" Value="12,3"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="Background" Value="#EEF1F5"/>
    </Style>
    <Style x:Key="FlatButton" TargetType="Button">
      <Setter Property="Width" Value="150"/>
      <Setter Property="Height" Value="48"/>
      <Setter Property="Margin" Value="12,0,0,0"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" CornerRadius="8" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}" BorderThickness="{TemplateBinding BorderThickness}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Switch" TargetType="CheckBox">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="CheckBox">
            <StackPanel Orientation="Horizontal" Background="Transparent">
              <Border x:Name="track" Width="38" Height="20" CornerRadius="10" Background="#C9CED6">
                <Ellipse x:Name="knob" Width="14" Height="14" Fill="White" HorizontalAlignment="Left" Margin="3,0,0,0"/>
              </Border>
              <ContentPresenter VerticalAlignment="Center" Margin="10,0,0,0"/>
            </StackPanel>
            <ControlTemplate.Triggers>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="track" Property="Background" Value="#1F74C8"/>
                <Setter TargetName="knob" Property="HorizontalAlignment" Value="Right"/>
                <Setter TargetName="knob" Property="Margin" Value="0,0,3,0"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Row" TargetType="ListBoxItem">
      <Setter Property="Margin" Value="8,2"/>
      <Setter Property="Padding" Value="14,8"/>
      <Setter Property="HorizontalContentAlignment" Value="Stretch"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ListBoxItem">
            <Border x:Name="bd" CornerRadius="7" Background="Transparent" BorderThickness="4,0,0,0"
                    BorderBrush="Transparent" Padding="{TemplateBinding Padding}">
              <ContentPresenter/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F3F6FA"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#E8F2FD"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#1F74C8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Head" TargetType="ListBoxItem">
      <Setter Property="Focusable" Value="False"/>
      <Setter Property="IsHitTestVisible" Value="False"/>
      <Setter Property="Margin" Value="18,12,8,4"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ListBoxItem">
            <ContentPresenter/>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Background="White" BorderBrush="{StaticResource Line}" BorderThickness="0,0,0,1"
            Padding="28,18,28,16">
      <StackPanel>
        <TextBlock Text="REPLACING" FontSize="13" FontWeight="Bold" Foreground="{StaticResource Muted}"/>
        <TextBlock x:Name="t_info" FontSize="24" FontWeight="ExtraBold" Foreground="#E53935"
                   TextDecorations="Underline" TextWrapping="Wrap" Margin="0,6,0,12"/>
        <WrapPanel x:Name="p_chips"/>
      </StackPanel>
    </Border>
    <Grid DockPanel.Dock="Bottom" Margin="28,16,28,20">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Grid.Column="0" FontSize="14" Foreground="{StaticResource Muted}" VerticalAlignment="Center"
                 TextWrapping="Wrap"><Bold>Enter</Bold> places the highlighted valve  ·  <Bold>Double-click</Bold> works too  ·  <Bold>Esc</Bold> cancels</TextBlock>
      <Button Grid.Column="1" Content="Cancel" IsCancel="True" Style="{StaticResource FlatButton}"
              Background="White" Foreground="#1D2330" BorderBrush="#CFD5DE" BorderThickness="1"/>
      <Button x:Name="b_place" Grid.Column="2" Content="Place valve" IsDefault="True" Click="on_place"
              Style="{StaticResource FlatButton}" Background="{StaticResource Blue}" Foreground="White"
              BorderThickness="0"/>
    </Grid>
    <Grid Margin="28,14,28,0">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="1.3*"/>
        <ColumnDefinition Width="14"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <Border Grid.Row="0" Grid.Column="0" Height="52" CornerRadius="8" Background="White"
              BorderBrush="{StaticResource Blue}" BorderThickness="2">
        <Grid Margin="14,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="Auto"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <TextBlock Grid.Column="0" Text="&#xE721;" FontFamily="Segoe MDL2 Assets" FontSize="18"
                     Foreground="{StaticResource Muted}" VerticalAlignment="Center" Margin="0,0,12,0"/>
          <TextBlock x:Name="t_hint" Grid.Column="1" Text="Search valves...  e.g. Nibco, butterfly, BA-400"
                     Foreground="#9AA3B0" VerticalAlignment="Center" IsHitTestVisible="False" Margin="3,0,0,0"/>
          <TextBox x:Name="t_search" Grid.Column="1" Background="Transparent" BorderThickness="0"
                   VerticalAlignment="Center" TextChanged="on_change" KeyDown="on_search_key"/>
        </Grid>
      </Border>
      <Border Grid.Row="0" Grid.Column="2" Height="52" CornerRadius="8" Background="White"
              BorderBrush="#D5DAE2" BorderThickness="1" Padding="12,2,8,2">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Text="SERVICE" FontSize="11" FontWeight="Bold"
                     Foreground="{StaticResource Muted}" Margin="2,0,0,0"/>
          <ComboBox x:Name="c_service" FontSize="16" SelectionChanged="on_change" BorderThickness="0"
                    Background="White"/>
        </DockPanel>
      </Border>
      <DockPanel Grid.Row="1" Grid.Column="0" Grid.ColumnSpan="3" Margin="0,12">
        <TextBlock x:Name="t_count" DockPanel.Dock="Right" FontSize="15" Foreground="{StaticResource Muted}"
                   VerticalAlignment="Center"/>
        <CheckBox x:Name="c_all" Style="{StaticResource Switch}" FontSize="15" VerticalAlignment="Center"
                  Content="Every part, not just valves" Checked="on_change" Unchecked="on_change"/>
      </DockPanel>
      <Border Grid.Row="2" Grid.Column="0" Grid.ColumnSpan="3" CornerRadius="10" Background="White"
              BorderBrush="{StaticResource Line}" BorderThickness="1" Padding="0,6">
        <ListBox x:Name="l_items" BorderThickness="0" Background="Transparent"
                 ScrollViewer.HorizontalScrollBarVisibility="Disabled" MouseDoubleClick="on_place"/>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


def size_text(inches_value):
    """4.0 -> '4"', 2.5 -> '2.5"'."""
    try:
        v = round(float(inches_value), 3)
    except Exception:
        return u""
    if v <= 0:
        return u""
    return (u"{}".format(int(v)) if v == int(v) else u"{}".format(v)) + u'"'


class PickerWindow(forms.WPFWindow):
    """The new-valve window (build 22.2 look, Chris picked mockup v5 on 2026-12-17)."""
    def __init__(self, valve_list, recent, choices, system, info):
        forms.WPFWindow.__init__(self, PICKER_XAML, literal_string=True)
        self.valve_list = valve_list
        self.catalog = valve_list.catalog
        self.recent = recent
        self.system = system
        self.chosen = None
        self.rows = []
        self.ready = False
        self.t_info.Text = info.get("title", u"")
        for text, strong in info.get("chips", []):
            if text:
                self.p_chips.Children.Add(self._chip(text, strong))
        # the dropdown shows short names (as parts show them); full names are kept alongside
        self.services = list(choices) + [vp.ALL_SERVICES]
        shorts = [vp.short_name(x) for x in choices]
        self.c_service.ItemsSource = [x if shorts.count(x) == 1 else full
                                      for x, full in zip(shorts, choices)] + [vp.ALL_SERVICES]
        self.ready = True
        self.c_service.SelectedIndex = 0
        self.refresh()
        try:
            self.t_search.Focus()
        except Exception:
            pass

    @staticmethod
    def _brush(hex_color):
        return Media.BrushConverter().ConvertFromString(hex_color)

    def _chip(self, text, strong):
        b = Controls.Border()
        b.Style = self.FindResource("Chip")
        t = Controls.TextBlock()
        t.Text = text
        t.FontSize = 14
        if strong:
            b.Background = self._brush("#E53935")
            t.Foreground = self._brush("#FFFFFF")
            t.FontWeight = Windows.FontWeights.Bold
        else:
            t.Foreground = self._brush("#3C4656")
        b.Child = t
        return b

    def _header(self, row):
        p = Controls.StackPanel()
        p.Orientation = Controls.Orientation.Horizontal
        t = Controls.TextBlock()
        t.Text = row["title"]
        t.FontSize = 12.5
        t.FontWeight = Windows.FontWeights.Bold
        t.Foreground = self._brush("#6B7585")
        t.VerticalAlignment = Windows.VerticalAlignment.Center
        p.Children.Add(t)
        n = Controls.Border()
        n.CornerRadius = Windows.CornerRadius(9)
        n.Background = self._brush("#EEF1F5")
        n.Padding = Windows.Thickness(8, 0, 8, 1)
        n.Margin = Windows.Thickness(10, 0, 0, 0)
        c = Controls.TextBlock()
        c.Text = u"{}".format(row["count"])
        c.FontSize = 11
        c.Foreground = self._brush("#6B7585")
        n.Child = c
        p.Children.Add(n)
        item = Controls.ListBoxItem()
        item.Style = self.FindResource("Head")
        item.Content = p
        return item

    def _valve(self, row):
        g = Controls.Grid()
        for w in (Windows.GridLength.Auto, Windows.GridLength(1, Windows.GridUnitType.Star), Windows.GridLength.Auto):
            cd = Controls.ColumnDefinition()
            cd.Width = w
            g.ColumnDefinitions.Add(cd)
        dot = Controls.Border()
        dot.Width = dot.Height = 30
        dot.CornerRadius = Windows.CornerRadius(15)
        dot.Background = self._brush("#1F74C8" if row["recent"] else "#EEF1F5")
        dot.Margin = Windows.Thickness(0, 0, 14, 0)
        dot.VerticalAlignment = Windows.VerticalAlignment.Center
        mark = Controls.TextBlock()
        mark.Text = u"\u2605" if row["recent"] else u"\u25C9"
        mark.FontSize = 15
        mark.Foreground = self._brush("#FFFFFF" if row["recent"] else "#7A8699")
        mark.HorizontalAlignment = Windows.HorizontalAlignment.Center
        mark.VerticalAlignment = Windows.VerticalAlignment.Center
        dot.Child = mark
        g.Children.Add(dot)
        words = Controls.StackPanel()
        name = Controls.TextBlock()
        name.Text = row["name"]
        name.FontWeight = Windows.FontWeights.SemiBold
        name.TextTrimming = Windows.TextTrimming.CharacterEllipsis
        sub = Controls.TextBlock()
        sub.Text = row["sub"]
        sub.FontSize = 13
        sub.Foreground = self._brush("#6B7585")
        words.Children.Add(name)
        words.Children.Add(sub)
        Controls.Grid.SetColumn(words, 1)
        g.Children.Add(words)
        item = Controls.ListBoxItem()
        item.Style = self.FindResource("Row")
        item.Content = g
        # 'Enter' badge on the highlighted row
        badge = Controls.Border()
        badge.CornerRadius = Windows.CornerRadius(5)
        badge.Background = self._brush("#1F74C8")
        badge.Padding = Windows.Thickness(9, 2, 9, 3)
        badge.VerticalAlignment = Windows.VerticalAlignment.Center
        bt = Controls.TextBlock()
        bt.Text = u"Enter \u21b5"
        bt.FontSize = 12
        bt.Foreground = self._brush("#FFFFFF")
        badge.Child = bt
        bind = Windows.Data.Binding("IsSelected")
        bind.Source = item
        bind.Converter = Controls.BooleanToVisibilityConverter()
        badge.SetBinding(Windows.UIElement.VisibilityProperty, bind)
        Controls.Grid.SetColumn(badge, 2)
        g.Children.Add(badge)
        return item

    def refresh(self):
        if not self.ready:
            return
        i = self.c_service.SelectedIndex
        choice = self.services[i] if 0 <= i < len(self.services) else vp.ALL_SERVICES
        if choice == vp.ALL_SERVICES:
            self.valve_list.read_all()
        query = self.t_search.Text or u""
        valves_only = not bool(self.c_all.IsChecked)
        self.rows = vp.rows(self.catalog, self.recent, choice, self.system, query, valves_only,
                            search_services=self.services)
        self.t_hint.Visibility = Windows.Visibility.Collapsed if query else Windows.Visibility.Visible
        self.t_count.Text = vp.count_text(self.catalog, choice, query, valves_only, self.services)
        self.l_items.Items.Clear()
        for row in vp.layout(self.rows):
            self.l_items.Items.Add(self._header(row) if row["kind"] == "header" else self._valve(row))
        for i, r in enumerate(self.rows):
            if r[1] is not None:
                self.l_items.SelectedIndex = i
                self.l_items.ScrollIntoView(self.l_items.Items[i])
                break

    def on_change(self, sender, args):
        try:
            self.refresh()
        except Exception as ex:
            try:
                self.t_count.Text = u"List error: {}".format(first_line(ex))
            except Exception:
                pass

    def on_search_key(self, sender, args):
        try:
            if str(args.Key) == "Down":
                self.l_items.Focus()
        except Exception:
            pass

    def on_place(self, sender, args):
        i = self.l_items.SelectedIndex
        if i is None or i < 0 or i >= len(self.rows) or self.rows[i][1] is None:
            return
        self.chosen = self.rows[i][1]
        self.Close()


def classic_pick(catalog, service):
    """The plain grouped list, only if the window can't open."""
    grouped_all, grouped_valves = {}, {}
    lookup = {}
    for e in catalog.entries:
        if e.label in lookup:
            continue
        lookup[e.label] = e
        grouped_all.setdefault(e.service, []).append(e.label)
        if e.is_valve:
            grouped_valves.setdefault(e.service, []).append(e.label)
    for d in (grouped_all, grouped_valves):
        for k in d:
            d[k].sort()
    grouped = grouped_valves if grouped_valves else grouped_all
    other = u"<< Choose a different service >>"
    show_all = u"<< Show every part, not just valves >>"
    default = service if service in grouped else None
    while True:
        if default is not None and default in grouped:
            items = [other] + ([show_all] if grouped is not grouped_all else [])
            picked = ui_select(items + grouped[default], title="Swap Valve - {}".format(default),
                               button_name="Place", multiselect=False, width=LIST_WIDTH, height=LIST_HEIGHT)
            if not picked:
                return None
            if picked == show_all:
                grouped = grouped_all
                continue
            if picked == other:
                default = None
                continue
        else:
            picked = ui_select(grouped, title="Swap Valve - choose the new valve",
                               group_selector_title="Service", button_name="Place", multiselect=False,
                               width=LIST_WIDTH, height=LIST_HEIGHT)
            if not picked:
                return None
        return lookup.get(picked)


def choose_entry(valve_list, recent, service, info, system):
    """The new valve for one system, from the window: it lists that system's services (the
    valve's own first) with the last valve used highlighted, so Enter repeats it."""
    cat = valve_list.catalog
    valve_list.read_names(cat.services_of(system))
    choices = cat.same_system_services(service, system)
    if not choices:
        valve_list.read_all()
        choices = list(cat.services)
    if _T is not None:
        _T.setdefault("pick_systems", []).append(system)
        _T.setdefault("offered", []).append(list(choices))
        _T["picking_system"] = system
        labels = [e.label for e in cat.entries if e.service in choices]
        picked = _T["select"](labels)
        for e in cat.entries:
            if e.label == picked:
                return e, "test"
        return None, "test"
    try:
        w = PickerWindow(valve_list, recent, choices, system, info)
        w.ShowDialog()
        return w.chosen, "window"
    except Exception as ex:
        try:
            ui.toast(u"The new valve window didn't open", u"{}. Showing the plain list.".format(
                first_line(ex)), kind="warn")
        except Exception:
            pass
    return classic_pick(cat, choices[0] if choices else None), "list"


# ---- Report: only when something didn't work -------------------------------------------------
def write_report(results, skipped, modes):
    """Saves what happened to Documents\\CI Tools Snapshots. Returns the path or None."""
    L = []
    L.append(u"SWAP VALVE REPORT  {}  {}".format(BUILD, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    try:
        L.append(u"Revit {}  | model: {}".format(doc.Application.VersionNumber, doc.Title))
    except Exception:
        pass
    L.append(u"New valves: {}  | picked by: {}".format(
        u"; ".join(u"{} -> {}".format(k or u"?", e.label) for k, e in sorted(chosen.items()) if e) or u"-",
        u", ".join(modes) or u"-"))
    L.append(u"Rules: {}".format(SERVICE_TYPE_RULES))
    L.append(u"Swapped: {}  | skipped: {}".format(len(results), len(skipped)))
    L.append(u"")
    for r in list(results) + list(skipped):
        if r["status"] == "swapped" and not r["notes"] and not r["pmi_failed"] and not r.get("open"):
            continue
        L.append(u"=== {} {}: {} ===".format(r["status"].upper(), r["old_id"], _u(r["old"])))
        if r.get("reason"):
            L.append(u"Reason: " + _u(r["reason"]))
        if r.get("result_msg"):
            L.append(u"Other side: " + _u(r["result_msg"]))
        L.append(u"Attach side: " + _u(r.get("side", u"")))
        if r.get("new_name"):
            L.append(u"New valve: " + _u(r["new_name"]))
        L.extend(u"Note: " + _u(x) for x in r["notes"])
        L.extend(u"LEFT OPEN: {} ({}) ids {}".format(_u(p["what"]), _u(p["why"]), p["ids"])
                 for p in r.get("open") or [])
        if r["pmi_failed"]:
            L.append(u"PMI not copied: " + u"; ".join(_u(x) for x in r["pmi_failed"]))
        L.append(u"--- log")
        L.extend(_u(x) for x in r["log"])
        L.append(u"--- before")
        L.extend(r.get("before") or [])
        if r.get("after"):
            L.append(u"--- after")
            L.extend(r["after"])
        L.append(u"")
    if _T is not None:
        _T.setdefault("reports", []).append(L)
        _T["report"] = L
        return None
    try:
        folder = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots")
        if not os.path.isdir(folder):
            os.makedirs(folder)
        path = os.path.join(folder, "{} SwapValve report.txt".format(
            datetime.datetime.now().strftime("%Y%m%d %H%M%S")))
        f = open(path, "wb")
        try:
            f.write(u"\r\n".join(L).encode("utf-8"))
        finally:
            f.close()
        return path
    except Exception:
        return None


# ---- Main -----------------------------------------------------------------------------------
# Click the button:
#   - valves selected (in the model or as schedule rows): they are swapped together (one undo),
#     the new-valve window opens once per system; then click more valves to keep going.
#   - nothing selected: straight into clicking valves; the window opens the first time each
#     system comes up. Each click is its own undo step. Esc stops.
def is_fab_valve(e):
    """A fab part with two in-line ends (a side port is fine) that is a valve: service type
    'Valve', or 'valve' in its product description (every fab part's Name is just 'Default')."""
    if not isinstance(e, DB.FabricationPart) or inline_pair(e) is None or is_straight_part(e) is True:
        return False
    if (service_type(doc, e) or "").strip().lower() == "valve":
        return True
    return VALVE_WORD in describe(e).lower()


def system_key(e):
    """The valve's system, exactly: eM_Service Abbreviation (e.g. CHWR), else from the service name."""
    v = u""
    try:
        p = e.LookupParameter(ABBR_PARAM)
        v = (p.AsString() or u"") if p is not None else u""
    except Exception:
        v = u""
    if not v.strip():
        try:
            v = e.ServiceAbbreviation or u""
        except Exception:
            v = u""
    if not v.strip():
        try:
            v = vp.system_of(e.ServiceName or u"")
        except Exception:
            v = u""
    return v.strip().upper()


def in_schedule():
    """Revit can't click elements in a schedule view, so the keep-clicking step is skipped there."""
    if _T is not None:
        return bool(_T.get("schedule"))
    try:
        return doc.ActiveView.ViewType == DB.ViewType.Schedule
    except Exception:
        return False


selected = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
selected = [e for e in selected if e is not None]
valves = [e for e in selected if is_fab_valve(e)]
if not valves and len(selected) == 1 and isinstance(selected[0], DB.FabricationPart) \
        and inline_pair(selected[0]) is not None and not is_straight_part(selected[0]):
    valves = list(selected)     # one inline part picked on purpose (a valve without "valve" in its name)
ignored = len(selected) - len(valves) if valves else 0
SCHEDULE = in_schedule()
if not valves and SCHEDULE:
    ui_alert("Select the valve rows in the schedule first, or start Swap Valve in a model view "
             "to click valves one by one.", exitscript=True)
BATCH = len(valves) > 1

config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    ui_alert("No fabrication configuration is loaded in this model.", exitscript=True)
valve_list = ValveList(config)
if not valve_list.services:
    ui_alert("No fabrication services are loaded.", exitscript=True)

state = {"recent": vp.load_recent() if _T is None else list(_T.get("recent") or [])}
chosen = {}          # system -> the new valve picked for it (None: window cancelled in the batch)
modes = []           # how each new valve was picked (for the report)
results, skipped, new_ids = [], [], []


def home_service_of(vs):
    """The service most of these valves are in (as the part shows it)."""
    counts = {}
    for v in vs:
        try:
            counts[v.ServiceName] = counts.get(v.ServiceName, 0) + 1
        except Exception:
            pass
    if not counts:
        return None
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def entry_for(vs, sysname, remember_cancel):
    """The new valve for this system: picked once per run, then reused."""
    if chosen.get(sysname) is not None:
        return chosen[sysname]
    home = home_service_of(vs)
    if len(vs) > 1:
        info = {"title": u"{} {} VALVES".format(len(vs), sysname or u"").replace(u"  ", u" ").upper(),
                "chips": [(sysname, True), (u"mostly {}".format(home) if home else u"", False),
                          (u"each placed at its own size", False)]}
    else:
        size = size_text(max([inches(diameter(c)) for c in inline_pair(vs[0]) or []] or [0]))
        info = {"title": (_u(describe(vs[0])) + (u"  \u00b7  " + size if size else u"")).upper(),
                "chips": [(sysname, True), (home or u"", False)]}
    e, mode = choose_entry(valve_list, state["recent"], home, info, sysname)
    if e is not None:
        chosen[sysname] = e
        modes.append(mode)
        state["recent"] = vp.add_recent(state["recent"], e)
    elif remember_cancel:
        chosen[sysname] = None
    return e


def swap_and_record(v):
    """Swap one valve with the new valve picked for its system; file the outcome."""
    old_id = id_value(v.Id)
    old = get_element(doc, old_id)
    rec = {"old_id": old_id, "old": describe(v), "status": "skipped", "reason": "", "log": [],
           "notes": [], "pmi_failed": [], "pmi_copied": [], "side": "", "before": [], "open": []}
    if old is None:
        rec["reason"] = "it no longer exists (an earlier swap replaced it)."
        skipped.append(rec)
        return rec
    sysname = system_key(old)
    entry = chosen.get(sysname)
    if entry is None:
        rec["reason"] = "no new valve was picked for {}.".format(sysname or "its system")
        skipped.append(rec)
        return rec
    if entry.system and sysname not in ("", entry.system):
        rec["reason"] = "it's on {}, and the new valve is {}.".format(sysname, entry.system)
        skipped.append(rec)
        return rec
    # test hook: the Swap Valve Test makes this valve's connects after the first one fail
    fail = _T.get("fail_other_side") if _T is not None else None
    cx.test_fail_joins(2 if fail and old_id in fail else None)
    try:
        r = swap_one(old, entry)
        r["log"], r["notes"], r["open"] = list(stretch_log), list(notes), list(problems)
        r["new_name"] = entry.name
        results.append(r)
        if r["new_id"] is not None:
            new_ids.append(r["new_id"])
        return r
    except Skip as sk:
        rec["reason"] = str(sk)
        rec["log"], rec["notes"] = list(stretch_log), list(notes)
    except SystemExit:
        raise
    except Exception as ex:
        rec["reason"] = "unexpected error: {}".format(first_line(ex))
        rec["log"] = list(stretch_log) + traceback.format_exc().split("\n")
        rec["notes"] = list(notes)
    skipped.append(rec)
    return rec


def single_message(r):
    msg = "Placed: {}".format(r.get("new_name", ""))
    if r["result_ok"] == cx.OPEN:
        msg += "\nOther side LEFT OPEN: " + r["result_msg"]
    elif r["result_ok"]:
        msg += "\nConnected the other side. " + r["result_msg"]
    elif r["result_msg"]:
        msg += "\nNo connection made on the other side: {}".format(r["result_msg"])
    elif r.get("side", "").startswith("nothing connected"):
        msg += "\nNothing was connected to it, so it was swapped in place."
    else:
        msg += "\nThere was no other side to connect."
    if r["pmi_copied"] or r["pmi_failed"]:
        msg += "\nPMI values copied ({}): {}".format(len(r["pmi_copied"]), ", ".join(r["pmi_copied"]) or "none")
        if r["pmi_failed"]:
            msg += "\nPMI values NOT copied: " + "; ".join(r["pmi_failed"])
    if r["tags_made"]:
        msg += "\nTags re-created: {}".format(r["tags_made"])
    if r["notes"]:
        msg += "\n\n" + "\n".join(r["notes"])
    if r.get("open"):
        msg += "\n\nThe connection(s) left open are listed in the window that opens next: " \
               "click one to select and zoom to it."
    return msg


def summary(rs, sk, ign, clicked):
    done = sum(1 for r in rs if r["status"] == "swapped")
    total = len(rs) + len(sk)
    msg = "Swapped {} of {} valve(s){}.".format(done, total, " you clicked" if clicked else "")
    names = []
    for r in rs:
        if r.get("new_name") and r["new_name"] not in names:
            names.append(r["new_name"])
    if names:
        msg += "\nNew valve: " + "; ".join(names)
    msg += "\nPMI values copied: {}. Tags re-created: {}.".format(
        sum(len(r["pmi_copied"]) for r in rs), sum(r.get("tags_made", 0) for r in rs))
    if ign:
        msg += "\nIgnored {} selected element(s) that aren't valves.".format(ign)
    msg += "\nEach valve is its own undo step." if clicked else "\nOne Ctrl+Z undoes them all."
    if sk:
        msg += "\n\nSkipped {} (left as they were, now selected):".format(len(sk))
        for x in sk[:SKIP_LIST_MAX]:
            msg += "\n- {} (id {}): {}".format(x["old"], x["old_id"], x["reason"])
        if len(sk) > SKIP_LIST_MAX:
            msg += "\n- ...and {} more (see the report)".format(len(sk) - SKIP_LIST_MAX)
    n_open = sum(len(r.get("open") or []) for r in rs)
    if n_open:
        msg += "\n\n{} connection(s) Revit wouldn't make were left open. They're listed in the " \
               "window that opens next: click one to select and zoom to it.".format(n_open)
    issues = [r for r in rs if r["notes"] or r["pmi_failed"]]
    if issues:
        msg += "\n\n{} swapped valve(s) have notes in the report.".format(len(issues))
    return msg


def has_trouble(rs, sk):
    return bool(sk) or any(r["status"] != "swapped" or r["notes"] or r["pmi_failed"] or r.get("open")
                           for r in rs)


def report_for(rs, sk):
    """Writes a report when something needs a look; returns the line to add to the message."""
    if not has_trouble(rs, sk):
        return ""
    for r in rs:
        if r["status"] != "swapped" or r["notes"]:
            try:
                r["after"] = snapshot_lines([e for e in [get_element(doc, r["new_id"])] if e is not None])
            except Exception:
                pass
    rp = write_report(rs, sk, modes)
    last_report["path"] = rp or last_report["path"]
    return "\n\nReport saved (send it to Claude if something is off):\n" + rp if rp else ""


def problem_lines(rs, sk, link):
    """One line per connection left open and per valve not swapped, each with link(ids): a
    clickable link that selects and zooms to those parts. Empty when nothing needs a look."""
    out = []
    for r in rs:
        for p in r.get("open") or []:
            out.append(u"- **Left open:** {} ({}). New valve id {}. {}".format(
                _u(p["what"]), _u(p["why"]), r.get("new_id"), link(p["ids"] or [r.get("new_id")])))
    for x in sk:
        here = get_element(doc, x["old_id"]) is not None
        out.append(u"- **Not swapped:** {} (id {}): {} {}".format(
            _u(x["old"]), x["old_id"], _u(x["reason"]), link([x["old_id"]]) if here else u"(gone)"))
    return out


def problem_rows(rs, sk):
    """The same items as problem_lines, as rows of the "Check these" window (lib/ci_ui.py)."""
    rows = []
    for r in rs:
        for p in r.get("open") or []:
            rows.append({"kind": "err", "badge": u"Left open", "title": _u(p["what"]),
                         "detail": u"{} New valve id {}.".format(_u(p["why"]), r.get("new_id")),
                         "ids": [n for n in (p["ids"] or [r.get("new_id")]) if n is not None]})
    for x in sk:
        here = get_element(doc, x["old_id"]) is not None
        rows.append({"kind": "warn", "badge": u"Not swapped", "title": _u(x["old"]),
                     "detail": u"{} Id {}.{}".format(_u(x["reason"]), x["old_id"], u"" if here else u" (gone)"),
                     "ids": [x["old_id"]] if here else []})
    return rows


def show_problem_list(rs, sk):
    """At the end of the run: the "Check these" window (stays open, can be moved, doesn't block
    Revit) listing what needs a look; clicking a row selects and zooms to those parts."""
    if _T is not None:
        _T["problem_list"] = problem_lines(rs, sk, lambda ids: u"[link {}]".format(ids))
        return
    try:
        rows = problem_rows(rs, sk)
        if rows:
            ui.check_list(u"{} item(s) to check".format(len(rows)), rows, report=last_report["path"])
    except Exception as ex:
        show(u"Couldn't open the list of things to check ({}). See the report.".format(first_line(ex)), False)


def show(msg, quiet):
    """quiet: a notification that doesn't need a click; otherwise an OK box."""
    if _T is not None:
        _T.setdefault("shown", []).append(msg)
        _T.setdefault("shown_quiet", []).append(bool(quiet))
        return
    if quiet:
        ui.toast(msg, kind="ok")
        return
    if last_report["path"] and last_report["path"] in msg:
        if ui.message(msg, kind="warn", buttons=[u"Open report", u"OK"]) == u"Open report":
            ui.open_path(last_report["path"])
        return
    ui.message(msg, kind="warn")


# ---- 1. The selected valves -----------------------------------------------------------------
if valves:
    order, groups = [], {}
    for v in valves:
        k = system_key(v)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(v)
    for k in order:                     # every question first, then one wait
        entry_for(groups[k], k, True)
    if not any(chosen.get(k) for k in order):
        if _T is not None:
            _T["final"] = "no valve picked"
            raise SystemExit("no valve picked")
        script.exit()
    outer = None
    if BATCH:
        outer = DB.TransactionGroup(doc, "{} ({} valves)".format(TITLE, len(valves)))
        outer.Start()
    try:
        for v in valves:
            swap_and_record(v)
    finally:
        if outer is not None:
            try:
                if outer.HasStarted() and not outer.HasEnded():
                    outer.Assimilate()
            except Exception:
                pass
    trouble1 = has_trouble(results, skipped)
    if BATCH:
        msg1 = summary(results, skipped, ignored, False)
    elif results:
        msg1 = single_message(results[0])
    else:
        msg1 = "Nothing was changed: {}".format(skipped[0]["reason"] if skipped else "")
    msg1 += report_for(list(results), list(skipped))
    if not SCHEDULE:
        msg1 += "\n\nClick more valves to keep swapping (Esc when done)."
    show(msg1, quiet=not trouble1)


# ---- 2. Keep clicking valves (not in a schedule) ---------------------------------------------
class NextValveFilter(ISelectionFilter):
    """Only fab valves, and not ones this run already placed."""
    def AllowElement(self, e):
        try:
            return id_value(e.Id) not in new_ids and is_fab_valve(e)
        except Exception:
            return False

    def AllowReference(self, r, p):
        return False


def pick_next():
    """The next valve clicked, or None when done (Esc)."""
    if _T is not None:
        # clicks from the test button go through the same filter a real click does
        queue = _T.get("loop_ids") or []
        while queue:
            e = doc.GetElement(DB.ElementId(queue.pop(0)))
            if e is not None and NextValveFilter().AllowElement(e):
                return e
            _T.setdefault("refused_clicks", []).append(describe(e) if e is not None else u"(gone)")
        return None
    done = len([r for r in results if r["status"] == "swapped"])
    using = u"; ".join(u"{} -> {}".format(k or u"?", e.name) for k, e in sorted(chosen.items()) if e)
    if done:
        prompt = u"Swapped {}. Click the next valve to swap ({})  -  Esc when done".format(done, using)
    else:
        prompt = u"Click a valve to swap  -  Esc when done"
    try:
        ref = uidoc.Selection.PickObject(ObjectType.Element, NextValveFilter(), prompt)
        return doc.GetElement(ref.ElementId)
    except Exception:
        return None     # Esc, or the pick was interrupted


def swap_toast(rec):
    """A toast after each clicked swap (closes itself; a connection left open stays until clicked)."""
    name = _u(rec.get("new_name") or u"")
    if rec.get("open"):
        ui.toast(u"Swapped, but a side was left open", name + u"\nIt's listed when you finish (Esc).", kind="err")
    elif rec["notes"] or rec["pmi_failed"]:
        ui.toast(u"Swapped (with notes)", name + u"\nThe notes are in the report when you finish.", kind="ok")
    else:
        ui.toast(u"Swapped", name, kind="ok")


n_res, n_skip = len(results), len(skipped)
looped = 0
if not SCHEDULE:
    bar = ui.click_bar(u"Click a valve") if _T is None else None
    try:
        while True:
            nxt = pick_next()
            if nxt is None:
                break
            sysname = system_key(nxt)
            if entry_for([nxt], sysname, False) is None:
                continue                    # window cancelled: click another valve, or Esc
            looped += 1
            rec = swap_and_record(nxt)      # automatic: auto side, matched rotation; own undo step
            if rec["status"] == "skipped":
                show(u"Not swapped: {}\n{}".format(rec["old"], rec["reason"]), quiet=False)
            elif _T is None:
                swap_toast(rec)
            if bar is not None:
                bar.update(len([r for r in results[n_res:] if r["status"] == "swapped"]),
                           _u(rec.get("new_name") or u"") if rec["status"] == "swapped" else None)
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
    finally:
        if bar is not None:
            bar.close()
    if looped:
        r2, s2 = results[n_res:], skipped[n_skip:]
        show(summary(r2, s2, 0, True) + report_for(r2, s2), quiet=not has_trouble(r2, s2))

# remember the new valves for next time (highlighted in the window)
if results and _T is None:
    vp.save_recent(state["recent"])

# selection: skipped valves (to fix by hand), otherwise the new valves
try:
    sel = [x["old_id"] for x in skipped if get_element(doc, x["old_id"]) is not None] or new_ids
    uidoc.Selection.SetElementIds(List[DB.ElementId]([DB.ElementId(n) for n in sel]))
except Exception:
    pass

# anything left open or not swapped: one list to click through, in a window that doesn't block Revit
if any(r.get("open") for r in results) or skipped:
    show_problem_list(results, skipped)

if _T is not None:
    _T["final"] = (_T.get("shown") or [""])[-1]
    _T["results"] = results
    _T["skipped"] = skipped
    _T["looped"] = looped
