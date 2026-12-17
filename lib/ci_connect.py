# -*- coding: utf-8 -*-
"""Connecting MEP Fabrication parts the way Evolve's Connect Elements tool does.

connect_elements() is the main entry point. The rest are the helpers it uses; Swap Valve imports
several of them too. Revit API code (runs in pyRevit's IronPython 2.7 and in the checks/sim fab
simulator). Every function that touches the model takes the Revit document as `doc`, so nothing
here holds on to a document between runs."""
from System.Collections.Generic import List
from pyrevit import DB

# ---- Settings ---------------------------------------------------------------
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
# What to do with a part of each service type that sits between the valve and the pipe/fitting:
#   "delete" - auto-generated joint: deleted on both sides (Revit re-adds it when connecting)
#   "keep"   - a real part (coupling, adapter, flange): left in place and moved like any part
SERVICE_TYPE_RULES = {"Joint": "delete", "Coupling": "keep"}
JOINT_VALUES = [k for k, v in SERVICE_TYPE_RULES.items() if v == "delete"]
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
GAP_TOL_FT = 0.002                # connectors closer than this (feet) count as touching
LATERAL_TOL_FT = 0.01             # how far a part may sit off the pipe's centerline
STRAIGHT_TYPES = ["Pipework"]     # service type values that are stretchable straight pipe
MAX_CHAIN = 6                     # most fixed-length parts (adapter, flange, joint) to move
LOOSE_MAX_PARTS = 6               # a free group (plug, cap, nipple...) bigger than this isn't slid
OPEN = "open"                     # connect_elements result: everything placed, but a connect failed
# -----------------------------------------------------------------------------


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def is_joint(doc, element):
    """True if the element's service type (see service_type) is one of JOINT_VALUES."""
    val = service_type(doc, element)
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
    for attr in ("ProductLongDescription", "ProductName", "ProductShortDescription", "Alias"):
        try:
            name = getattr(element, attr) or ""
        except Exception:
            name = ""
        if name.strip():
            break
    if not name.strip():
        try:
            name = element.Name
        except Exception:
            name = ""
    if name and name.strip() and name.strip() != "Default":
        return name.strip()
    cat = element.Category.Name if element.Category else "element"
    return "{} {}".format(cat, name).strip()

def get_element(doc, n):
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

