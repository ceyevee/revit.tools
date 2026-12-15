# -*- coding: utf-8 -*-
__title__ = "Swap\nValve"
__doc__ = ("Select the OLD valve, then click. Pins the elements on both sides, asks which "
           "side to attach to and which valve to place, replaces the valve, lets you rotate "
           "(45 deg steps) or flip it, then unpins and connects the other side "
           "(a straight pipe is stretched to meet the valve). One undo step.")

from System.Collections.Generic import List
import math
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, DB, forms, script

# ---- Settings ---------------------------------------------------------------
TITLE = "Swap Valve"
BUILD = "build 20 (valve placed at the pipe size; PMI values copied; joints found by native service type; test hooks)"
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
# What to do with a part of each eM_Service Type that sits between the valve and the pipe/fitting:
#   "delete"       - auto-generated joint: deleted on both sides (Revit re-adds it when connecting)
#   "attach-keep"  - deleted on the far side, kept on the side you attach to
#   "keep"         - a real part (coupling, adapter, flange): left in place and moved like any part
# Add a line here when a new service uses another value (the Inventory button lists them).
SERVICE_TYPE_RULES = {"Joint": "delete", "Coupling": "keep"}
JOINT_VALUES = [k for k, v in SERVICE_TYPE_RULES.items() if v in ("delete", "attach-keep")]
KEEP_VALUES = [k for k, v in SERVICE_TYPE_RULES.items() if v == "attach-keep"]
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
SIZE_TOL_FT = 0.002               # diameters closer than this (feet) count as the same size
VALVE_WORD = "valve"              # the list shows only palettes/buttons with this word in the name
LIST_WIDTH = 900                  # size of the valve list window
LIST_HEIGHT = 700
ROTATE_STEP_DEG = 45              # each Rotate click turns the valve by this much
GAP_TOL_FT = 0.002                # connectors closer than this (feet) count as touching
LATERAL_TOL_FT = 0.01             # how far the valve may sit off the pipe's centerline
STRAIGHT_TYPES = ["Pipework"]     # eM_Service Type values that are stretchable straight pipe
MAX_CHAIN = 6                     # most fixed-length parts (adapter, flange, joint) to move
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()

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
    cat = element.Category.Name if element.Category else "element"
    name = ""
    try:
        name = element.Name
    except Exception:
        pass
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


# ---- 1. The old valve -------------------------------------------------------
sel_ids = list(uidoc.Selection.GetElementIds())
if len(sel_ids) != 1:
    ui_alert("Select ONE valve (the one you're replacing) first.", exitscript=True)

old = doc.GetElement(sel_ids[0])
old_conns = get_connectors(old)
if len(old_conns) != 2:
    ui_alert("The selected element has {} connectors. This tool needs a two-ended "
             "valve.".format(len(old_conns)), exitscript=True)

sides = []   # (label, neighbor, neighbor_conn, joints)
for i, vc in enumerate(old_conns):
    found = far_side(vc) if vc.IsConnected else None
    if found is None:
        continue
    neighbor, nconn, joints = found
    label = "Side {}: {} ({} in){}".format(
        i + 1, describe(neighbor), inches(diameter(nconn)),
        "" if neighbor.Pinned else "  [NOT PINNED]")
    sides.append((label, neighbor, nconn, joints, vc))

if not sides:
    ui_alert("The valve has nothing connected on either side, so there is nothing to "
             "attach the new valve to.", exitscript=True)

# ---- 2. Which side to attach to ---------------------------------------------
class SideFilter(ISelectionFilter):
    """Only lets you click the old valve, its joints, or the elements next to them."""
    def __init__(self, allowed):
        self.allowed = allowed

    def AllowElement(self, e):
        return id_value(e.Id) in self.allowed

    def AllowReference(self, r, p):
        return False


def side_for_click(element, point):
    """Which side did the click belong to? Returns an entry of `sides` or None."""
    eid = id_value(element.Id)
    for s in sides:
        _, nb, _, joints, _ = s
        if eid == id_value(nb.Id) or any(eid == id_value(j.Id) for j in joints):
            return s
    if eid == id_value(old.Id):
        best, best_d = None, None
        for s in sides:
            d = s[4].Origin.DistanceTo(point)
            if best is None or d < best_d:
                best, best_d = s, d
        return best
    return None


if len(sides) == 1:
    chosen = sides[0]
elif _T is not None:
    chosen = sides[_T.get("side", 0)]
else:
    allowed = set([id_value(old.Id)])
    for s in sides:
        allowed.add(id_value(s[1].Id))
        for j in s[3]:
            allowed.add(id_value(j.Id))

    chosen = None
    while chosen is None:
        try:
            ref = uidoc.Selection.PickObject(
                ObjectType.Element, SideFilter(allowed),
                "Click the old valve near the end you want to attach to, "
                "or click the pipe/fitting/joint on that side")
        except OperationCanceledException:
            script.exit()
        chosen = side_for_click(doc.GetElement(ref.ElementId), ref.GlobalPoint)

