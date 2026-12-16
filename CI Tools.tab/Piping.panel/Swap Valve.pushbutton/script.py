# -*- coding: utf-8 -*-
__title__ = "Swap\nValve"
__doc__ = ("Select the OLD valve (or many valves), then click. Pick the new valve once: it replaces each "
           "old one at the same size and rotation, keeps the PMI values and tags, and connects both "
           "sides (a straight pipe is stretched; a plug or cap is slid onto the new valve). After one valve, "
           "click the next valves to keep swapping (Esc stops).\n"
           "Shift+click: use the last valve again, no window. Ctrl+click: the old full list.")

from System.Collections.Generic import List
import math
import os
import datetime
import traceback
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, DB, forms, script
import ci_valvepicker as vp

# ---- Settings ---------------------------------------------------------------
TITLE = "Swap Valve"
BUILD = "build 21.1 (many valves at once; new picker; matches rotation; plugs and caps follow; tags re-created)"
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
# What to do with a part of each service type that sits between the valve and the pipe/fitting:
#   "delete"       - auto-generated joint: deleted on both sides (Revit re-adds it when connecting)
#   "attach-keep"  - deleted on the far side, kept on the side you attach to
#   "keep"         - a real part (coupling, adapter, flange): left in place and moved like any part
SERVICE_TYPE_RULES = {"Joint": "delete", "Coupling": "keep"}
JOINT_VALUES = [k for k, v in SERVICE_TYPE_RULES.items() if v in ("delete", "attach-keep")]
KEEP_VALUES = [k for k, v in SERVICE_TYPE_RULES.items() if v == "attach-keep"]
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
SIZE_TOL_FT = 0.002               # diameters closer than this (feet) count as the same size
VALVE_WORD = "valve"              # the list shows only palettes/buttons with this word in the name
LIST_WIDTH = 900                  # size of the old (Ctrl+click) valve list window
LIST_HEIGHT = 700
ROTATE_STEP_DEG = 45              # each Rotate click turns the valve by this much
ROLL_TOL_DEG = 0.5                # rotation closer than this counts as matched
GAP_TOL_FT = 0.002                # connectors closer than this (feet) count as touching
LATERAL_TOL_FT = 0.01             # how far the valve may sit off the pipe's centerline
STRAIGHT_TYPES = ["Pipework"]     # service type values that are stretchable straight pipe
MAX_CHAIN = 6                     # most fixed-length parts (adapter, flange, joint) to move
LOOSE_MAX_PARTS = 6               # a free group (plug, cap, nipple...) bigger than this isn't slid
SKIP_LIST_MAX = 15                # skipped valves listed in the final message
PMI_PREFIX = "PMI"
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc

# The "Swap Valve Test" button runs this script with __ci_test__ set, to answer the prompts itself.
# In normal use it is None and every prompt shows as usual.
_T = globals().get("__ci_test__")


def ui_alert(msg, exitscript=False):
    if _T is not None:
        _T.setdefault("alerts", []).append(msg)
        if exitscript:
            raise SystemExit(msg)
        return
    forms.alert(msg, title=TITLE, exitscript=exitscript)


def ui_select(items, **kwargs):
    if _T is not None:
        return _T["select"](items)
    return forms.SelectFromList.show(items, **kwargs)


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def is_joint(element):
    """True if the element's service type (see service_type) is one of JOINT_VALUES."""
    val = service_type(element)
    return val is not None and val.strip().lower() in [v.lower() for v in JOINT_VALUES]


def get_connectors(element):
    """All connectors of an element, or [] if it has none."""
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


def diameter(conn):
    """Connector diameter in feet (0 if it can't be read)."""
    try:
        return conn.Radius * 2.0
    except Exception:
        try:
            return conn.Width
        except Exception:
            return 0.0


def inches(feet):
    return round(feet * 12.0, 3)


def describe(element):
    """Readable name: a fab part's product description (its Name is often just 'Default')."""
    name = ""
    try:
        name = element.ProductLongDescription or ""
    except Exception:
        name = ""
    if not name.strip():
        try:
            name = element.Name
        except Exception:
            name = ""
    if name and name.strip() and name.strip() != "Default":
        return name.strip()
    cat = element.Category.Name if element.Category else "element"
    return "{} {}".format(cat, name).strip()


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
        if not is_joint(owner):
            return owner, nxt, joints
        joints.append(owner)
        others = [c for c in get_connectors(owner) if c.Id != nxt.Id and c.IsConnected]
        if not others:
            return None
        cur = others[0]
    return None


def pick_condition(button, dia_ft):
    """Index of the button condition whose size range contains dia_ft (feet, then inches)."""
    unrestricted = None
    try:
        count = button.ConditionCount
    except Exception:
        return 0
    for i in range(count):
        try:
            if button.IsUnrestrictedCondition(i) and unrestricted is None:
                unrestricted = i
        except Exception:
            pass
        try:
            lo = button.GetConditionLowerValue(i)
            hi = button.GetConditionUpperValue(i)
        except Exception:
            continue
        for d in (dia_ft, dia_ft * 12.0):
            if lo - 1e-6 <= d < hi + 1e-6:
                return i
    return unrestricted if unrestricted is not None else 0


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


def get_element(n):
    try:
        return doc.GetElement(DB.ElementId(n))
    except Exception:
        return None


def connector_by_id(element, cid):
    for c in get_connectors(element):
        if c.Id == cid:
            return c
    return None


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


stretch_log = []   # one line per attempt, printed to the output window if stretching fails