def try_stretch(doc, nb, nconn_id, vfree, gap, log):
    """Stretch the straight so its free end meets vfree. Returns (ok, why)."""
    before = snapshot(nb, nconn_id)

    # what we know about this pipe, for the log
    try:
        log.append("Pipe: {} | product list entry: {} | centerline length: {} in | "
                           "gap to close: {} in".format(
                               describe(nb), nb.ProductListEntry,
                               inches(nb.CenterlineLength), inches(gap)))
    except Exception as ex:
        log.append("Pipe info unavailable: {}".format(ex))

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
                log.append("    slid the pipe {} in to bring its end to the target".format(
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
                log.append("{}: gap now {} in, other connections intact: {}".format(
                    tag, inches(remaining), intact))
                if closed and intact:
                    sub.Commit()
                    return True, ""
                if closed and not intact:
                    why = "stretching would disconnect the pipe from what it's attached to"
                sub.RollBack()
            except Exception as ex:
                msg = str(ex).strip().split("\n")[0]
                log.append("{}: {}".format(tag, msg))
                why = msg
                try:
                    sub.RollBack()
                except Exception:
                    pass
    return False, why

def log_part(label, part, log):
    """Add a description of a part and its connectors to the log (printed if connecting fails)."""
    try:
        sp = None
        try:
            p = part.LookupParameter(JOINT_PARAM)
            sp = p.AsString() if p is not None else None
        except Exception:
            pass
        cat = part.Category.Name if part.Category else "no category"
        log.append("{}: {} | category: {} | {}: {} | product list entry: {}".format(
            label, describe(part), cat, JOINT_PARAM, sp,
            getattr(part, "ProductListEntry", "n/a")))
        for c in get_connectors(part):
            z = c.CoordinateSystem.BasisZ
            log.append("    connector {}: origin ({}, {}, {}) in | direction ({}, {}, {}) | "
                               "size {} in | connected: {}".format(
                                   c.Id, inches(c.Origin.X), inches(c.Origin.Y), inches(c.Origin.Z),
                                   round(z.X, 3), round(z.Y, 3), round(z.Z, 3),
                                   inches(diameter(c)), c.IsConnected))
    except Exception as ex:
        log.append("{}: couldn't describe part ({})".format(label, ex))


_fab_config = []   # [(doc, its fab config)]: read once per document, not once per call


def service_type(doc, part):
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
        if not _fab_config or _fab_config[0][0] is not doc:
            _fab_config[:] = [(doc, DB.FabricationConfiguration.GetFabricationConfiguration(doc))]
        return _fab_config[0][1].GetServiceTypeName(part.ServiceType)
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


def is_stretchable_straight(doc, part, near_id, log):
    """A plain straight pipe whose length can be changed."""
    if is_joint(doc, part):
        return False
    ends = axis_ends(part, near_id)
    if ends is None:
        return False
    if abs(ends[0].Radius - ends[1].Radius) > 1e-4:
        return False
    # Adapters and nipples also say "Pipework", so ask the part itself whether it is a straight.
    verdict = is_straight_part(part)
    if verdict is not None:
        log.append("    is a straight pipe: {}".format(verdict))
        return verdict
    st = service_type(doc, part)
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


def align_to(doc, mover, fixed):
    return DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0)


# The Swap Valve Test can make joins fail on purpose (see test_fail_joins). Off in normal use.
_test = {"fail_from": None, "calls": 0}


def test_fail_joins(fail_from):
    """Test hook: from the fail_from-th join on (1 = every join), join() fails as if Revit said no.
    None turns it off. Also restarts the count. Swap Valve calls it before every valve."""
    _test["fail_from"] = fail_from
    _test["calls"] = 0


def mates_directly(a, b):
    """True when two connectors already sit on each other: same point, facing, same size."""
    try:
        return (a.Origin.DistanceTo(b.Origin) <= GAP_TOL_FT
                and a.CoordinateSystem.BasisZ.DotProduct(b.CoordinateSystem.BasisZ) < -0.99
                and abs(diameter(a) - diameter(b)) <= 1e-3)
    except Exception:
        return False


def join(doc, a, b, problems=None):
    """Connect two aligned connectors. ConnectAndCouple first: Revit looks up and adds the joint
    or coupling the service needs, like placing a fitting. Revit says no when the service puts
    nothing between the two (cap screw set to a lug valve, threaded plug or reducing coupling to a
    valve: run 8, Revit 2024); if the ends already sit on each other they're connected directly.
    Anything else returns False and adds {"ids": [the two part ids], "what": "part to part",
    "why": reason} to problems (a list)."""
    _test["calls"] += 1
    why = None
    if _test["fail_from"] is not None and _test["calls"] >= _test["fail_from"]:
        why = "made to fail by the Swap Valve Test"
    else:
        try:
            if DB.FabricationPart.ConnectAndCouple(doc, a, b):
                return True
            why = "Revit said no (ConnectAndCouple returned false)"
        except Exception as ex:
            why = str(ex).strip().split("\n")[0] or "Revit raised an error"
        if mates_directly(a, b):
            try:
                a.ConnectTo(b)
                return True
            except Exception as ex:
                why = u"{}; direct connect failed too: {}".format(why, str(ex).strip().split("\n")[0])
        else:
            why = u"{}; the ends don't sit on each other".format(why)
    if problems is not None:
        try:
            ids = [id_value(a.Owner.Id), id_value(b.Owner.Id)]
            what = u"{} to {}".format(describe(a.Owner), describe(b.Owner))
        except Exception:
            ids, what = [], u"two parts"
        problems.append({"ids": ids, "what": what, "why": why})
    return False


def _open_msg(done, problems, start):
    """Message for an OPEN result: what was done, then each connection Revit refused."""
    return u"{} But Revit wouldn't connect {}. Left open.".format(
        done, u"; ".join(u"{} ({})".format(p["what"], p["why"]) for p in problems[start:]))


def try_move_method(doc, chain, anchor, vfree, log, problems):
    """What Evolve's Connect Elements does: slide the rigid chain (adapter, flange...) to the valve
    while it is still attached to the pipe, and let Revit shorten/lengthen the pipe behind it.
    Returns (True or OPEN, message), or None if this method didn't work (nothing is left changed).
    OPEN: the chain was moved and the pipe stretched, but Revit wouldn't connect it to the valve."""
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

        pipe_now = get_element(doc, pipe_id)
        first_now = get_element(doc, first_id)
        if pipe_now is None or first_now is None:
            raise Exception("a part was replaced while moving")
        near_now = connector_by_id(first_now, first_near)
        gap_left = near_now.Origin.DistanceTo(vfree.Origin)
        far_after = connector_by_id(pipe_now, pipe_far_id).Origin
        far_moved = far_after.DistanceTo(far_before)
        intact = snapshot(pipe_now, pipe_near) == snap_before
        log.append("Move method: moved {} part(s) by {} in; gap left {} in; pipe far end moved {} in; "
                           "pipe length {} -> {} in; pipe connections intact: {}".format(
                               len(chain), inches(vec.GetLength()), inches(gap_left), inches(far_moved),
                               inches(len_before), inches(pipe_now.CenterlineLength), intact))
        if gap_left > GAP_TOL_FT or far_moved > GAP_TOL_FT or not intact:
            raise Exception("Revit didn't stretch the pipe when the part moved")
        start = len(problems)
        joined = join(doc, near_now, vfree, problems)
        done = "Moved {} part(s) to the valve; the pipe changed length by {} in.".format(
            len(chain), inches(abs(pipe_now.CenterlineLength - len_before)))
        sub.Commit()
        if not joined:
            log.append("Move method: moved, but the last connect failed; left open")
            return OPEN, _open_msg(done, problems, start)
        return True, done
    except Exception as ex:
        log.append("Move method didn't work: {}".format(str(ex).strip().split("\n")[0]))
        try:
            sub.RollBack()
        except Exception:
            pass
        return None


def connect_elements(doc, nb, nconn, vfree, log=None, problems=None):
    """Connect an open part end to a run of fab parts, like Evolve's Connect Elements tool:
    the part you connect TO stays put, and the run is moved and stretched to meet it.

    Takes:
      doc    the Revit document. Call it inside an open Transaction: it makes its own
             SubTransaction and rolls that back when it can't line things up (False).
      nb     the first part of the run to bring over (pipe, adapter, flange, coupling, plug...).
      nconn  nb's open connector that should meet vfree. Must not be connected already.
      vfree  the open connector to connect to (Swap Valve: the new valve's free end). Its part
             never moves.
      log    optional list; one line per step and attempt is appended (Swap Valve prints it
             in its report when something fails).
      problems  optional list; one entry per connection Revit refused (see join()), with the
             two part ids so the caller can list them for the user.

    Returns (ok, message):
      True   connected.
      OPEN   ("open") everything was moved and stretched into place, but ConnectAndCouple
             failed on one or more connections. Those stay open, nothing is undone, and each
             one is in problems.
      False  it couldn't line things up (reason in message). The model is as it was before.

    Connections are made with ConnectAndCouple, so Revit adds the joint or coupling the service
    needs, the same as placing a fitting. Where the service puts nothing between two parts that
    already sit on each other, they're connected directly (see join()).

    What it moves, stretches or connects, tried in this order:
      1. A free group with nothing behind it (plug, cap, nipple and cap; up to LOOSE_MAX_PARTS
         fab parts, no straight pipe): slid as one piece onto vfree and connected. A pinned
         plug or cap is unpinned, slid and pinned again.
      2. Otherwise vfree must sit on nconn's axis (within LATERAL_TOL_FT), face it and be the
         same size. It walks out from nb: fixed-length parts (adapter, flange, coupling, joint;
         up to MAX_CHAIN real parts, joints don't count) form a rigid chain, up to the first
         straight pipe that can stretch. Any bend, branch or extra connection stops it.
      3. Move method (like Connect Elements): the chain is moved to vfree while it is still
         attached to the pipe, so Revit lengthens or shortens the pipe behind it; then the chain
         is connected to vfree. This function only accepts it if the pipe's far end did NOT move.
         (Evolve itself can move the far end and everything connected to it, like Revit's Move,
         or error out if that end is pinned. That is not done here.)
      4. If Revit didn't stretch the pipe that way: the chain is disconnected from the pipe,
         each part is aligned and connected to vfree in turn (Revit may re-create parts with
         new ids, so they are found again by walking connectors), then the pipe end is
         stretched to the last part (AdjustEndLength, Left/Right Extension, or the Length
         dimension; a stretch that would break the pipe's other connections is refused) and
         connected. With the Length dimension, if the pipe's far end is open, the whole pipe may
         slide so its far end moves.
    With no chain (nb is the pipe itself) step 3 is skipped and step 4 just stretches the pipe
    and connects it.
    """
    if log is None:
        log = []
    if problems is None:
        problems = []
    start = len(problems)
    if nconn.IsConnected:
        return False, "the end next to the valve is already connected."

    # A free part (plug, cap, nipple and cap...) with nothing behind it: slide it onto the valve.
    loose = connect_loose(doc, nb, nconn, vfree, log, problems)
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
        log_part("Part {} out from the valve".format(len(chain) + 1), part, log)
        ends = axis_ends(part, near)
        if ends is None:
            return False, "the next part in line ({}) bends or branches, so it can't be moved along the pipe.".format(
                describe(part))
        near_c, far_c = ends
        off = near_c.Origin.Subtract(nconn.Origin)
        if off.Subtract(axis.Multiply(off.DotProduct(axis))).GetLength() > LATERAL_TOL_FT:
            return False, "the parts behind the valve aren't in a straight line with it."
        if is_stretchable_straight(doc, part, near, log):
            anchor = (part, near)
            break
        extras = [c for c in get_connectors(part)
                  if c.Id not in (near, far_c.Id) and c.IsConnected]
        if extras:
            return False, "{} has other connections, so it can't be moved along the pipe.".format(
                describe(part))
        chain.append((part, near, far_c.Id))
        if not is_joint(doc, part):
            real_parts += 1
            if real_parts > MAX_CHAIN:
                break
        nref = connected_ref(far_c)
        if nref is None:
            return False, "the line ends at an open end before reaching a pipe that can stretch."
        part, near = nref.Owner, nref.Id
    if anchor is None:
        return False, "no pipe that can stretch within {} parts of the valve (not counting joints).".format(MAX_CHAIN)

    moved = try_move_method(doc, chain, anchor, vfree, log, problems)
    if moved is not None:
        return moved

    chain_ids = [(id_value(c[0].Id), c[1], c[2]) for c in chain]
    anchor_id, anchor_near = id_value(anchor[0].Id), anchor[1]
    vowner_id, vfree_id = id_value(vfree.Owner.Id), vfree.Id

    def cc(eid, cid, what):
        """Fresh connector lookup (parts can be re-created by Revit), with a clear error."""
        el = get_element(doc, eid)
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
        log.append("Step 1 done: chain disconnected from the pipe")

        # 2. move each chain part to the valve, one after another
        target_id, target_cid = vowner_id, vfree_id
        for i, (pid, n, f) in enumerate(chain_ids):
            near_c = cc(pid, n, "near end of part {}".format(i + 1))
            target = cc(target_id, target_cid, "connector to attach part {} to".format(i + 1))
            if not align_to(doc, near_c, target):
                raise Exception("Revit couldn't move part {} to the valve.".format(i + 1))
            log.append("Step 2: part {} aligned".format(i + 1))
            near_c = cc(pid, n, "near end of part {}".format(i + 1))
            target = cc(target_id, target_cid, "connector to attach part {} to".format(i + 1))
            if not join(doc, near_c, target, problems):
                # left open where it is, lined up; carry on from this part's own far end
                log.append("Step 2: part {} lined up but NOT connected (left open)".format(i + 1))
                found_part, found_near = get_element(doc, pid), n
                fe = axis_ends(found_part, found_near) if found_part is not None else None
                if fe is None:
                    raise Exception("couldn't find the far end of part {} after moving it.".format(i + 1))
                target_id, target_cid = pid, fe[1].Id
                continue
            log.append("Step 2: part {} connected".format(i + 1))
            # Revit may have swapped the part for a new element: find what is attached now
            tc = cc(target_id, target_cid, "connector part {} was attached to".format(i + 1))
            cur_c, found_part, found_near = tc, None, None
            for _ in range(MAX_JOINT_CHAIN + 1):
                ref = connected_ref(cur_c)
                if ref is None:
                    break
                if is_joint(doc, ref.Owner):
                    others = [c for c in get_connectors(ref.Owner) if c.Id != ref.Id and c.IsConnected]
                    if not others:
                        break
                    cur_c = others[0]
                    continue
                found_part, found_near = ref.Owner, ref.Id
                break
            if found_part is None:
                raise Exception("part {} no longer shows as connected to the valve.".format(i + 1))
            log.append("Step 2: part {} id was {}, now {}".format(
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
        log.append("Step 3: gap to close {} in".format(inches(gap)))
        if abs(gap) > GAP_TOL_FT:
            apart = get_element(doc, anchor_id)
            ok, why = try_stretch(doc, apart, anchor_near, target, gap, log)
            if not ok:
                raise Exception(why)
        a_c = cc(anchor_id, anchor_near, "pipe end")
        t_c = cc(target_id, target_cid, "end of the last moved part")
        if not join(doc, t_c, a_c, problems):
            log.append("Step 3: pipe stretched but NOT connected (left open)")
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
    if len(problems) > start:
        return OPEN, _open_msg(info, problems, start)
    return True, info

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


def connect_loose(doc, nb, nconn, vfree, log, problems):
    """Slide a free group (plug, cap...) onto the new valve's open end and connect it.
    Returns (ok, message) with ok True, OPEN or False; None when the far side isn't a free group.
    OPEN: slid into place, but Revit wouldn't connect it (left open there)."""
    group, pinned = loose_group(nb, set([id_value(vfree.Owner.Id)]))
    if group is None:
        return None
    what = describe(nb)
    log.append("Far side is a free part group ({} part(s), starting with {}): sliding it onto the valve".format(
        len(group), what))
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
    # A pinned plug or cap with nothing behind it can't break anything: unpin, slide, pin again.
    repin = [e for e in group if e.Pinned]
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        for e in repin:
            e.Pinned = False
        ids = List[DB.ElementId]()
        for e in group:
            ids.Add(e.Id)
        DB.ElementTransformUtils.MoveElements(doc, ids, vec)
        doc.Regenerate()
        nb_now = get_element(doc, nb_id)
        near = connector_by_id(nb_now, nconn_id) if nb_now is not None else None
        if near is None:
            raise Exception("lost track of the {} after moving it.".format(what))
        start = len(problems)
        joined = join(doc, near, vfree, problems)
        doc.Regenerate()
        for gid in group_ids:
            e = get_element(doc, gid)
            if e is None:
                raise Exception("a part of the free group was replaced while connecting.")
            if snapshot(e, nconn_id if gid == nb_id else None) != before[gid]:
                raise Exception("connecting pulled the free group apart.")
        for e in repin:
            get_element(doc, id_value(e.Id)).Pinned = True
        sub.Commit()
    except Exception as ex:
        try:
            sub.RollBack()
        except Exception:
            pass
        return False, str(ex).strip().split("\n")[0]
    done = "Slid the free part(s) on the other side ({}) onto the valve by {} in{}.".format(
        what, inches(vec.GetLength()), " (unpinned, slid and pinned again)" if repin else "")
    if not joined:
        return OPEN, _open_msg(done, problems, start)
    return True, done