_, neighbor, nconn, chosen_joints, chosen_vc = chosen
neighbor_id = neighbor.Id

# The joints (couplings) on the side you chose stay in the model: the new valve attaches to them.
keep_joint_ids = [j.Id for j in chosen_joints]
keep_joint_idvals = [id_value(j.Id) for j in chosen_joints]
keep_conn_id = None
if chosen_joints and (service_type(chosen_joints[0]) or "").strip().lower() \
        not in [v.lower() for v in KEEP_VALUES]:
    keep_joint_ids = []
    keep_joint_idvals = []
if keep_joint_ids:
    for c in get_connectors(chosen_joints[0]):
        for ref in c.AllRefs:
            try:
                if id_value(ref.Owner.Id) == id_value(old.Id):
                    keep_conn_id = c.Id
            except Exception:
                pass
    if keep_conn_id is None:
        keep_joint_ids = []
        keep_joint_idvals = []
others = [x for x in sides if x is not chosen]
other_nb_id = id_value(others[0][1].Id) if others else None
other_conn_id = others[0][2].Id if others else None
neighbor_conn_id = nconn.Id
target_dia = diameter(nconn)

# ---- 3. Which new valve (any loaded service) --------------------------------
config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    ui_alert("No fabrication configuration is loaded in this model.", exitscript=True)

grouped_all = {}      # service name -> [labels]
grouped_valves = {}   # same, but only valves
lookup = {}       # label -> button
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
            label = "{} | {} > {}".format(sname, gname, button.Name)
            if label in lookup:
                continue
            lookup[label] = button
            grouped_all.setdefault(sname, []).append(label)
            if VALVE_WORD.lower() in (gname + " " + button.Name).lower():
                grouped_valves.setdefault(sname, []).append(label)

if not lookup:
    ui_alert("No fabrication service buttons are loaded.", exitscript=True)

for d in (grouped_all, grouped_valves):
    for k in d:
        d[k].sort()

# show valves only if any were found; "Show everything" in the list switches to all parts
grouped = grouped_valves if grouped_valves else grouped_all

# Default service: the one the selected (old) valve is in (match its ServiceId).
default_service = None
try:
    valve_service_id = old.ServiceId
    for service in config.GetAllLoadedServices():
        if service.ServiceId == valve_service_id and service.Name in grouped:
            default_service = service.Name
            break
except Exception:
    default_service = None
if default_service is None:
    try:
        if _T is None:
            forms.toast("Couldn't read the selected valve's service - showing all services.",
                        title=TITLE)
    except Exception:
        pass

OTHER = u"<< Choose a different service >>"
SHOW_ALL = u"<< Show every part, not just valves >>"
picked_label = None
while picked_label is None:
    if default_service is not None and default_service in grouped:
        items = [OTHER]
        if grouped is not grouped_all:
            items.append(SHOW_ALL)
        picked_label = ui_select(
            items + grouped[default_service],
            title="Swap Valve - {}".format(default_service),
            button_name="Place", multiselect=False, width=LIST_WIDTH, height=LIST_HEIGHT)
        if not picked_label:
            script.exit()
        if picked_label == SHOW_ALL:
            grouped = grouped_all
            picked_label = None
            continue
        if picked_label == OTHER:
            picked_label = None
            default_service = None
            continue
    else:
        picked_label = ui_select(
            grouped, title="Swap Valve - choose the new valve",
            group_selector_title="Service", button_name="Place", multiselect=False,
            width=LIST_WIDTH, height=LIST_HEIGHT)
        if not picked_label:
            script.exit()

button = lookup[picked_label]
condition = pick_condition(button, target_dia)

# ---- 4. Do it ----------------------------------------------------------------
all_joint_ids = []
for _, _, _, joints, _ in sides:
    for j in joints:
        if id_value(j.Id) in keep_joint_idvals:
            continue          # the chosen side's couplings are kept
        all_joint_ids.append(j.Id)

level_id = DB.ElementId.InvalidElementId
try:
    level_id = old.LevelId
except Exception:
    pass
if level_id is None or level_id == DB.ElementId.InvalidElementId:
    try:
        level_id = doc.ActiveView.GenLevel.Id
    except Exception:
        pass

notes = []
pinned_ids = []
cur = {"part": None, "conn": None, "idx": 0}   # the new valve and which of its ends is attached