def try_stretch(nb, nconn_id, vfree, gap):
    """Stretch the straight so its free end meets vfree. Returns (ok, why)."""
    before = snapshot(nb, nconn_id)

    # what we know about this pipe, for the log
    try:
        stretch_log.append("Pipe: {} | product list entry: {} | centerline length: {} in | "
                           "gap to close: {} in".format(
                               describe(nb), nb.ProductListEntry,
                               inches(nb.CenterlineLength), inches(gap)))
    except Exception as ex:
        stretch_log.append("Pipe info unavailable: {}".format(ex))

    def by_end_length(amount):
        c = connector_by_id(nb, nconn_id)
        try:
            can = nb.CanAdjustEndLength(c)
        except AttributeError:
            can = True
        if not can:
            raise Exception("CanAdjustEndLength says this end can't be adjusted")
        nb.AdjustEndLength(c, amount, False)

    def by_length_dim(amount):
        d = length_dimension(nb)
        if d is None:
            raise Exception("no Length dimension on this part")
        # a straight at its default length stays on 'Auto'; set the option first
        try:
            lp = nb.LookupParameter("Length Option")
            if lp is not None and not lp.IsReadOnly:
                lp.Set("Value")
        except Exception:
            pass
        nb.SetDimensionValue(d, nb.GetDimensionValue(d) + amount)
        doc.Regenerate()
        # Revit may keep the valve-side end fixed and move the far end instead. If the far end
        # is free, slide the whole pipe so the valve-side end meets the target and the far end
        # is back where it started.
        c = connector_by_id(nb, nconn_id)
        rem = vfree.Origin.Subtract(c.Origin)
        if rem.GetLength() > GAP_TOL_FT:
            if all(not x.IsConnected for x in get_connectors(nb) if x.Id != nconn_id):
                DB.ElementTransformUtils.MoveElement(doc, nb.Id, rem)
                doc.Regenerate()
                stretch_log.append("    slid the pipe {} in to bring its end to the target".format(
                    inches(rem.GetLength())))

    def make_ext(dim_name):
        def by_extension(amount):
            d = None
            try:
                for x in nb.GetDimensions():
                    if str(x.Name).strip().lower() == dim_name.lower():
                        d = x
                        break
            except Exception:
                d = None
            if d is None:
                raise Exception("no '{}' dimension on this part".format(dim_name))
            nb.SetDimensionValue(d, nb.GetDimensionValue(d) + amount)
        return by_extension

    why = "stretching didn't close the gap"
    for label, method in (("AdjustEndLength", by_end_length),
                          ("Left Extension", make_ext("Left Extension")),
                          ("Right Extension", make_ext("Right Extension")),
                          ("Length dimension", by_length_dim)):
        for sign in (1.0, -1.0):
            tag = "{} {}{} in".format(label, "+" if sign > 0 else "-", inches(abs(gap)))
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                method(sign * gap)
                doc.Regenerate()
                remaining = connector_gap(nb, nconn_id, vfree)
                closed = remaining <= GAP_TOL_FT
                intact = snapshot(nb, nconn_id) == before
                stretch_log.append("{}: gap now {} in, other connections intact: {}".format(
                    tag, inches(remaining), intact))
                if closed and intact:
                    sub.Commit()
                    return True, ""
                if closed and not intact:
                    why = "stretching would disconnect the pipe from what it's attached to"
                sub.RollBack()
            except Exception as ex:
                msg = str(ex).strip().split("\n")[0]
                stretch_log.append("{}: {}".format(tag, msg))
                why = msg
                try:
                    sub.RollBack()
                except Exception:
                    pass
    return False, why


def log_part(label, part):
    """Add a description of a part and its connectors to the log (printed if connecting fails)."""
    try:
        sp = None
        try:
            p = part.LookupParameter(JOINT_PARAM)
            sp = p.AsString() if p is not None else None
        except Exception:
            pass
        cat = part.Category.Name if part.Category else "no category"
        stretch_log.append("{}: {} | category: {} | {}: {} | product list entry: {}".format(
            label, describe(part), cat, JOINT_PARAM, sp,
            getattr(part, "ProductListEntry", "n/a")))
        for c in get_connectors(part):
            z = c.CoordinateSystem.BasisZ
            stretch_log.append("    connector {}: origin ({}, {}, {}) in | direction ({}, {}, {}) | "
                               "size {} in | connected: {}".format(
                                   c.Id, inches(c.Origin.X), inches(c.Origin.Y), inches(c.Origin.Z),
                                   round(z.X, 3), round(z.Y, 3), round(z.Z, 3),
                                   inches(diameter(c)), c.IsConnected))
    except Exception as ex:
        stretch_log.append("{}: couldn't describe part ({})".format(label, ex))


_fab_config = []


def service_type(part):
    """The part's eM_Service Type. That parameter is empty on parts placed by a tool until
    Revit fills it in, so fall back to the part's own service type from the fab config
    (the same names: Pipework, Valve, Joint, Coupling...)."""
    v = None
    try:
        p = part.LookupParameter(JOINT_PARAM)
        if p is not None and p.HasValue:
            v = p.AsString()
            if v is None:
                v = p.AsValueString()
    except Exception:
        v = None
    if v is not None and v.strip() != "":
        return v
    try:
        if not _fab_config:
            _fab_config.append(DB.FabricationConfiguration.GetFabricationConfiguration(doc))
        return _fab_config[0].GetServiceTypeName(part.ServiceType)
    except Exception:
        return None


def axis_ends(part, near_id):
    """(near connector, far connector) of a part along its own line, or None if it bends.
    Extra connectors (a branch or mid-pipe connection) are allowed and ignored here."""
    near = connector_by_id(part, near_id)
    if near is None:
        return None
    zn = near.CoordinateSystem.BasisZ
    best, best_d = None, -1.0
    for c in get_connectors(part):
        if c.Id == near_id:
            continue
        if abs(c.CoordinateSystem.BasisZ.DotProduct(zn) + 1.0) > 1e-3:
            continue
        off = c.Origin.Subtract(near.Origin)
        d = -off.DotProduct(zn)                        # distance inward from the near end
        lateral = off.Subtract(zn.Multiply(off.DotProduct(zn))).GetLength()
        if lateral > LATERAL_TOL_FT or d < -1e-6:
            continue
        if d > best_d:
            best, best_d = c, d
    if best is None:
        return None
    return near, best


def is_straight_part(part):
    """True for a straight pipe, False for an adapter/fitting, None if it can't be told.
    Pipes carry 'Left/Right Extension' dimensions; adapters carry 'Collar'/'Offset'."""
    # a straight pipe is a line (LocationCurve); adapters, joints and fittings are points
    try:
        loc = part.Location
        if isinstance(loc, DB.LocationCurve):
            return True
        if loc is not None:
            return False
    except Exception:
        pass
    names = []
    try:
        names = [str(d.Name).strip().lower() for d in part.GetDimensions()]
    except Exception:
        names = []
    if "left extension" in names or "right extension" in names:
        return True
    if any(n.startswith("collar") or n.endswith("collar") or n == "offset" for n in names):
        return False
    try:
        v = part.IsAStraight()
        if v is not None:
            return bool(v)
    except Exception:
        pass
    return None


def is_stretchable_straight(part, near_id):
    """A plain straight pipe whose length can be changed."""
    if is_joint(part):
        return False
    ends = axis_ends(part, near_id)
    if ends is None:
        return False
    if abs(ends[0].Radius - ends[1].Radius) > 1e-4:
        return False
    # Adapters and nipples also say "Pipework", so ask the part itself whether it is a straight.
    verdict = is_straight_part(part)
    if verdict is not None:
        stretch_log.append("    is a straight pipe: {}".format(verdict))
        return verdict
    st = service_type(part)
    if st is not None and st.strip() != "":
        return st.strip().lower() in [v.lower() for v in STRAIGHT_TYPES]
    try:
        if part.ProductListEntry != -1:
            return False
    except Exception:
        pass
    return length_dimension(part) is not None


def connected_ref(conn):
    """The connector this one is physically connected to, or None."""
    if not conn.IsConnected:
        return None
    for ref in conn.AllRefs:
        try:
            if ref.ConnectorType == DB.ConnectorType.Logical:
                continue
        except Exception:
            pass
        owner = ref.Owner
        if owner is None or isinstance(owner, DB.MEPSystem):
            continue
        if id_value(owner.Id) == id_value(conn.Owner.Id):
            continue
        return ref
    return None


def align_to(mover, fixed):
    return DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0)


def join(a, b):
    """Connect two aligned connectors (Revit adds a joint if the content needs one)."""
    try:
        if DB.FabricationPart.ConnectAndCouple(doc, a, b):
            return True
    except Exception:
        pass
    try:
        a.ConnectTo(b)
        return True
    except Exception:
        return False


def try_move_method(chain, anchor, vfree):
    """What Evolve's Connect Elements does: slide the rigid chain (adapter, flange...) to the valve
    while it is still attached to the pipe, and let Revit shorten/lengthen the pipe behind it.
    Returns (ok, message) or None if this method didn't work (nothing is left changed)."""
    if not chain:
        return None
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        first_id = id_value(chain[0][0].Id)
        first_near = chain[0][1]
        pipe_id, pipe_near = id_value(anchor[0].Id), anchor[1]
        pipe = anchor[0]
        ends = axis_ends(pipe, pipe_near)
        pipe_far_id = ends[1].Id
        far_before = connector_by_id(pipe, pipe_far_id).Origin
        len_before = pipe.CenterlineLength
        snap_before = snapshot(pipe, pipe_near)

        near_c = connector_by_id(chain[0][0], first_near)
        vec = vfree.Origin.Subtract(near_c.Origin)
        ids = List[DB.ElementId]()
        for c in chain:
            ids.Add(c[0].Id)
        DB.ElementTransformUtils.MoveElements(doc, ids, vec)
        doc.Regenerate()

        pipe_now = get_element(pipe_id)
        first_now = get_element(first_id)
        if pipe_now is None or first_now is None:
            raise Exception("a part was replaced while moving")
        near_now = connector_by_id(first_now, first_near)
        gap_left = near_now.Origin.DistanceTo(vfree.Origin)
        far_after = connector_by_id(pipe_now, pipe_far_id).Origin
        far_moved = far_after.DistanceTo(far_before)
        intact = snapshot(pipe_now, pipe_near) == snap_before
        stretch_log.append("Move method: moved {} part(s) by {} in; gap left {} in; pipe far end moved {} in; "
                           "pipe length {} -> {} in; pipe connections intact: {}".format(
                               len(chain), inches(vec.GetLength()), inches(gap_left), inches(far_moved),
                               inches(len_before), inches(pipe_now.CenterlineLength), intact))
        if gap_left > GAP_TOL_FT or far_moved > GAP_TOL_FT or not intact:
            raise Exception("Revit didn't stretch the pipe when the part moved")
        if not join(near_now, vfree):
            raise Exception("couldn't connect the moved part to the valve")
        sub.Commit()
        return True, "Moved {} part(s) to the valve; the pipe changed length by {} in.".format(
            len(chain), inches(abs(pipe_now.CenterlineLength - len_before)))
    except Exception as ex:
        stretch_log.append("Move method didn't work: {}".format(str(ex).strip().split("\n")[0]))
        try:
            sub.RollBack()
        except Exception:
            pass
        return None


def connect_other(nb, nconn, vfree):
    """Connect the other side of the new valve. Parts that can't stretch (adapter, flange,
    joint) move to the valve as a rigid chain; the first straight pipe behind them stretches.
    Returns (ok, message)."""
    if nconn.IsConnected:
        return False, "the end next to the valve is already connected."

    # A free part (plug, cap, nipple and cap...) with nothing behind it: slide it onto the valve.
    loose = connect_loose(nb, nconn, vfree)
    if loose is not None:
        return loose

    axis = nconn.CoordinateSystem.BasisZ
    delta = vfree.Origin.Subtract(nconn.Origin)
    shift = delta.DotProduct(axis)
    lateral = delta.Subtract(axis.Multiply(shift)).GetLength()
    if lateral > LATERAL_TOL_FT:
        return False, "the valve isn't in line with the pipe ({} in off). Rotate or move it.".format(inches(lateral))
    if vfree.CoordinateSystem.BasisZ.DotProduct(axis) > -0.99:
        return False, "the valve's open end isn't facing the pipe. Rotate it."
    if abs(vfree.Radius - nconn.Radius) > 1e-3:
        return False, "the valve end is {} in and the part next to it is {} in.".format(
            inches(vfree.Radius * 2), inches(nconn.Radius * 2))

    # walk outward: rigid chain (adapter, flange, joint...) until a stretchable pipe
    chain = []          # (part, near connector id, far connector id)
    anchor = None       # (pipe, near connector id)
    part, near = nb, nconn.Id
    real_parts = 0      # joints are zero-length and don't count toward the limit
    for _ in range(MAX_CHAIN * 3 + 3):
        log_part("Part {} out from the valve".format(len(chain) + 1), part)
        ends = axis_ends(part, near)
        if ends is None:
            return False, "the next part in line ({}) bends or branches, so it can't be moved along the pipe.".format(
                describe(part))
        near_c, far_c = ends
        off = near_c.Origin.Subtract(nconn.Origin)
        if off.Subtract(axis.Multiply(off.DotProduct(axis))).GetLength() > LATERAL_TOL_FT:
            return False, "the parts behind the valve aren't in a straight line with it."
        if is_stretchable_straight(part, near):
            anchor = (part, near)
            break
        extras = [c for c in get_connectors(part)
                  if c.Id not in (near, far_c.Id) and c.IsConnected]
        if extras:
            return False, "{} has other connections, so it can't be moved along the pipe.".format(
                describe(part))
        chain.append((part, near, far_c.Id))
        if not is_joint(part):
            real_parts += 1
            if real_parts > MAX_CHAIN:
                break
        nref = connected_ref(far_c)
        if nref is None:
            return False, "the line ends at an open end before reaching a pipe that can stretch."
        part, near = nref.Owner, nref.Id
    if anchor is None:
        return False, "no pipe that can stretch within {} parts of the valve (not counting joints).".format(MAX_CHAIN)

    moved = try_move_method(chain, anchor, vfree)
    if moved is not None:
        return moved

    chain_ids = [(id_value(c[0].Id), c[1], c[2]) for c in chain]
    anchor_id, anchor_near = id_value(anchor[0].Id), anchor[1]
    vowner_id, vfree_id = id_value(vfree.Owner.Id), vfree.Id

    def cc(eid, cid, what):
        """Fresh connector lookup (parts can be re-created by Revit), with a clear error."""
        el = get_element(eid)
        c = connector_by_id(el, cid) if el is not None else None
        if c is None:
            raise Exception("lost track of the {} (connector {}).".format(what, cid))
        return c

    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        # 1. disconnect the links inside the chain and between the chain and the pipe
        steps = chain_ids + [(anchor_id, anchor_near, None)]
        for i, (pid, n, f) in enumerate(chain_ids):
            nxt_id, nxt_near = steps[i + 1][0], steps[i + 1][1]
            far_c = cc(pid, f, "far end of part {}".format(i + 1))
            nxt_c = cc(nxt_id, nxt_near, "next part after part {}".format(i + 1))
            try:
                far_c.DisconnectFrom(nxt_c)
            except Exception as ex:
                raise Exception("couldn't disconnect part {}: {}".format(
                    i + 1, str(ex).strip().split("\n")[0]))
        stretch_log.append("Step 1 done: chain disconnected from the pipe")

        # 2. move each chain part to the valve, one after another
        target_id, target_cid = vowner_id, vfree_id
        for i, (pid, n, f) in enumerate(chain_ids):
            near_c = cc(pid, n, "near end of part {}".format(i + 1))
            target = cc(target_id, target_cid, "connector to attach part {} to".format(i + 1))
            if not align_to(near_c, target):
                raise Exception("Revit couldn't move part {} to the valve.".format(i + 1))
            stretch_log.append("Step 2: part {} aligned".format(i + 1))
            near_c = cc(pid, n, "near end of part {}".format(i + 1))
            target = cc(target_id, target_cid, "connector to attach part {} to".format(i + 1))
            if not join(near_c, target):
                raise Exception("Revit wouldn't connect part {} to the valve.".format(i + 1))
            stretch_log.append("Step 2: part {} connected".format(i + 1))
            # Revit may have swapped the part for a new element: find what is attached now
            tc = cc(target_id, target_cid, "connector part {} was attached to".format(i + 1))
            cur_c, found_part, found_near = tc, None, None
            for _ in range(MAX_JOINT_CHAIN + 1):
                ref = connected_ref(cur_c)
                if ref is None:
                    break
                if is_joint(ref.Owner):
                    others = [c for c in get_connectors(ref.Owner) if c.Id != ref.Id and c.IsConnected]
                    if not others:
                        break
                    cur_c = others[0]
                    continue
                found_part, found_near = ref.Owner, ref.Id
                break
            if found_part is None:
                raise Exception("part {} no longer shows as connected to the valve.".format(i + 1))
            stretch_log.append("Step 2: part {} id was {}, now {}".format(
                i + 1, pid, id_value(found_part.Id)))
            fe = axis_ends(found_part, found_near)
            if fe is None:
                raise Exception("couldn't find the far end of part {} after moving it.".format(i + 1))
            target_id, target_cid = id_value(found_part.Id), fe[1].Id
            chain_ids[i] = (target_id, found_near, target_cid)

        # 3. stretch the pipe so its free end meets the end of the chain
        anear_c = cc(anchor_id, anchor_near, "pipe end")
        target = cc(target_id, target_cid, "end of the last moved part")
        gap = target.Origin.Subtract(anear_c.Origin).DotProduct(anear_c.CoordinateSystem.BasisZ)
        stretch_log.append("Step 3: gap to close {} in".format(inches(gap)))
        if abs(gap) > GAP_TOL_FT:
            apart = get_element(anchor_id)
            ok, why = try_stretch(apart, anchor_near, target, gap)
            if not ok:
                raise Exception(why)
        a_c = cc(anchor_id, anchor_near, "pipe end")
        t_c = cc(target_id, target_cid, "end of the last moved part")
        if not join(t_c, a_c):
            raise Exception("Revit wouldn't connect the pipe to the {}.".format(
                "valve" if not chain else "last moved part"))
        sub.Commit()
    except Exception as ex:
        try:
            sub.RollBack()
        except Exception:
            pass
        return False, str(ex).strip().split("\n")[0]

    info = "Moved {} part(s) to the valve and stretched the pipe by {} in.".format(
        len(chain), inches(abs(shift))) if chain else \
        "Stretched the pipe by {} in.".format(inches(abs(shift)))
    return True, info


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
        out.append(u"  {}: {}".format(JOINT_PARAM, service_type(e)))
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