def place_valve(end_index):
    """Create the new valve, size it, align it to the neighbor and connect (attach side)."""
    # Create at the neighbor's size (Revit picks the matching size condition). The condition
    # overload makes the part at the condition's default size, which may not match the pipe.
    try:
        part = DB.FabricationPart.Create(doc, button, target_dia, target_dia, level_id)
    except Exception as cex:
        notes.append("Couldn't place it at {} in ({}); used the button's size range instead.".format(
            inches(target_dia), str(cex).strip().split("\n")[0]))
        part = DB.FabricationPart.Create(doc, button, condition, level_id)
    conns = get_connectors(part)
    if len(conns) <= end_index:
        raise Exception("The new valve has no connector number {}.".format(end_index + 1))

    if not fit_size(part, conns[end_index].Id, target_dia):
        notes.append("Size: couldn't match the {} in neighbor automatically "
                     "(new valve connector is {} in).".format(
                         inches(target_dia), inches(diameter(get_connectors(part)[end_index]))))
    mover = get_connectors(part)[end_index]

    nb = doc.GetElement(neighbor_id)
    fixed = None
    if keep_joint_ids:
        kj = doc.GetElement(keep_joint_ids[0])
        if kj is not None:
            fixed = connector_by_id(kj, keep_conn_id)
    if fixed is None:
        fixed = connector_by_id(nb, neighbor_conn_id)
    if fixed is None:
        raise Exception("Couldn't find the neighbor's connector after deleting the valve.")

    aligned = DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0)
    if not aligned:
        raise Exception("Revit couldn't align the new valve to the neighbor.")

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
    """Delete the placed valve and any joint Revit added next to it."""
    part = cur["part"]
    ids = List[DB.ElementId]()
    ids.Add(part.Id)
    c = connector_by_id(part, cur["conn"])
    found = far_side(c) if (c is not None and c.IsConnected) else None
    if found is not None:
        for j in found[2]:
            if id_value(j.Id) in keep_joint_idvals:
                continue
            ids.Add(j.Id)
    doc.Delete(ids)


# ---- report: a text file with the state before, the state after and everything tried ---------
import os
import datetime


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


try:
    before_lines = snapshot_lines([old])
except Exception as _ex:
    before_lines = [u"(couldn't record the before state: {})".format(_u(_ex))]