# ---- Free parts (plug, cap...) on the far side ---------------------------------------------
def partners_of(element):
    """Elements physically connected to element: [(owner, its connector, element's connector)]."""
    out = []
    for c in get_connectors(element):
        if not c.IsConnected:
            continue
        for ref in c.AllRefs:
            try:
                if ref.ConnectorType == DB.ConnectorType.Logical:
                    continue
            except Exception:
                pass
            o = ref.Owner
            if o is None or isinstance(o, DB.MEPSystem) or id_value(o.Id) == id_value(element.Id):
                continue
            out.append((o, ref, c))
    return out


def loose_group(start, blocked):
    """The parts connected to `start` (not through `blocked` ids), when they hang free: a small
    group of fab parts with no straight pipe and nothing else behind them (a plug, a cap, an
    adapter and plug...). Returns (parts, any_pinned) or (None, False)."""
    seen = {id_value(start.Id): start}
    todo = [start]
    pinned = False
    while todo:
        e = todo.pop()
        if not isinstance(e, DB.FabricationPart):
            return None, False          # equipment, families: not something to slide
        if is_straight_part(e) is True:
            return None, False          # a pipe: the stretch method handles it
        try:
            pinned = pinned or bool(e.Pinned)
        except Exception:
            pass
        for o, _, _ in partners_of(e):
            oid = id_value(o.Id)
            if oid in blocked or oid in seen:
                continue
            seen[oid] = o
            if len(seen) > LOOSE_MAX_PARTS:
                return None, False
            todo.append(o)
    return list(seen.values()), pinned


def connect_loose(nb, nconn, vfree):
    """Slide a free group (plug, cap...) onto the new valve's open end and connect it.
    Returns (ok, message), or None when the far side isn't a free group."""
    group, pinned = loose_group(nb, set([id_value(vfree.Owner.Id)]))
    if group is None:
        return None
    what = describe(nb)
    stretch_log.append("Far side is a free part group ({} part(s), starting with {}): sliding it onto the valve".format(
        len(group), what))
    if pinned:
        return False, "the free part on the other side ({}) is pinned, so it wasn't moved.".format(what)
    if vfree.CoordinateSystem.BasisZ.DotProduct(nconn.CoordinateSystem.BasisZ) > -0.99:
        return False, "the valve's open end isn't facing the {}. Rotate it.".format(what)
    if abs(vfree.Radius - nconn.Radius) > 1e-3:
        return False, "the valve end is {} in and the {} is {} in.".format(
            inches(vfree.Radius * 2), what, inches(nconn.Radius * 2))
    nb_id, nconn_id = id_value(nb.Id), nconn.Id
    group_ids = [id_value(e.Id) for e in group]
    before = {}
    for e in group:
        before[id_value(e.Id)] = snapshot(e, nconn_id if id_value(e.Id) == nb_id else None)
    vec = vfree.Origin.Subtract(nconn.Origin)
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        ids = List[DB.ElementId]()
        for e in group:
            ids.Add(e.Id)
        DB.ElementTransformUtils.MoveElements(doc, ids, vec)
        doc.Regenerate()
        nb_now = get_element(nb_id)
        near = connector_by_id(nb_now, nconn_id) if nb_now is not None else None
        if near is None:
            raise Exception("lost track of the {} after moving it.".format(what))
        if not join(near, vfree):
            raise Exception("Revit wouldn't connect the {} to the valve.".format(what))
        doc.Regenerate()
        for gid in group_ids:
            e = get_element(gid)
            if e is None:
                raise Exception("a part of the free group was replaced while connecting.")
            if snapshot(e, nconn_id if gid == nb_id else None) != before[gid]:
                raise Exception("connecting pulled the free group apart.")
        sub.Commit()
    except Exception as ex:
        try:
            sub.RollBack()
        except Exception:
            pass
        return False, str(ex).strip().split("\n")[0]
    return True, "Slid the free part(s) on the other side ({}) onto the valve by {} in.".format(
        what, inches(vec.GetLength()))


# ---- Sides of the old valve -----------------------------------------------------------------
class Skip(Exception):
    """This valve is left as it was, for this reason."""


def valve_sides(old):
    conns = get_connectors(old)
    if len(conns) != 2:
        raise Skip("it has {} connectors; Swap Valve needs a two-ended valve.".format(len(conns)))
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
        return "fixed" if pinned else "loose"
    part, near = side["nb"], side["nconn"].Id
    for _ in range(MAX_CHAIN * 3 + 3):
        ends = axis_ends(part, near)
        if ends is None:
            return "fixed"
        if is_stretchable_straight(part, near):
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


class SideFilter(ISelectionFilter):
    """Only lets you click the old valve, its joints, or the elements next to them."""
    def __init__(self, allowed):
        self.allowed = allowed

    def AllowElement(self, e):
        return id_value(e.Id) in self.allowed

    def AllowReference(self, r, p):
        return False


def side_for_click(old, sides, element, point):
    """Which side did the click belong to? Returns an index into sides or None."""
    eid = id_value(element.Id)
    for i, s in enumerate(sides):
        if eid == id_value(s["nb"].Id) or any(eid == id_value(j.Id) for j in s["joints"]):
            return i
    if eid == id_value(old.Id):
        best, best_d = None, None
        for i, s in enumerate(sides):
            d = s["vc"].Origin.DistanceTo(point)
            if best is None or d < best_d:
                best, best_d = i, d
        return best
    return None


def click_side(old, sides):
    allowed = set([id_value(old.Id)])
    for s in sides:
        allowed.add(id_value(s["nb"].Id))
        for j in s["joints"]:
            allowed.add(id_value(j.Id))
    while True:
        try:
            ref = uidoc.Selection.PickObject(
                ObjectType.Element, SideFilter(allowed),
                "Click the old valve near the end you want to attach to, "
                "or click the pipe/fitting/joint on that side")
        except OperationCanceledException:
            script.exit()
        i = side_for_click(old, sides, doc.GetElement(ref.ElementId), ref.GlobalPoint)
        if i is not None:
            return i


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
            DB.FabricationPart.RotateConnectedPartByConnector(doc, connector_by_id(part, conn_id), attempt)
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


def swap_one(old, entry, interactive):
    """Replace one valve. Returns a result dict. Raises Skip (nothing changed) when it can't."""
    del stretch_log[:]
    del notes[:]
    res = {"old_id": id_value(old.Id), "old": describe(old), "status": None, "reason": "",
           "new_id": None, "result_ok": None, "result_msg": "", "side": "", "pmi_copied": [],
           "pmi_failed": [], "tags_made": 0, "log": stretch_log, "notes": notes, "before": []}
    try:
        res["before"] = snapshot_lines([old])
    except Exception as ex:
        res["before"] = [u"(couldn't record the before state: {})".format(_u(ex))]

    conns, sides = valve_sides(old)
    if not sides:
        raise Skip("nothing is connected to it on either side.")
    classes = [classify_side(s, old) for s in sides]
    stretch_log.append("Sides: " + "; ".join("{} = {}".format(s["label"], c) for s, c in zip(sides, classes)))

    # which side to attach to
    auto = auto_side(classes)
    if len(sides) == 1:
        si = 0
    elif "loose" in classes and classes.count("loose") == 1:
        si = auto                     # never attach to a free plug/cap side
        stretch_log.append("Attach side chosen automatically: the other side is a free part ({}).".format(
            describe(sides[1 - si]["nb"])))
    elif not interactive:
        si = auto
    elif _T is not None:
        si = _T["side"] if _T.get("side") is not None else auto
    else:
        si = click_side(old, sides)
    chosen = sides[si]
    res["side"] = chosen["label"]
    others = [s for s in sides if s is not chosen]

    neighbor_id = chosen["nb"].Id
    neighbor_conn_id = chosen["nconn"].Id
    target_dia = diameter(chosen["nconn"])
    attach_index = chosen["index"]          # same end as the old valve: keeps flow direction
    # couplings kept on the attach side (only for "attach-keep" rules)
    keep = {"ids": [j.Id for j in chosen["joints"]], "conn": None}
    if chosen["joints"] and (service_type(chosen["joints"][0]) or "").strip().lower() \
            not in [v.lower() for v in KEEP_VALUES]:
        keep["ids"] = []
    if keep["ids"]:
        for c in get_connectors(chosen["joints"][0]):
            for ref in c.AllRefs:
                try:
                    if id_value(ref.Owner.Id) == id_value(old.Id):
                        keep["conn"] = c.Id
                except Exception:
                    pass
        if keep["conn"] is None:
            keep["ids"] = []
    keep_idvals = [id_value(x) for x in keep["ids"]]
    other_nb_id = id_value(others[0]["nb"].Id) if others else None
    other_conn_id = others[0]["nconn"].Id if others else None
    all_joint_ids = []
    for s in sides:
        for j in s["joints"]:
            if id_value(j.Id) not in keep_idvals:
                all_joint_ids.append(j.Id)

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
    button = entry.button
    condition = pick_condition(button, target_dia)
    cur = {"part": None, "conn": None, "idx": 0}
    pinned_ids = []

    def place_valve(end_index):
        try:
            part = DB.FabricationPart.Create(doc, button, target_dia, target_dia, level_id)
        except Exception as cex:
            if not interactive:
                raise Skip("the new valve isn't made in {} in ({}).".format(inches(target_dia), first_line(cex)))
            notes.append("Couldn't place it at {} in ({}); used the button's size range instead.".format(
                inches(target_dia), first_line(cex)))
            part = DB.FabricationPart.Create(doc, button, condition, level_id)
        pconns = get_connectors(part)
        if len(pconns) != 2:
            raise Skip("the new valve has {} connectors, not 2.".format(len(pconns)))
        if not fit_size(part, pconns[end_index].Id, target_dia):
            notes.append("Size: couldn't match the {} in neighbor automatically "
                         "(new valve connector is {} in).".format(
                             inches(target_dia), inches(diameter(get_connectors(part)[end_index]))))
        mover = get_connectors(part)[end_index]
        fixed = None
        if keep["ids"]:
            kj = doc.GetElement(keep["ids"][0])
            if kj is not None:
                fixed = connector_by_id(kj, keep["conn"])
        if fixed is None:
            fixed = connector_by_id(doc.GetElement(neighbor_id), neighbor_conn_id)
        if fixed is None:
            raise Exception("Couldn't find the neighbor's connector after deleting the valve.")
        if not DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0):
            raise Exception("Revit couldn't align the new valve to the neighbor.")
        mover = connector_by_id(part, mover.Id)
        connected = False
        try:
            connected = DB.FabricationPart.ConnectAndCouple(doc, mover, fixed)
        except Exception:
            connected = False
        if not connected:
            try:
                mover.ConnectTo(fixed)
                connected = True
            except Exception:
                connected = False
        if not connected:
            notes.append("Placed and aligned, but couldn't connect the first side.")
        cur["part"], cur["conn"], cur["idx"] = part, mover.Id, end_index
        return part

    def remove_valve():
        part = cur["part"]
        ids = List[DB.ElementId]()
        ids.Add(part.Id)
        c = connector_by_id(part, cur["conn"])
        found = far_side(c) if (c is not None and c.IsConnected) else None
        if found is not None:
            for j in found[2]:
                if id_value(j.Id) not in keep_idvals:
                    ids.Add(j.Id)
        doc.Delete(ids)

    tg = DB.TransactionGroup(doc, TITLE)
    tg.Start()
    try:
        # a. pin both sides, delete the old valve and its joints, place and attach the new valve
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
                to_delete = List[DB.ElementId]()
                to_delete.Add(old.Id)
                for jid in all_joint_ids:
                    to_delete.Add(jid)
                doc.Delete(to_delete)
                place_valve(attach_index)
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

        # c. one valve: the rotate/flip window, already matched
        if interactive:
            orientation_loop(cur, place_valve, remove_valve)

        # d. unpin, copy PMI values, connect the other side, re-create tags
        with Txn("Swap Valve - connect other side"):
            for n in pinned_ids:
                e = get_element(n)
                try:
                    if e is not None and e.Pinned:
                        e.Pinned = False
                except Exception:
                    pass
            part = cur["part"]
            res["pmi_copied"], res["pmi_failed"] = copy_pmi(part, pmi_values)
            other_nb = get_element(other_nb_id) if other_nb_id is not None else None
            other_nconn = connector_by_id(other_nb, other_conn_id) if other_nb is not None else None
            vfree = None
            for c in get_connectors(part):
                if c.Id != cur["conn"]:
                    vfree = c
                    break
            if other_nb is None or other_nconn is None or vfree is None:
                res["result_ok"] = None
            elif vfree.IsConnected:
                res["result_ok"], res["result_msg"] = None, "the valve's other end is already connected."
            else:
                res["result_ok"], res["result_msg"] = connect_other(other_nb, other_nconn, vfree)
            if tag_infos:
                res["tags_made"], tfail = recreate_tags(part, tag_infos)
                notes.extend(tfail)
        res["new_id"] = id_value(cur["part"].Id)

        if res["result_ok"] is False and not interactive:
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
    res["status"] = "partial" if res["result_ok"] is False else "swapped"
    return res