def write_report(status):
    """Save everything about this run to Documents\\CI Tools Snapshots. Returns the path or None."""
    if _T is not None:
        _T["report_status"] = status
        return None     # the test button writes one report for all cases
    try:
        starts = []
        if cur.get("part") is not None:
            starts.append(get_element(id_value(cur["part"].Id)))
        for nid in (id_value(neighbor_id), other_nb_id):
            if nid is not None:
                starts.append(get_element(nid))
        starts.append(get_element(id_value(old.Id)))
        try:
            after_lines = snapshot_lines([e for e in starts if e is not None])
        except Exception as ex2:
            after_lines = [u"(couldn't record the after state: {})".format(_u(ex2))]
        L = []
        L.append(u"SWAP VALVE REPORT  {}  {}".format(BUILD, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        L.append(u"Revit {}  | model: {}".format(doc.Application.VersionNumber, doc.Title))
        L.append(u"New valve picked: {}".format(picked_label))
        L.append(u"Attach side: {}".format(chosen[0]))
        L.append(u"Rules: {}".format(SERVICE_TYPE_RULES))
        L.append(u"Joints deleted: {}  | kept on attach side: {}".format(len(all_joint_ids), len(keep_joint_ids)))
        L.append(u"")
        L.append(u"RESULT: {}".format(status))
        L.append(u"")
        L.append(u"=== LOG ===")
        L.extend([_u(x) for x in stretch_log])
        L.extend([_u(x) for x in notes])
        L.append(u"")
        L.append(u"=== BEFORE ===")
        L.extend(before_lines)
        L.append(u"=== AFTER ===")
        L.extend(after_lines)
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


# ---- PMI values: read from the old valve now, written onto the new one at the end ----------
PMI_PREFIX = "PMI"
pmi_values = []   # (name, storage type, value)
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
            pmi_values.append((name, st, v))
        except Exception:
            pass
except Exception:
    pass
pmi_copied = []
pmi_failed = []


def copy_pmi(part):
    """Write the old valve's PMI values onto the new valve."""
    for name, st, v in pmi_values:
        try:
            p = part.LookupParameter(name)
            if p is None:
                pmi_failed.append("{} (the new valve doesn't have it)".format(name))
                continue
            if p.IsReadOnly:
                pmi_failed.append("{} (read-only on the new valve)".format(name))
                continue
            if p.StorageType != st:
                pmi_failed.append("{} (different value type on the new valve)".format(name))
                continue
            p.Set(v)
            pmi_copied.append(name)
        except Exception as pex:
            pmi_failed.append("{} ({})".format(name, str(pex).strip().split("\n")[0]))


tg = DB.TransactionGroup(doc, TITLE)
tg.Start()

# 4a. pin, delete the old valve and its joints, place and attach the new valve
try:
    with revit.Transaction("Swap Valve - place"):
        for sd in sides:
            nb = sd[1]
            try:
                if not nb.Pinned:
                    nb.Pinned = True
                    pinned_ids.append(id_value(nb.Id))
            except Exception as pex:
                notes.append("Couldn't pin {}: {}".format(
                    describe(nb), str(pex).strip().split("\n")[0]))

        to_delete = List[DB.ElementId]()
        to_delete.Add(old.Id)
        for jid in all_joint_ids:
            to_delete.Add(jid)
        doc.Delete(to_delete)

        place_valve(0)
except Exception as ex:
    tg.RollBack()
    stretch_log.append("Place step failed: {}".format(str(ex).strip().split("\n")[0]))
    rp = write_report("FAILED while placing, nothing changed: {}".format(str(ex).strip().split("\n")[0]))
    ui_alert("Nothing was changed.\n\nRevit reported:\n{}{}\n\n[{}]".format(
        str(ex).strip().split("\n")[0],
        "\n\nReport saved:\n" + rp if rp else "", BUILD), exitscript=True)

# 4b. orientation: rotate in steps or flip the ends, watching the model
try:
    uidoc.Selection.SetElementIds(List[DB.ElementId]([cur["part"].Id]))
    uidoc.RefreshActiveView()
except Exception:
    pass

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
               Text="Adjust the valve, then click Done. Drag this title bar to move the window."/>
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


while True:
    pick = ask_orientation()
    if not pick or pick == CH_DONE:
        break
    try:
        with revit.Transaction("Swap Valve - orientation"):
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
        ui_alert("Couldn't do that:\n{}".format(str(ex).strip().split("\n")[0]))

# 4c. unpin, then connect the other side (stretching a straight pipe)
unpinned = 0
result_ok = None
result_msg = ""
try:
    with revit.Transaction("Swap Valve - connect other side"):
        for n in pinned_ids:
            e = get_element(n)
            if e is None:
                continue
            try:
                if e.Pinned:
                    e.Pinned = False
                    unpinned += 1
            except Exception:
                pass

        if pmi_values and cur["part"] is not None:
            copy_pmi(cur["part"])

        other_nb = get_element(other_nb_id) if other_nb_id is not None else None
        other_nconn = connector_by_id(other_nb, other_conn_id) if other_nb is not None else None
        vfree = None
        for c in get_connectors(cur["part"]):
            if c.Id != cur["conn"]:
                vfree = c
                break

        if other_nb is None or other_nconn is None or vfree is None:
            result_ok = None
        elif vfree.IsConnected:
            result_ok, result_msg = None, "the valve's other end is already connected."
        else:
            result_ok, result_msg = connect_other(other_nb, other_nconn, vfree)
except Exception as ex:
    notes.append("Couldn't finish the other side: {}".format(str(ex).strip().split("\n")[0]))

tg.Assimilate()

# ---- 5. Report ---------------------------------------------------------------
try:
    uidoc.Selection.SetElementIds(List[DB.ElementId]([cur["part"].Id]))
except Exception:
    pass

msg = "Placed: {}\nRemoved the old valve and {} joint(s) (kept {} on the side you attached to). Unpinned {} element(s).".format(
    picked_label.split(" | ")[-1], len(all_joint_ids), len(keep_joint_ids), unpinned)
if result_ok:
    msg += "\nConnected the other side to the new valve. " + result_msg
elif result_ok is False:
    msg += "\nDidn't connect the other side: {}".format(result_msg)
    msg += "\nIt's unpinned so you can finish by hand."
    if stretch_log and _T is None:
        output = script.get_output()
        output.print_md("### Swap Valve - what was tried on the other side")
        for line in stretch_log:
            output.print_md("- " + line)
        msg += "\n(The attempts are logged in the output window.)"
elif result_msg:
    msg += "\nNo connection made on the other side: {}".format(result_msg)
else:
    msg += "\nThere was no other side to connect."
if pmi_values:
    msg += "\nPMI values copied ({}): {}".format(len(pmi_copied), ", ".join(pmi_copied) or "none")
    if pmi_failed:
        msg += "\nPMI values NOT copied: " + "; ".join(pmi_failed)
if notes:
    msg += "\n\n" + "\n".join(notes)
rp = write_report(msg.replace("\n", " | "))
if rp:
    msg += "\n\nReport saved (send me this file if anything is off):\n" + rp
if _T is not None:
    _T["final"] = msg
else:
    forms.alert(msg + "\n\n[" + BUILD + "]", title=TITLE)