# ---- One valve: rotate/flip window -------------------------------------------------------------
CH_PLUS = "Rotate +{} deg".format(ROTATE_STEP_DEG)
CH_MINUS = "Rotate -{} deg".format(ROTATE_STEP_DEG)
CH_FLIP = "Flip ends"
CH_DONE = "Done"

ORIENT_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Valve orientation" Width="230" SizeToContent="Height"
        WindowStartupLocation="Manual" Topmost="True" ResizeMode="NoResize"
        WindowStyle="ToolWindow" ShowInTaskbar="False">
  <StackPanel Margin="10">
    <TextBlock TextWrapping="Wrap" Margin="0,0,0,8"
               Text="It already matches the old valve's rotation. Adjust if needed, then click Done. Drag this title bar to move the window."/>
    <Button x:Name="b_plus" Height="34" Margin="0,3" Click="on_plus"/>
    <Button x:Name="b_minus" Height="34" Margin="0,3" Click="on_minus"/>
    <Button x:Name="b_flip" Height="34" Margin="0,3" Click="on_flip" Content="Flip ends"/>
    <Button x:Name="b_done" Height="38" Margin="0,10,0,0" FontWeight="Bold" Click="on_done" Content="Done"/>
  </StackPanel>
</Window>
"""

orient_pos = {"left": None, "top": None}


class OrientWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, ORIENT_XAML, literal_string=True)
        self.result = CH_DONE
        self.b_plus.Content = CH_PLUS
        self.b_minus.Content = CH_MINUS
        try:
            if orient_pos["left"] is None:
                import System.Windows as SW
                wa = SW.SystemParameters.WorkArea
                self.Left = wa.Right - 260
                self.Top = wa.Top + 80
            else:
                self.Left = orient_pos["left"]
                self.Top = orient_pos["top"]
        except Exception:
            pass

    def _pick(self, value):
        self.result = value
        self.Close()

    def on_plus(self, sender, args):
        self._pick(CH_PLUS)

    def on_minus(self, sender, args):
        self._pick(CH_MINUS)

    def on_flip(self, sender, args):
        self._pick(CH_FLIP)

    def on_done(self, sender, args):
        self._pick(CH_DONE)


def ask_orientation():
    """Movable window (remembers where you put it). Closing it with X counts as Done."""
    if _T is not None:
        return CH_DONE
    try:
        w = OrientWindow()
        w.ShowDialog()
        try:
            orient_pos["left"], orient_pos["top"] = w.Left, w.Top
        except Exception:
            pass
        return w.result
    except Exception:
        try:
            return forms.CommandSwitchWindow.show([CH_PLUS, CH_MINUS, CH_FLIP, CH_DONE],
                                                  message="Valve orientation - adjust it, then click Done")
        except Exception:
            return CH_DONE


def orientation_loop(cur, place_valve, remove_valve):
    try:
        uidoc.Selection.SetElementIds(List[DB.ElementId]([cur["part"].Id]))
        uidoc.RefreshActiveView()
    except Exception:
        pass
    while True:
        pick = ask_orientation()
        if not pick or pick == CH_DONE:
            return
        try:
            with Txn("Swap Valve - orientation"):
                if pick == CH_FLIP:
                    other_end = 1 if cur["idx"] == 0 else 0
                    remove_valve()
                    place_valve(other_end)
                else:
                    step = math.radians(ROTATE_STEP_DEG if pick == CH_PLUS else -ROTATE_STEP_DEG)
                    c = connector_by_id(cur["part"], cur["conn"])
                    DB.FabricationPart.RotateConnectedPartByConnector(doc, c, step)
            try:
                uidoc.Selection.SetElementIds(List[DB.ElementId]([cur["part"].Id]))
                uidoc.RefreshActiveView()
            except Exception:
                pass
        except Exception as ex:
            ui_alert("Couldn't do that:\n{}".format(first_line(ex)))


# ---- The valve list ------------------------------------------------------------------------
def build_catalog(config):
    entries = []
    for service in config.GetAllLoadedServices():
        sname = service.Name
        try:
            palette_count = service.PaletteCount          # Revit 2021+
            get_palette_name = service.GetPaletteName
        except AttributeError:
            palette_count = service.GroupCount            # older Revit versions
            get_palette_name = service.GetGroupName
        for g in range(palette_count):
            gname = get_palette_name(g)
            for b in range(service.GetButtonCount(g)):
                try:
                    button = service.GetButton(g, b)
                    if button.IsAHanger or button.IsStraight:
                        continue
                except Exception:
                    continue
                entries.append(vp.Entry(sname, gname, button.Name, g, b, button))
    return vp.Catalog(entries)


PICKER_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Swap Valve - pick the new valve" Width="760" Height="640"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False">
  <Grid Margin="10">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <TextBlock x:Name="t_info" Grid.Row="0" TextWrapping="Wrap" Margin="0,0,0,8"/>
    <DockPanel Grid.Row="1" Margin="0,0,0,6">
      <TextBlock Text="Service:" VerticalAlignment="Center" Margin="0,0,6,0"/>
      <CheckBox x:Name="c_all" DockPanel.Dock="Right" VerticalAlignment="Center" Margin="10,0,0,0"
                Content="Every part, not just valves" Checked="on_change" Unchecked="on_change"/>
      <ComboBox x:Name="c_service" SelectionChanged="on_change"/>
    </DockPanel>
    <DockPanel Grid.Row="2" Margin="0,0,0,6">
      <TextBlock Text="Search:" VerticalAlignment="Center" Margin="0,0,9,0"/>
      <TextBox x:Name="t_search" TextChanged="on_change" KeyDown="on_search_key"/>
    </DockPanel>
    <ListBox x:Name="l_items" Grid.Row="3" MouseDoubleClick="on_place"/>
    <StackPanel Grid.Row="4" Orientation="Horizontal" HorizontalAlignment="Right" Margin="0,8,0,0">
      <TextBlock Text="Double-click or Enter places it.  Next time: Shift+click Swap Valve repeats it."
                 VerticalAlignment="Center" Foreground="Gray" Margin="0,0,12,0"/>
      <Button x:Name="b_place" Content="Place" Width="90" Height="30" IsDefault="True" Click="on_place"/>
      <Button Content="Cancel" Width="90" Height="30" Margin="8,0,0,0" IsCancel="True"/>
    </StackPanel>
  </Grid>
</Window>
"""


class PickerWindow(forms.WPFWindow):
    def __init__(self, catalog, recent, service, info):
        forms.WPFWindow.__init__(self, PICKER_XAML, literal_string=True)
        self.catalog = catalog
        self.recent = recent
        self.system = vp.system_of(service) if service else u""
        self.chosen = None
        self.rows = []
        self.t_info.Text = info
        choices = catalog.same_system_services(service) if service else []
        if not choices:
            choices = list(catalog.services)
        self.c_service.ItemsSource = choices + [vp.ALL_SERVICES]
        self.c_service.SelectedIndex = 0
        self.refresh()
        try:
            self.t_search.Focus()
        except Exception:
            pass

    def refresh(self):
        choice = self.c_service.SelectedItem or vp.ALL_SERVICES
        self.rows = vp.rows(self.catalog, self.recent, choice, self.system,
                            self.t_search.Text or u"", not bool(self.c_all.IsChecked))
        self.l_items.ItemsSource = [r[0] for r in self.rows]
        for i, r in enumerate(self.rows):
            if r[1] is not None:
                self.l_items.SelectedIndex = i
                break

    def on_change(self, sender, args):
        try:
            self.refresh()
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
    """The full grouped list (Ctrl+click), as in build 20."""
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


def choose_entry(catalog, recent, service, info):
    """The new valve: Shift+click repeats the last one, Ctrl+click shows the old list, else the window."""
    if _T is not None:
        if _T.get("repeat_last"):
            return vp.last_valve(catalog, _T.get("recent", [])), "repeat"
        labels = [e.label for e in catalog.entries]
        picked = _T["select"](labels)
        for e in catalog.entries:
            if e.label == picked:
                return e, "test"
        return None, "test"
    if SHIFT:
        e = vp.last_valve(catalog, recent)
        if e is not None:
            return e, "repeat"
        info += u"\n(Shift+click repeats the last valve, but none is saved yet for this model.)"
    if not CTRL:
        try:
            w = PickerWindow(catalog, recent, service, info)
            w.ShowDialog()
            return w.chosen, "window"
        except Exception as ex:
            try:
                forms.toast("The new valve window didn't open ({}); showing the full list.".format(
                    first_line(ex)), title=TITLE)
            except Exception:
                pass
    return classic_pick(catalog, service), "list"


# ---- Report: only when something didn't work -------------------------------------------------
def write_report(entry, results, skipped, mode):
    """Saves what happened to Documents\\CI Tools Snapshots. Returns the path or None."""
    L = []
    L.append(u"SWAP VALVE REPORT  {}  {}".format(BUILD, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    try:
        L.append(u"Revit {}  | model: {}".format(doc.Application.VersionNumber, doc.Title))
    except Exception:
        pass
    L.append(u"New valve: {}  | picked by: {}".format(entry.label if entry else u"-", mode))
    L.append(u"Rules: {}".format(SERVICE_TYPE_RULES))
    L.append(u"Swapped: {}  | not fully done: {}  | skipped: {}".format(
        sum(1 for r in results if r["status"] == "swapped"),
        sum(1 for r in results if r["status"] == "partial"), len(skipped)))
    L.append(u"")
    for r in list(results) + list(skipped):
        if r["status"] == "swapped" and not r["notes"] and not r["pmi_failed"]:
            continue
        L.append(u"=== {} {}: {} ===".format(r["status"].upper(), r["old_id"], _u(r["old"])))
        if r.get("reason"):
            L.append(u"Reason: " + _u(r["reason"]))
        if r.get("result_msg"):
            L.append(u"Other side: " + _u(r["result_msg"]))
        L.append(u"Attach side: " + _u(r.get("side", u"")))
        L.extend(u"Note: " + _u(x) for x in r["notes"])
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
SHIFT = bool(globals().get("__shiftclick__", False))
CTRL = bool(globals().get("__forceddebugmode__", False))
if _T is not None:
    SHIFT = CTRL = False


def is_fab_valve(e):
    if not isinstance(e, DB.FabricationPart) or len(get_connectors(e)) != 2:
        return False
    st = (service_type(e) or "").strip().lower()
    if st == "valve":
        return True
    try:
        return VALVE_WORD in (e.Name or "").lower()
    except Exception:
        return False


selected = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
selected = [e for e in selected if e is not None]
if not selected:
    ui_alert("Select the valve you're replacing first (or several valves).", exitscript=True)
if len(selected) == 1:
    valves = selected
else:
    valves = [e for e in selected if is_fab_valve(e)]
ignored = len(selected) - len(valves)
if not valves:
    ui_alert("None of the {} selected elements is a fabrication valve.".format(len(selected)), exitscript=True)
BATCH = len(valves) > 1

config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    ui_alert("No fabrication configuration is loaded in this model.", exitscript=True)
catalog = build_catalog(config)
if not catalog.entries:
    ui_alert("No fabrication service buttons are loaded.", exitscript=True)

# the service most of the selected valves are in
counts = {}
for v in valves:
    try:
        counts[v.ServiceName] = counts.get(v.ServiceName, 0) + 1
    except Exception:
        pass
home_service = None
if counts:
    home_service = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    if home_service not in catalog.services:
        home_service = None

recent = vp.load_recent() if _T is None else []
if BATCH:
    info = u"Replacing {} valves{}. Pick the new valve once; each one is placed at its own size.".format(
        len(valves), u" (mostly {})".format(home_service) if home_service else u"")
else:
    info = u"Replacing: {} ({} in){}".format(
        describe(valves[0]), max([inches(diameter(c)) for c in get_connectors(valves[0])] or [0]),
        u"  in  {}".format(home_service) if home_service else u"")
entry, pick_mode = choose_entry(catalog, recent, home_service, info)
if entry is None:
    if _T is not None:
        _T["final"] = "no valve picked"
        raise SystemExit("no valve picked")
    script.exit()
picked_label = entry.label

results, skipped = [], []
new_ids = []


def swap_and_record(v, interactive, check_system):
    """Swap one valve and file the outcome in results or skipped."""
    old_id = id_value(v.Id)
    old = get_element(old_id)
    rec = {"old_id": old_id, "old": describe(v), "status": "skipped", "reason": "", "log": [],
           "notes": [], "pmi_failed": [], "pmi_copied": [], "side": "", "before": []}
    if old is None:
        rec["reason"] = "it no longer exists (an earlier swap replaced it)."
        skipped.append(rec)
        return rec
    if check_system and entry.system and vp.system_of(getattr(old, "ServiceName", "")) not in ("", entry.system):
        rec["reason"] = "it's on {}, and the new valve is {}.".format(vp.system_of(old.ServiceName), entry.system)
        skipped.append(rec)
        return rec
    try:
        r = swap_one(old, entry, interactive)
        r["log"], r["notes"] = list(stretch_log), list(notes)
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


outer = None
if BATCH:
    outer = DB.TransactionGroup(doc, "{} ({} valves)".format(TITLE, len(valves)))
    outer.Start()
try:
    for v in valves:
        swap_and_record(v, not BATCH, BATCH)
finally:
    if outer is not None:
        try:
            if outer.HasStarted() and not outer.HasEnded():
                outer.Assimilate()
        except Exception:
            pass


def single_message(r):
    msg = "Placed: {}".format(entry.name)
    if r["result_ok"]:
        msg += "\nConnected the other side. " + r["result_msg"]
    elif r["result_ok"] is False:
        msg += "\nDidn't connect the other side: {}\nIt's unpinned so you can finish by hand.".format(r["result_msg"])
    elif r["result_msg"]:
        msg += "\nNo connection made on the other side: {}".format(r["result_msg"])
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
    return msg


def show(msg, quiet):
    """quiet: a notification that doesn't need a click; otherwise an OK box."""
    if _T is not None:
        _T.setdefault("shown", []).append(msg)
        return
    if quiet:
        try:
            forms.toast(msg, title=TITLE)
            return
        except Exception:
            pass
    forms.alert(msg + "\n\n[" + BUILD + "]", title=TITLE)


# ---- Keep swapping: after one valve, click the next ones (Esc stops) -------------------------
class NextValveFilter(ISelectionFilter):
    """Only fab valves of the new valve's system, and not ones this run already placed."""
    def AllowElement(self, e):
        try:
            if id_value(e.Id) in new_ids or not is_fab_valve(e):
                return False
            sysname = vp.system_of(getattr(e, "ServiceName", ""))
            return not entry.system or sysname in ("", entry.system)
        except Exception:
            return False

    def AllowReference(self, r, p):
        return False


def pick_next(count):
    """The next valve clicked, or None when done (Esc)."""
    if _T is not None:
        queue = _T.get("loop_ids") or []
        return doc.GetElement(DB.ElementId(queue.pop(0))) if queue else None
    try:
        ref = uidoc.Selection.PickObject(
            ObjectType.Element, NextValveFilter(),
            u"Swapped {}. Click the next valve to swap to {}  (Esc when done)".format(count, entry.name))
        return doc.GetElement(ref.ElementId)
    except Exception:
        return None     # Esc, or the pick was interrupted


looped = 0
first = results[0] if (not BATCH and results) else None
if first is not None and first["status"] == "swapped":
    first_trouble = bool(first["notes"] or first["pmi_failed"])
    show(single_message(first), quiet=not first_trouble)
    while True:
        nxt = pick_next(len([r for r in results if r["status"] == "swapped"]))
        if nxt is None:
            break
        looped += 1
        swap_and_record(nxt, False, True)    # automatic: auto side, matched rotation; own undo step
        try:
            uidoc.RefreshActiveView()
        except Exception:
            pass

# remember the valve for next time (and for Shift+click)
if results and _T is None:
    vp.save_recent(vp.add_recent(recent, entry))

# selection: skipped valves (to fix by hand), otherwise the new valves
try:
    sel = [s["old_id"] for s in skipped if get_element(s["old_id"]) is not None] or new_ids
    uidoc.Selection.SetElementIds(List[DB.ElementId]([DB.ElementId(n) for n in sel]))
except Exception:
    pass

trouble = bool(skipped) or any(r["status"] != "swapped" or r["notes"] or r["pmi_failed"] for r in results)
for r in results:
    if r["status"] != "swapped" or r["notes"]:
        try:
            r["after"] = snapshot_lines([e for e in [get_element(r["new_id"])] if e is not None])
        except Exception:
            pass
rp = write_report(entry, results, skipped, pick_mode) if trouble else None

# ---- Final message ----------------------------------------------------------------------------
msg = None
if not BATCH and not looped:
    if first is not None and first["status"] == "swapped":
        msg = None                                  # already shown before the keep-swapping step
    elif results:
        msg = single_message(results[0])
    elif skipped:
        msg = "Nothing was changed: {}".format(skipped[0]["reason"])
else:
    done = sum(1 for r in results if r["status"] == "swapped")
    total = len(results) + len(skipped)
    msg = "Swapped {} of {} valves to {}.".format(done, total, entry.name)
    msg += "\nPMI values copied: {}. Tags re-created: {}.".format(
        sum(len(r["pmi_copied"]) for r in results), sum(r.get("tags_made", 0) for r in results))
    if ignored:
        msg += "\nIgnored {} selected element(s) that aren't valves.".format(ignored)
    if looped:
        msg += "\nEach valve is its own undo step."
    if skipped:
        msg += "\n\nSkipped {} (left as they were, now selected):".format(len(skipped))
        for sk in skipped[:SKIP_LIST_MAX]:
            msg += "\n- {} (id {}): {}".format(sk["old"], sk["old_id"], sk["reason"])
        if len(skipped) > SKIP_LIST_MAX:
            msg += "\n- ...and {} more (see the report)".format(len(skipped) - SKIP_LIST_MAX)
    issues = [r for r in results if r["notes"] or r["pmi_failed"]]
    if issues:
        msg += "\n\n{} swapped valve(s) have notes in the report.".format(len(issues))
if rp:
    msg = (msg + "\n\n" if msg else "") + "Report saved (send it to Claude if something is off):\n" + rp

if _T is not None:
    _T["final"] = msg or (_T.get("shown") or [""])[-1]
    _T["results"] = results
    _T["skipped"] = skipped
    _T["looped"] = looped
elif msg:
    show(msg, quiet=not (trouble or BATCH or looped))
