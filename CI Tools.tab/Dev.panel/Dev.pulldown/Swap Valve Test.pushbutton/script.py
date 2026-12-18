# -*- coding: utf-8 -*-
__title__ = "Swap Valve\nTest"
__doc__ = ("Builds short test runs (pipe-valve-pipe, a valve with a plug on a tee branch, a batch of valves) in "
           "the common services, runs the real Swap Valve button on them, checks the result, and writes a "
           "pass/fail report. Every case is undone when it finishes, so nothing is left in the model. "
           "Click: quick test (about 11 cases). Shift+click: every case.")

import os
import io
import json
import time
import datetime
import traceback
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script
import ci_ui

TITLE = "Swap Valve Test"
TEST_BUILD = "test 10.1"
ui = ci_ui.UI(TITLE, build=TEST_BUILD, dev=True)

# ---- What to test -----------------------------------------------------------
# Services in Chris's config (names as Revit lists them). Missing ones are reported and skipped.
SERVICES = [
    "Mechanical Piping: CHWS (CS Grooved Victaulic)",
    "Mechanical Piping: CHWS (CU Victaulic)",
    "Mechanical Piping: HHWS (CU Soldered Nibco)",
    "Mechanical Piping: HHWS (CU Solder Nibco x BW Weld Bend)",
    "Mechanical Piping: HHWS (CU Viega ProPress)",
    "Plumbing - Water: DCW (CU Soldered Nibco)",
    "Plumbing - Water: DCW (CU Viega ProPress)",
]
SIZES_IN = [1.0, 3.0]                    # every service
EXTRA_SIZES_IN = {"Grooved": [4.0]}      # added where the service name contains the key
REDUCER_SIZE_IN = 3.0                    # the reducer case runs at this size
# Swap kinds per service and size:
#   same   - a valve from the same service with the same end connectors
#   ends   - a valve from the same service with different end connectors
#   cross  - a valve from another service of the same system (HHWS -> HHWS, DCW -> DCW)
SWAP_KINDS = ["same", "ends", "cross"]
# Build 21 cases:
#   plug     - a valve on a tee branch with a plug (or cap) on its other end (a drain/vent)
#   rotation - the valve is turned about the pipe first; the new valve must match it
#   batch    - several valves swapped in one click, plus one of another system that must be skipped
#   loop     - one valve swapped, then the others clicked one by one (keep-swapping step)
PLUG_SIZE_IN = 1.0
PLUG_WORDS = ["plug", "cap"]            # preferred first
TEE_NOT = ["reduc", "wye", "lateral", "cross", "tap", "olet", "saddle"]
ROTATIONS_FULL = [0, 45, 90, 180]
ROTATION_QUICK = 90
BATCH_SIZES_FULL = [5, 20]
BATCH_SIZE_QUICK = 3
SIDE_PORT_SIZES_IN = [3.0, 4.0]          # where to look for a valve with a side port (like the ML233E)
SIDE_PORT_PROBES = 60                   # valve buttons tried per service and size for that
SIDE_PORT_HINTS = ["butterfly", "lug", "ml233"]   # tried first
LOOP_SIZE = 3                           # click cases: runs of one system (+ 1 run of another system)
VALVE_WORD = "valve"            # same rule as Swap Valve: palette or button name contains this
REDUCER_WORDS = ["concentric reducer", "reducing coupling", "reducer"]   # preferred first
NOT_REDUCER = ["tee", "elbow", "ell", "wye", "closet", " 90", " 45", "bush", "eccentric"]
MAX_VALVE_PROBES = 150          # buttons tried per service and size when looking for valves
SIZE_TOL_FT = 0.002
GAP_TOL_FT = 0.002
# A gap up to this, between two parts Revit reports connected, is a note, not a failure (Chris, 2026-12-17:
# "if it's all connected, it's done"). Seen: 0.032 in where Revit adds a lug bolt-up (runs 7 and 9).
CONNECTED_GAP_NOTE_FT = (1.0 / 16.0) / 12.0


def _tab_folder(path):
    """The CI Tools.tab folder above this script, wherever the button sits (panel or pulldown)."""
    d = os.path.dirname(os.path.abspath(path))
    while d and not d.lower().endswith(".tab"):
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return d


SWAP_SCRIPT = os.path.join(_tab_folder(__file__), "Piping.panel", "Swap Valve.pushbutton", "script.py")
JOINT_TYPES = ["joint", "coupling", "weld"]
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
app = doc.Application


def u(v):
    try:
        return unicode(v)
    except Exception:
        return str(v)


def first_line(ex):
    return u(ex).strip().split("\n")[0]


def id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def get_connectors(element):
    cm = None
    try:
        cm = element.ConnectorManager
    except Exception:
        cm = None
    if cm is None:
        try:
            cm = element.MEPModel.ConnectorManager
        except Exception:
            cm = None
    if cm is None:
        return []
    return sorted([c for c in cm.Connectors], key=lambda c: c.Id)


def dia(c):
    try:
        return c.Radius * 2.0
    except Exception:
        return 0.0


def inch(ft):
    return round(ft * 12.0, 3)


config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    ui.stop("No fabrication configuration is loaded in this model", kind="err")
if not os.path.isfile(SWAP_SCRIPT):
    ui.stop("Can't find the Swap Valve script", SWAP_SCRIPT, kind="err")


def conn_label(c):
    try:
        cid = c.GetFabricationConnectorInfo().BodyConnectorId
        return u"{}: {}".format(config.GetFabricationConnectorGroup(cid),
                                config.GetFabricationConnectorName(cid))
    except Exception:
        return u"?"


def stype(part):
    try:
        return config.GetServiceTypeName(part.ServiceType)
    except Exception:
        return None


def em_type(part):
    try:
        p = part.LookupParameter("eM_Service Type")
        if p is not None and p.HasValue:
            return p.AsString() or p.AsValueString()
    except Exception:
        pass
    return None


def is_jointish(part):
    t = (stype(part) or "").lower()
    return t in JOINT_TYPES


def describe(part):
    if part is None:
        return u"(missing)"
    try:
        name = part.ProductLongDescription or part.Name
    except Exception:
        try:
            name = part.Name
        except Exception:
            name = u"?"
    return u"{} [{} | {} | id {}]".format(u(name), u(stype(part)), u(service_name(part)),
                                         id_value(part.Id))


def service_name(part):
    try:
        return part.ServiceName
    except Exception:
        return None


def system_of(service_name_text):
    """'Mechanical Piping: HHWS (CU Soldered Nibco)' -> 'HHWS'."""
    t = service_name_text or ""
    if ":" in t:
        t = t.split(":", 1)[1]
    t = t.strip()
    return t.split(" ")[0].strip().upper() if t else ""


def partner(c):
    """(owner, connector) physically connected to c, or None."""
    if not c.IsConnected:
        return None
    for ref in c.AllRefs:
        try:
            if ref.ConnectorType == DB.ConnectorType.Logical:
                continue
        except Exception:
            pass
        o = ref.Owner
        if o is None or isinstance(o, DB.MEPSystem):
            continue
        if id_value(o.Id) == id_value(c.Owner.Id):
            continue
        return o, ref
    return None


# ---- Level, failures ------------------------------------------------------
level_id = DB.ElementId.InvalidElementId
try:
    level_id = doc.ActiveView.GenLevel.Id
except Exception:
    pass
if level_id is None or level_id == DB.ElementId.InvalidElementId:
    try:
        level_id = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))[0].Id
    except Exception:
        ui.stop("No level found in this model", kind="err")

failure_log = []


def on_failures(sender, args):
    """Warnings are logged and dismissed; errors are logged and the transaction rolls back,
    so no Revit dialog stops the run."""
    try:
        fa = args.GetFailuresAccessor()
        has_error = False
        for m in fa.GetFailureMessages():
            sev = m.GetSeverity()
            failure_log.append(u"{}: {}".format(u(sev), u(m.GetDescriptionText())))
            if sev == DB.FailureSeverity.Warning:
                fa.DeleteWarning(m)
            else:
                has_error = True
        if has_error:
            args.SetProcessingResult(DB.FailureProcessingResult.ProceedWithRollBack)
    except Exception as ex:
        failure_log.append(u"(failure handler: {})".format(first_line(ex)))


# ---- Finding buttons ------------------------------------------------------
services = {}
for s in config.GetAllLoadedServices():
    services[s.Name] = s


def palettes(service):
    try:
        n = service.PaletteCount
        gn = service.GetPaletteName
    except AttributeError:
        n = service.GroupCount
        gn = service.GetGroupName
    return [(g, gn(g)) for g in range(n)]


def buttons(service, want):
    """want(palette_name, button) -> bool. Yields (palette_name, button)."""
    for g, gname in palettes(service):
        for b in range(service.GetButtonCount(g)):
            try:
                btn = service.GetButton(g, b)
                if btn.IsAHanger:
                    continue
                if want(gname, btn):
                    yield gname, btn
            except Exception:
                continue


def create(button, d):
    """New part at size d (feet). Product-list parts are switched to the entry that fits."""
    part = DB.FabricationPart.Create(doc, button, d, d, level_id)
    doc.Regenerate()
    if not all(abs(dia(c) - d) <= SIZE_TOL_FT for c in get_connectors(part)[:1]):
        try:
            if part.IsProductList():
                for i in range(part.GetProductListEntryCount()):
                    part.ProductListEntry = i
                    doc.Regenerate()
                    if abs(dia(get_connectors(part)[0]) - d) <= SIZE_TOL_FT:
                        break
        except Exception:
            pass
    return part


def inline_two_end(part, d, both_same=True):
    cs = get_connectors(part)
    if len(cs) != 2:
        return False
    if both_same and not all(abs(dia(c) - d) <= SIZE_TOL_FT for c in cs):
        return False
    z0 = cs[0].CoordinateSystem.BasisZ
    z1 = cs[1].CoordinateSystem.BasisZ
    return z0.DotProduct(z1) < -0.99


def inline_pair(part):
    """The two in-line end connectors of a valve (a side port, like on the ML233E, is left out),
    or None. A two-connector part gives both."""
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
            if off.Subtract(za.Multiply(off.DotProduct(za))).GetLength() < 0.01:
                return [a, b]
    return None


def side_ports(part):
    pair = inline_pair(part) or []
    ids = [c.Id for c in pair]
    return [c for c in get_connectors(part) if c.Id not in ids]


def side_port_ends(part, d):
    """Ends of a valve with in-line ends of size d plus an open side port, or None."""
    cs = get_connectors(part)
    pair = inline_pair(part)
    if len(cs) < 3 or pair is None or not all(abs(dia(c) - d) <= SIZE_TOL_FT for c in pair):
        return None
    if any(c.IsConnected for c in side_ports(part)):
        return None
    if (stype(part) or "").lower() in JOINT_TYPES:
        return None
    return tuple(sorted(conn_label(c) for c in pair))


def probe(button, d, check):
    """Place the button in a rolled-back sub-transaction. Returns check(part) or None."""
    st = DB.SubTransaction(doc)
    st.Start()
    try:
        part = create(button, d)
        return check(part)
    except Exception:
        return None
    finally:
        try:
            st.RollBack()
        except Exception:
            pass


def find_straight(service, d):
    for gname, btn in buttons(service, lambda g, b: b.IsStraight):
        if probe(btn, d, lambda p: inline_two_end(p, d) or None):
            return btn
    return None


def valve_ends(part, d):
    if not inline_two_end(part, d):
        return None
    if (stype(part) or "").lower() in JOINT_TYPES:
        return None
    return tuple(sorted(conn_label(c) for c in get_connectors(part)))


def valve_candidates(service, d):
    """Valves of this service that place at size d as an in-line two-ended part.
    Yields (palette, button, ends)."""
    tried = 0
    for gname, btn in buttons(service, lambda g, b: (not b.IsStraight) and
                              VALVE_WORD in (g + " " + b.Name).lower()):
        tried += 1
        if tried > MAX_VALVE_PROBES:
            return
        ends = probe(btn, d, lambda p: valve_ends(p, d))
        if ends:
            yield gname, btn, ends


def pick_valves(service, d):
    """original, same-ends and different-ends valves of one service. Values: (palette, button, ends)."""
    found = {"orig": None, "same": None, "ends": None}
    for cand in valve_candidates(service, d):
        if found["orig"] is None:
            found["orig"] = cand
            continue
        if found["same"] is None and cand[2] == found["orig"][2]:
            found["same"] = cand
        elif found["ends"] is None and cand[2] != found["orig"][2]:
            found["ends"] = cand
        if found["same"] is not None and found["ends"] is not None:
            break
    return found


def pick_cross(service, d, orig_ends):
    """A valve from a sibling service (same system). Prefers different end connectors."""
    system = system_of(service.Name)
    fallback = None
    for name in sorted(services):
        if name == service.Name or system_of(name) != system:
            continue
        for cand in valve_candidates(services[name], d):
            if cand[2] != orig_ends:
                return name, cand
            if fallback is None:
                fallback = (name, cand)
            break
    return fallback


def find_reducer(service, d):
    """A two-ended in-line reducer whose big end is d. Returns (button, small diameter)."""
    def is_red(g, b):
        n = b.Name.lower()
        return (not b.IsStraight) and "reduc" in n and not any(w in n for w in NOT_REDUCER)
    cands = list(buttons(service, is_red))

    def rank(item):
        n = item[1].Name.lower()
        for i, w in enumerate(REDUCER_WORDS):
            if w in n:
                return i
        return len(REDUCER_WORDS)
    cands.sort(key=rank)
    for gname, btn in cands:
        def check(p):
            if not inline_two_end(p, d, both_same=False):
                return None
            ds = sorted(dia(c) for c in get_connectors(p))
            if abs(ds[1] - d) <= SIZE_TOL_FT:
                return ds[0]
            return None
        small = probe(btn, d, check)
        if small:
            return btn, small
    return None


def find_tee(service, d):
    def is_tee(g, b):
        n = b.Name.lower()
        return (not b.IsStraight) and "tee" in n and not any(w in n for w in TEE_NOT)

    def check(p):
        cs = get_connectors(p)
        if len(cs) != 3 or not all(abs(dia(c) - d) <= SIZE_TOL_FT for c in cs):
            return None
        return True if branch_of(p) is not None else None
    for gname, btn in buttons(service, is_tee):
        if probe(btn, d, check):
            return btn
    return None


def find_plug(service, d, word):
    """A part with `word` (plug, cap) in its name that goes on a valve end of size d."""
    def check(p):
        cs = get_connectors(p)
        if len(cs) not in (1, 2) or abs(dia(cs[0]) - d) > SIZE_TOL_FT:
            return None
        return True
    for gname, btn in buttons(service, lambda g, b: (not b.IsStraight) and word in b.Name.lower()):
        if probe(btn, d, check):
            return btn
    return None


# ---- Building one test run --------------------------------------------------
def join(a, b, log):
    DB.FabricationPart.AlignPartByConnectors(doc, a, b, 0.0)
    doc.Regenerate()
    ok = False
    try:
        ok = DB.FabricationPart.ConnectAndCouple(doc, a, b)
    except Exception as ex:
        log.append(u"ConnectAndCouple failed: {}".format(first_line(ex)))
    if not ok:
        try:
            a.ConnectTo(b)
            ok = True
            log.append(u"connected with ConnectTo (no coupling added)")
        except Exception as ex:
            log.append(u"ConnectTo failed: {}".format(first_line(ex)))
    doc.Regenerate()
    return ok


def free_conn(part, exclude_ids=()):
    for c in get_connectors(part):
        if not c.IsConnected and c.Id not in exclude_ids:
            return c
    return None


def build_run(service, straight, valve_btn, d, reducer=None, rotate_deg=0.0):
    """pipe1 - valve - (reducer) - pipe2, joined the way placing by hand would. With rotate_deg the
    valve is turned about the pipe before pipe2 goes on. Returns dict of element ids."""
    log = []
    p1 = create(straight, d)
    c1 = get_connectors(p1)[1]
    v = create(valve_btn, d)
    if not join(inline_pair(v)[0], c1, log):
        raise Exception("couldn't connect the valve to the first pipe")
    v = doc.GetElement(v.Id)
    frame_before = frame_of(v)
    if rotate_deg:
        import math
        DB.FabricationPart.RotateConnectedPartByConnector(doc, inline_pair(v)[0], math.radians(rotate_deg))
        doc.Regenerate()
        v = doc.GetElement(v.Id)
    turned = roll_between(frame_of(v), frame_before, inline_pair(v)[0].CoordinateSystem.BasisZ)
    log.append(u"valve turned {} deg (asked {})".format(None if turned is None else round(turned, 2), rotate_deg))
    nxt = inline_pair(v)[1]
    red_id = None
    pipe2_d = d
    if reducer is not None:
        r = create(reducer[0], d)
        big = [c for c in get_connectors(r) if abs(dia(c) - d) <= SIZE_TOL_FT][0]
        if not join(big, nxt, log):
            raise Exception("couldn't connect the reducer to the valve")
        r = doc.GetElement(r.Id)
        red_id = r.Id
        nxt = free_conn(r)
        pipe2_d = dia(nxt)
    p2 = create(straight_for(service, pipe2_d) or straight, pipe2_d)
    if not join(get_connectors(p2)[0], nxt, log):
        raise Exception("couldn't connect the second pipe")
    return {"pipe1": p1.Id, "valve": v.Id, "reducer": red_id, "pipe2": p2.Id, "log": log,
            "turned": turned}


def branch_of(tee):
    """(run end 1, run end 2, branch) connectors of a tee, or None."""
    cs = get_connectors(tee)
    if len(cs) != 3:
        return None
    for i in range(3):
        a, b = [cs[j] for j in range(3) if j != i]
        if a.CoordinateSystem.BasisZ.DotProduct(b.CoordinateSystem.BasisZ) < -0.99 and \
                abs(cs[i].CoordinateSystem.BasisZ.DotProduct(a.CoordinateSystem.BasisZ)) < 0.01:
            return a, b, cs[i]
    return None


def build_tee_plug(service, straight, tee_btn, valve_btn, plug_btn, d, valve_end=0):
    """pipe1 - tee - pipe2, a valve on the tee branch and a plug (or cap) on the valve, like a drain.
    valve_end: which valve connector goes on the tee (so both side orders get tested)."""
    log = []
    tee = create(tee_btn, d)
    ends = branch_of(tee)
    if ends is None:
        raise Exception("the tee isn't a straight-through tee")
    p1 = create(straight, d)
    if not join(get_connectors(p1)[1], ends[0], log):
        raise Exception("couldn't connect pipe 1 to the tee")
    p2 = create(straight, d)
    if not join(get_connectors(p2)[0], branch_of(doc.GetElement(tee.Id))[1], log):
        raise Exception("couldn't connect pipe 2 to the tee")
    v = create(valve_btn, d)
    if not join(inline_pair(v)[valve_end], branch_of(doc.GetElement(tee.Id))[2], log):
        raise Exception("couldn't connect the valve to the tee branch")
    v = doc.GetElement(v.Id)
    plug = create(plug_btn, d)
    if not join(get_connectors(plug)[0], inline_pair(v)[1 - valve_end], log):
        raise Exception("couldn't connect the plug to the valve")
    return {"pipe1": p1.Id, "pipe2": p2.Id, "tee": tee.Id, "valve": v.Id, "plug": plug.Id,
            "reducer": None, "log": log}


_straights = {}


def straight_for(service, d):
    key = (service.Name, round(d, 5))
    if key not in _straights:
        _straights[key] = find_straight(service, d)
    return _straights[key]


def is_straight(part):
    try:
        return isinstance(part.Location, DB.LocationCurve)
    except Exception:
        return False


def chain_from(conn, stop_ids):
    """Walk outward from a connector through in-line two-ended parts (joints, couplings, bolt sets,
    gaskets, flange adapters...) until a straight pipe, a part in stop_ids, a branch or an open end.
    Returns (parts passed, the part it stopped at or None)."""
    passed = []
    cur = conn
    for _ in range(20):
        pr = partner(cur)
        if pr is None:
            return passed, None
        owner, ref = pr
        if id_value(owner.Id) in stop_ids or is_straight(owner):
            return passed, owner
        others = [c for c in get_connectors(owner) if c.Id != ref.Id]
        if len(others) != 1:
            return passed, owner
        passed.append(owner)
        cur = others[0]
    return passed, None


def gaps(part_ids):
    """Largest distance between connected connector pairs among these parts (feet)."""
    return gap_where(part_ids)[0]


def gap_where(part_ids):
    """(largest gap in feet, text naming the two connectors where it is)."""
    worst, where = 0.0, u""
    for eid in part_ids:
        e = doc.GetElement(eid)
        if e is None:
            continue
        for c in get_connectors(e):
            pr = partner(c)
            if pr is not None:
                d = c.Origin.DistanceTo(pr[1].Origin)
                if d > worst:
                    worst = d
                    where = u"between {} ({}) and {} ({})".format(
                        describe(e), conn_label(c), describe(pr[0]), conn_label(pr[1]))
    return worst, where


def reachable(start):
    """Every element connected to start (through any number of connections)."""
    out = {id_value(start.Id): start}
    todo = [start]
    while todo:
        e = todo.pop()
        for c in get_connectors(e):
            pr = partner(c)
            if pr is not None and id_value(pr[0].Id) not in out:
                out[id_value(pr[0].Id)] = pr[0]
                todo.append(pr[0])
    return out


def set_pmi_test_values(valve):
    """Puts a test value in every writable PMI parameter of the valve. Returns {name: value}."""
    vals = {}
    for p in valve.Parameters:
        try:
            name = p.Definition.Name
            if not name.startswith("PMI") or p.IsReadOnly:
                continue
            st = p.StorageType
            if st == DB.StorageType.String:
                v = u"TEST " + name
            elif st == DB.StorageType.Integer:
                v = 7
            elif st == DB.StorageType.Double:
                v = 1.25
            else:
                continue
            if p.Set(v):
                vals[name] = v
        except Exception:
            pass
    return vals


def read_param(e, name):
    try:
        p = e.LookupParameter(name)
        if p is None or not p.HasValue:
            return None
        st = p.StorageType
        if st == DB.StorageType.String:
            return p.AsString()
        if st == DB.StorageType.Integer:
            return p.AsInteger()
        if st == DB.StorageType.Double:
            return p.AsDouble()
    except Exception:
        pass
    return None


# ---- Running Swap Valve -----------------------------------------------------
SWAP_CODE = compile(io.open(SWAP_SCRIPT, encoding="utf-8").read().replace(u"\r\n", u"\n")
                    .encode("utf-8"), SWAP_SCRIPT, "exec")


def label_matches(label, target_service, target_btn_name, target_palette):
    return label.endswith(u"{} > {}".format(target_palette, target_btn_name)) and \
        label.startswith(target_service + u" | ")


def _exec_swap(ns):
    exec(SWAP_CODE, ns)


def run_swap(valve_ids, target_service, target_palette, target_btn, extra_ids=(), loop_ids=(),
             targets=None, schedule=False, hooks=None):
    """Runs the real Swap Valve script on these valves (and extra selected elements), answering
    its prompts: picks the target valve from the list (targets: system -> (service, palette, button)
    or None to cancel the window for that system); the clicks come from loop_ids."""
    picks = []

    def select(items):
        if isinstance(items, dict):
            items = [lb for labels in items.values() for lb in labels]
        tgt = (target_service, target_palette, target_btn)
        if targets is not None and T.get("picking_system") in targets:
            tgt = targets[T.get("picking_system")]
            if tgt is None:
                picks.append(u"(cancelled)")
                return None
        for lb in items:
            if label_matches(lb, tgt[0], tgt[2].Name, tgt[1]):
                picks.append(lb)
                return lb
        picks.append(u"(no matching entry)")
        return None

    T = {"select": select, "alerts": [], "loop_ids": [id_value(x) for x in loop_ids], "schedule": schedule}
    T.update(hooks or {})
    ids = list(valve_ids) + list(extra_ids)
    uidoc.Selection.SetElementIds(List[DB.ElementId](ids))
    ns = {"__name__": "__main__", "__file__": SWAP_SCRIPT, "__ci_test__": T}
    crash = None
    try:
        _exec_swap(ns)
    except SystemExit as ex:
        crash = u"stopped: {}".format(first_line(ex))
    except Exception as ex:
        crash = u"crashed: {}\n{}".format(first_line(ex), traceback.format_exc())
    T["picks"] = picks
    T["crash"] = crash
    return ns, T


def swap_log(T):
    out = []
    for r in list(T.get("results") or []) + list(T.get("skipped") or []):
        out.append(u"[{} {}] {}".format(r.get("status"), r.get("old_id"), u(r.get("reason") or r.get("result_msg") or u"")))
        out.extend(u(x) for x in r.get("log") or [])
        out.extend(u"note: " + u(x) for x in r.get("notes") or [])
    return out


def frame_of(part):
    try:
        t = part.GetTransform()
        return dict((n, getattr(t, n)) for n in ("BasisZ", "BasisY", "BasisX"))
    except Exception:
        return None


def roll_between(f_new, f_old, axis):
    """Degrees between two parts' frames about axis (None if it can't be told)."""
    import math
    if f_new is None or f_old is None:
        return None
    for n in ("BasisZ", "BasisY", "BasisX"):
        a = f_new[n].Subtract(axis.Multiply(f_new[n].DotProduct(axis)))
        b = f_old[n].Subtract(axis.Multiply(f_old[n].DotProduct(axis)))
        if a.GetLength() < 0.5 or b.GetLength() < 0.5:
            continue
        a = a.Normalize()
        b = b.Normalize()
        return math.degrees(math.atan2(a.CrossProduct(b).DotProduct(axis), max(-1.0, min(1.0, a.DotProduct(b)))))
    return None


# ---- Tags (tested when this model has a fab pipework tag type and the view takes tags) ----------
def tag_type_id():
    try:
        tid = DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_FabricationPipeworkTags) \
            .WhereElementIsElementType().FirstElementId()
        if tid is not None and tid != DB.ElementId.InvalidElementId:
            return tid
    except Exception:
        pass
    return None


def add_test_tag(valve):
    """Tags the valve in the active view. Returns (head point, None) or (None, why not)."""
    tid = tag_type_id()
    if tid is None:
        return None, u"no MEP Fabrication Pipework tag type loaded"
    st = DB.SubTransaction(doc)
    st.Start()
    try:
        c = get_connectors(valve)
        mid = c[0].Origin.Add(c[1].Origin).Multiply(0.5)
        head = mid.Add(DB.XYZ(1.0, 1.0, 0.0))
        DB.IndependentTag.Create(doc, tid, doc.ActiveView.Id, DB.Reference(valve), True,
                                 DB.TagOrientation.Horizontal, head)
        st.Commit()
        return head, None
    except Exception as ex:
        try:
            st.RollBack()
        except Exception:
            pass
        return None, u"couldn't tag in the active view: {}".format(first_line(ex))


def tags_on(part):
    out = []
    try:
        for t in DB.FilteredElementCollector(doc).OfClass(DB.IndependentTag):
            try:
                if id_value(part.Id) in [id_value(x) for x in t.GetTaggedLocalElementIds()]:
                    out.append(t)
            except Exception:
                pass
    except Exception:
        pass
    return out


# ---- One case ---------------------------------------------------------------
class Checks(object):
    def __init__(self, res):
        self.res = res

    def check(self, name, ok, detail=u""):
        self.res["checks"].append({"check": name, "ok": bool(ok), "detail": u(detail)})
        return ok

    def safe(self, name, fn):
        """fn() -> (ok, detail). An error inside fn fails this check only."""
        try:
            ok, detail = fn()
        except Exception as ex:
            ok, detail = False, u"check itself failed: {} | {}".format(
                first_line(ex), traceback.format_exc().strip().split("\n")[-2].strip())
        return self.check(name, ok, detail)


def build_in(case, fn, C):
    """Runs fn() in a transaction. Returns its result, or None (with a failed check)."""
    t = DB.Transaction(doc, "Swap Valve Test - build")
    t.Start()
    try:
        built = fn()
        t.Commit()
    except Exception as ex:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        C.check("build the test run", False, first_line(ex))
        return None
    if t.GetStatus() != DB.TransactionStatus.Committed:
        C.check("build the test run", False, u"Revit rolled the build back: " + u"; ".join(failure_log))
        return None
    return built


def new_part_of(T, n=0):
    try:
        r = T.get("results")[n]
        return doc.GetElement(DB.ElementId(r["new_id"])) if r.get("new_id") is not None else None
    except Exception:
        return None


def common_checks(C, new, stop_ids, max_id, pmi, res):
    """Checks every single swap gets: both ends connected, no gaps, no strays, PMI copied."""
    conns = inline_pair(new) or get_connectors(new)
    sides = []
    for c in conns:
        try:
            joints, end = chain_from(c, stop_ids)
            sides.append({"between": [describe(x) for x in joints],
                          "end": describe(end) if end is not None else None,
                          "end_id": id_value(end.Id) if end is not None else None})
        except Exception as ex:
            sides.append({"between": [], "end": u"(couldn't walk: {})".format(first_line(ex)), "end_id": None})
    res["new_sides"] = sides
    C.safe("both ends of the new valve connected", lambda: (
        all(c.IsConnected for c in conns),
        u", ".join(u"{}: {}".format(conn_label(c), c.IsConnected) for c in conns)))
    net = reachable(new)

    def c_gaps():
        # gap_where only looks at pairs Revit reports connected
        worst, where = gap_where([e.Id for e in net.values()])
        note = u" (connected; noted, under 1/16 in)" if GAP_TOL_FT < worst <= CONNECTED_GAP_NOTE_FT else u""
        return worst <= CONNECTED_GAP_NOTE_FT, u"largest {} in{}{}".format(
            inch(worst), u" " + where if where else u"", note)
    C.safe("no gaps at any connection", c_gaps)

    def c_strays():
        strays = []
        for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart):
            if id_value(e.Id) > max_id and id_value(e.Id) not in net:
                strays.append(describe(e))
        return not strays, u"; ".join(strays)
    C.safe("no leftover or loose parts", c_strays)

    def c_pmi():
        missing = []
        for name, v in pmi.items():
            got = read_param(new, name)
            if got != v:
                missing.append(u"{} = {}".format(name, u(got)))
        return not missing, ((u"not copied: " + u"; ".join(missing)) if missing else u"{} values".format(len(pmi)))
    C.safe("PMI values copied", c_pmi)
    return set(s["end_id"] for s in sides), net


def window_check(C, T, service_full):
    """The new-valve window opened on the valve's own service and listed only its system."""
    def c():
        offered = (T.get("offered") or [[]])[0]
        sysname = system_of(service_full)
        ok = bool(offered) and offered[0] == service_full and all(system_of(x) == sysname for x in offered)
        return ok, u"listed: {}".format(u"; ".join(offered[:6]) or u"(nothing recorded)")
    C.safe("the window opened on the valve's own service, with only its system", c)


def run_alone_case(case):
    """A valve with nothing connected, turned about its axis: swapped in place."""
    import math
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    C = Checks(res)
    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test alone")
    tg.Start()
    try:
        def build():
            v = create(case["orig"][1], case["d"])
            pr = inline_pair(v)
            DB.ElementTransformUtils.RotateElement(doc, v.Id, DB.Line.CreateUnbound(
                pr[0].Origin, pr[0].CoordinateSystem.BasisZ), math.radians(90.0))
            doc.Regenerate()
            return {"valve": v.Id, "log": []}
        built = build_in(case, build, C)
        if built is None:
            return res
        old = doc.GetElement(built["valve"])
        pr = inline_pair(old)
        mid = pr[0].Origin.Add(pr[1].Origin).Multiply(0.5)
        axis = pr[0].CoordinateSystem.BasisZ
        old_frame = frame_of(old)
        max_id = id_value(old.Id)
        C.check("build the lone valve", True, describe(old))
        t = DB.Transaction(doc, "Swap Valve Test - PMI and tag")
        t.Start()
        pmi = set_pmi_test_values(old)
        tag_head, tag_why = add_test_tag(old)
        t.Commit()
        if tag_head is not None:
            try:
                tag_head = tags_on(old)[0].TagHeadPosition
            except Exception:
                pass
        res["tag"] = u"tagged" if tag_head is not None else u"not tested: " + u(tag_why)
        tgt = case["target"]
        ns, T = run_swap([built["valve"]], tgt[0], tgt[1], tgt[2])
        res["swap_message"] = T.get("final")
        res["swap_log"] = swap_log(T)
        if not C.check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        C.safe("nothing skipped", lambda: (not T.get("skipped"), u"; ".join(
            u(x.get("reason")) for x in T.get("skipped") or [])))
        C.safe("old valve removed", lambda: (doc.GetElement(built["valve"]) is None, u""))
        new = new_part_of(T)
        if not C.check("new valve placed", new is not None):
            return res
        res["new_valve"] = describe(new)
        window_check(C, T, case["service"].Name)

        def c_place():
            np_ = inline_pair(new)
            nmid = np_[0].Origin.Add(np_[1].Origin).Multiply(0.5)
            par = abs(np_[0].CoordinateSystem.BasisZ.DotProduct(axis))
            return nmid.DistanceTo(mid) <= GAP_TOL_FT and par > 0.999, u"center moved {} in; axis match {}".format(
                inch(nmid.DistanceTo(mid)), round(par, 4))
        C.safe("new valve sits where the old one was, on the same axis", c_place)

        def c_roll():
            off = roll_between(frame_of(new), old_frame, axis)
            return off is not None and abs(off) <= 1.0, u"new valve is {} deg off the old one".format(
                None if off is None else round(off, 2))
        C.safe("new valve matches the old valve's rotation", c_roll)

        def c_pmi():
            missing = [n for n, v in pmi.items() if read_param(new, n) != v]
            return not missing, u"not copied: " + u"; ".join(missing) if missing else u"{} values".format(len(pmi))
        C.safe("PMI values copied", c_pmi)

        def c_strays():
            strays = [describe(e) for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart)
                      if id_value(e.Id) > max_id and id_value(e.Id) != id_value(new.Id)]
            return not strays, u"; ".join(strays)
        C.safe("no leftover or extra parts", c_strays)
        if tag_head is not None:
            def c_tag():
                tags = tags_on(new)
                if not tags:
                    return False, u"no tag on the new valve"
                d = tags[0].TagHeadPosition.DistanceTo(tag_head)
                return d <= GAP_TOL_FT, u"head moved {} in".format(inch(d))
            C.safe("tag re-created on the new valve", c_tag)
        res["pass"] = all(c["ok"] for c in res["checks"])
        return res
    except Exception as ex:
        C.check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
        return res
    finally:
        try:
            tg.RollBack()
        except Exception:
            pass


def run_busy_case(case):
    """A side-port valve with a pipe on its side port, clicked in click mode (nothing selected):
    it must be left alone, and the skip shown in an OK box. Not run if Revit won't connect
    anything to the side port."""
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    C = Checks(res)
    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test busy side port")
    tg.Start()
    try:
        t = DB.Transaction(doc, "Swap Valve Test - build")
        t.Start()
        try:
            built = build_run(case["service"], case["straight"], case["orig"][1], case["d"])
            v = doc.GetElement(built["valve"])
            port = side_ports(v)[0]
            sd = dia(port)
            st = straight_for(case["service"], sd)
            if st is None:
                raise Exception(u"no straight pipe at {} in for the side port".format(inch(sd)))
            pipe = create(st, sd)
            if not join(get_connectors(pipe)[0], side_ports(doc.GetElement(built["valve"]))[0], res["log"]) \
                    or not side_ports(doc.GetElement(built["valve"]))[0].IsConnected:
                raise Exception(u"Revit wouldn't connect a pipe to the side port")
            t.Commit()
        except Exception as ex:
            try:
                t.RollBack()
            except Exception:
                pass
            res["not_run"] = u"{}: {}".format(case["name"], first_line(ex))
            return res
        before = len(list(DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart)))
        tgt = case["target"]
        uidoc.Selection.SetElementIds(List[DB.ElementId]())
        ns, T = run_swap([], tgt[0], tgt[1], tgt[2], loop_ids=[built["valve"]])
        res["swap_message"] = T.get("final")
        res["swap_log"] = swap_log(T)
        if not C.check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        sk = T.get("skipped") or []
        C.safe("the valve was skipped because its side port is connected", lambda: (
            len(sk) == 1 and u"side port" in u(sk[0]["reason"]), u"; ".join(u(x["reason"]) for x in sk)))
        C.safe("the valve and its side pipe were left as they were", lambda: (
            doc.GetElement(built["valve"]) is not None and
            side_ports(doc.GetElement(built["valve"]))[0].IsConnected and
            len(list(DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart))) == before, u""))
        C.safe("the skip is shown in an OK box, not a notification", lambda: (
            bool(T.get("shown_quiet")) and T["shown_quiet"][0] is False,
            u"quiet flags: {}".format(T.get("shown_quiet"))))
        res["pass"] = all(c["ok"] for c in res["checks"])
        return res
    except Exception as ex:
        C.check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
        return res
    finally:
        try:
            tg.RollBack()
        except Exception:
            pass


def run_case(case):
    """Builds, swaps, checks. Everything happens inside a TransactionGroup that is rolled back.
    Each check runs on its own: if one breaks, it is reported and the others still run."""
    if case["kind"] == "batch":
        return run_batch_case(case)
    if case["kind"] == "alone":
        return run_alone_case(case)
    if case["kind"] == "busy":
        return run_busy_case(case)
    if case["kind"] == "open":
        return run_open_case(case)
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    C = Checks(res)
    kind = case["kind"]
    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test case")
    tg.Start()
    try:
        if kind == "plug":
            built = build_in(case, lambda: build_tee_plug(case["service"], case["straight"], case["tee"],
                                                          case["orig"][1], case["plug"], case["d"],
                                                          case.get("valve_end", 0)), C)
        else:
            built = build_in(case, lambda: build_run(case["service"], case["straight"], case["orig"][1],
                                                     case["d"], case.get("reducer"),
                                                     case.get("rotate", 0.0)), C)
        if built is None:
            return res
        res["log"].extend(built["log"])
        old = doc.GetElement(built["valve"])
        p1 = doc.GetElement(built["pipe1"])
        p2 = doc.GetElement(built["pipe2"])
        res["built"] = [describe(e) for e in reachable(p1).values()]
        res["built_chain"] = run_chain(p1)
        res["old_valve"] = describe(old)
        res["old_ends"] = [conn_label(c) for c in get_connectors(old)]
        res["em_types_after_build"] = sorted(set(u(em_type(e)) for e in reachable(p1).values()))
        C.check("build the test run", True, u"{} parts".format(len(res["built"])))
        p1_far = get_connectors(p1)[0].Origin
        p1_len = p1.CenterlineLength
        p2_len = p2.CenterlineLength
        old_frame = frame_of(old)
        tee_pts = [c.Origin for c in get_connectors(doc.GetElement(built["tee"]))] if kind == "plug" else []

        t = DB.Transaction(doc, "Swap Valve Test - PMI and tag")
        t.Start()
        pmi = set_pmi_test_values(old)
        tag_head, tag_why = add_test_tag(old)
        if case.get("pin_plug"):
            doc.GetElement(built["plug"]).Pinned = True
        t.Commit()
        res["pmi_set"] = sorted(pmi.keys())
        res["tag"] = u"tagged" if tag_head is not None else u"not tested: " + u(tag_why)
        if tag_head is not None:
            # compare with where Revit actually put the old tag's head, not the point given to Create
            try:
                placed = tags_on(old)[0].TagHeadPosition
                res["tag"] = u"tagged; Revit put the head {} in from the point asked".format(
                    inch(placed.DistanceTo(tag_head)))
                tag_head = placed
            except Exception as ex:
                res["tag"] = u"tagged; couldn't read the old tag's head: {}".format(first_line(ex))

        max_id = max(id_value(e.Id) for e in reachable(p1).values())
        before_failures = len(failure_log)

        # swap
        tgt = case["target"]
        ns, T = run_swap([built["valve"]], tgt[0], tgt[1], tgt[2])
        res["swap_picks"] = T.get("picks")
        res["swap_message"] = T.get("final")
        res["swap_alerts"] = T.get("alerts")
        res["swap_log"] = swap_log(T)
        res["revit_messages"] = failure_log[before_failures:]
        if not C.check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        r0 = (T.get("results") or [{}])[0]
        C.check("Swap Valve reports the other side connected", r0.get("result_ok") is True,
                r0.get("result_msg") or (T.get("skipped") or [{}])[0].get("reason", u""))

        C.safe("old valve removed", lambda: (doc.GetElement(built["valve"]) is None, u""))
        new = new_part_of(T)
        if not C.check("new valve placed", new is not None):
            return res
        res["new_valve"] = describe(new)
        res["new_ends"] = [conn_label(c) for c in get_connectors(new)]
        res["after_chain"] = run_chain(doc.GetElement(built["pipe1"]) or new)

        def c_picked():
            picked = u((T.get("picks") or [u""])[0])
            rs = T.get("results") or []
            used = u(rs[0].get("new_name") or u"") if rs else u""
            return picked.endswith(u" > " + tgt[2].Name) and used == u(tgt[2].Name), \
                u"picked: {} | placed: {}".format(picked, used)
        C.safe("new valve is the one picked", c_picked)
        C.safe("new valve's system matches the pipe", lambda: (
            system_of(service_name(new)) == system_of(case["service"].Name),
            u"{} vs {}".format(service_name(new), case["service"].Name)))
        window_check(C, T, case["service"].Name)

        stop_ids = set([id_value(built["pipe1"]), id_value(built["pipe2"])])
        for k in ("reducer", "tee", "plug"):
            if built.get(k) is not None:
                stop_ids.add(id_value(built[k]))
        ends, net = common_checks(C, new, stop_ids, max_id, pmi, res)
        where = u"sides end at: " + u", ".join(u(s["end"]) for s in res["new_sides"])

        if kind == "plug":
            C.safe("one side is on the tee branch", lambda: (id_value(built["tee"]) in ends, where))
            C.safe("the plug is on the other side (same element)", lambda: (id_value(built["plug"]) in ends, where))
            if case.get("pin_plug"):
                C.safe("the pinned plug was slid on and is pinned again", lambda: (
                    doc.GetElement(built["plug"]) is not None and doc.GetElement(built["plug"]).Pinned, u""))

            def c_tee():
                now = [c.Origin for c in get_connectors(doc.GetElement(built["tee"]))]
                worst = max(a.DistanceTo(b) for a, b in zip(now, tee_pts))
                return worst <= GAP_TOL_FT, u"moved {} in".format(inch(worst))
            C.safe("the tee didn't move", c_tee)
            C.safe("the run through the tee is untouched", lambda: (
                id_value(built["pipe1"]) in net and id_value(built["pipe2"]) in net, u""))
        else:
            C.safe("first pipe kept (same element)", lambda: (
                doc.GetElement(built["pipe1"]) is not None and id_value(built["pipe1"]) in ends, where))
            want2 = id_value(built["reducer"] if built["reducer"] is not None else built["pipe2"])
            C.safe("other side reaches the original {}".format(
                "reducer" if built["reducer"] is not None else "pipe"), lambda: (want2 in ends, where))
            C.safe("second pipe kept (same element)", lambda: (doc.GetElement(built["pipe2"]) is not None, u""))

            def c_far():
                moved = get_connectors(doc.GetElement(built["pipe1"]))[0].Origin.DistanceTo(p1_far)
                return moved <= GAP_TOL_FT, u"{} in".format(inch(moved))
            C.safe("first pipe's far end didn't move", c_far)
            try:
                res["pipe_lengths_in"] = [inch(p1_len), inch(doc.GetElement(built["pipe1"]).CenterlineLength),
                                          inch(p2_len), inch(doc.GetElement(built["pipe2"]).CenterlineLength)]
            except Exception:
                pass
            C.safe("run is continuous pipe to pipe", lambda: (
                id_value(built["pipe1"]) in net and id_value(built["pipe2"]) in net, u""))

        if kind == "rotation":
            C.safe("the test could turn the old valve", lambda: (
                case["rotate"] == 0 or (built.get("turned") is not None and abs(built["turned"]) > 1.0),
                u"turned {} deg (asked {}); if 0, Revit's GetTransform doesn't show the turn".format(
                    built.get("turned"), case["rotate"])))

            def c_roll():
                axis = get_connectors(new)[0].CoordinateSystem.BasisZ
                off = roll_between(frame_of(new), old_frame, axis)
                return off is not None and abs(off) <= 1.0, u"new valve is {} deg off the old one".format(
                    None if off is None else round(off, 2))
            C.safe("new valve matches the old valve's rotation", c_roll)

        if kind == "sideport":
            C.safe("a side port stays open", lambda: (
                all(not c.IsConnected for c in side_ports(new)),
                u"{} side port(s) on the new valve".format(len(side_ports(new)))))
        if tag_head is not None:
            def c_tag():
                tags = tags_on(new)
                if not tags:
                    return False, u"no tag on the new valve"
                d = tags[0].TagHeadPosition.DistanceTo(tag_head)
                return d <= GAP_TOL_FT, u"{} tag(s); head moved {} in".format(len(tags), inch(d))
            C.safe("tag re-created on the new valve", c_tag)
        res["pass"] = all(c["ok"] for c in res["checks"])
        return res
    except Exception as ex:
        C.check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
        return res
    finally:
        try:
            tg.RollBack()
        except Exception:
            pass


BATCH_SPACING_FT = 5.0


def move_run(built, k):
    """Moves one built run sideways so batch runs don't sit on top of each other."""
    if k == 0:
        return
    ids = List[DB.ElementId]([e.Id for e in reachable(doc.GetElement(built["pipe1"])).values()])
    DB.ElementTransformUtils.MoveElements(doc, ids, DB.XYZ(0.0, BATCH_SPACING_FT * k, 0.0))
    doc.Regenerate()


def run_batch_case(case):
    """Several runs swapped in one click, plus one valve of another system that must be skipped,
    plus a pipe in the selection that must be ignored."""
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    C = Checks(res)
    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test batch")
    tg.Start()
    try:
        def build_all():
            runs = []
            for k, r in enumerate(case["runs"]):
                b = build_run(r["service"], r["straight"], r["orig"][1], r["d"])
                move_run(b, k)
                b["d"] = r["d"]
                runs.append(b)
            return runs
        runs = build_in(case, build_all, C)
        if runs is None:
            return res
        n_swap = len(case["runs"]) - (1 if case.get("skip_last") and not case.get("loop") else 0)
        C.check("build the test runs", True, u"{} runs".format(len(runs)))
        t = DB.Transaction(doc, "Swap Valve Test - PMI")
        t.Start()
        pmis = [set_pmi_test_values(doc.GetElement(b["valve"])) for b in runs]
        t.Commit()
        max_id = 0
        for b in runs:
            max_id = max([max_id] + [id_value(e.Id) for e in reachable(doc.GetElement(b["pipe1"])).values()])
        p1_far = [get_connectors(doc.GetElement(b["pipe1"]))[0].Origin for b in runs]
        tgt = case["target"]
        started_ = time.time()
        home_sys = system_of(case["service"].Name)
        other_sys = system_of(case["runs"][-1]["service"].Name) if case.get("skip_last") else None
        targets = {home_sys: tgt}
        mode = case.get("loop")
        if mode == "empty":
            # nothing selected: every valve clicked; the other system's window opens on its first click
            if other_sys is not None:
                targets[other_sys] = case["other_target"]
            sel_ids, click_ids = [], [b["valve"] for b in runs]
        elif mode:
            # two valves selected (one undo), the rest clicked afterwards
            if other_sys is not None:
                targets[other_sys] = case["other_target"]
            sel_ids, click_ids = [b["valve"] for b in runs[:2]], [b["valve"] for b in runs[2:]]
        else:
            # rows picked in a schedule: no clicking afterwards; the other system's window is cancelled
            if other_sys is not None:
                targets[other_sys] = None
            sel_ids, click_ids = [b["valve"] for b in runs], [runs[-1]["valve"]]
        if mode:
            ns, T = run_swap(sel_ids, tgt[0], tgt[1], tgt[2], loop_ids=click_ids, targets=targets)
        else:
            ns, T = run_swap(sel_ids, tgt[0], tgt[1], tgt[2], extra_ids=[runs[0]["pipe1"]],
                             loop_ids=click_ids, targets=targets, schedule=True)
        res["seconds"] = round(time.time() - started_, 1)
        res["swap_message"] = T.get("final")
        res["swap_log"] = swap_log(T)
        res["revit_messages"] = list(failure_log)
        if not C.check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        results = T.get("results") or []
        skipped = T.get("skipped") or []
        C.check("{} swapped".format(n_swap), len([r for r in results if r["status"] == "swapped"]) == n_swap,
                u"swapped {}, skipped {}: {}".format(len(results), len(skipped),
                                                     u"; ".join(u(x["reason"]) for x in skipped)))
        want_systems = [home_sys] + ([other_sys] if other_sys is not None else [])
        C.safe("the new-valve window opened once per system", lambda: (
            list(T.get("pick_systems") or []) == want_systems,
            u"opened for {}, expected {}".format(T.get("pick_systems"), want_systems)))
        if not mode and case.get("skip_last"):
            last = runs[-1]
            C.safe("the valve whose window was cancelled was skipped and left as it was", lambda: (
                len(skipped) == 1 and skipped[0]["old_id"] == id_value(last["valve"]) and
                doc.GetElement(last["valve"]) is not None and u"no new valve" in u(skipped[0]["reason"]),
                u"; ".join(u"{}: {}".format(x["old_id"], x["reason"]) for x in skipped)))
            C.safe("the skipped valve is selected afterwards", lambda: (
                [id_value(x) for x in uidoc.Selection.GetElementIds()] == [id_value(last["valve"])], u""))
            C.safe("the skip is shown in an OK box, not a notification", lambda: (
                (T.get("shown_quiet") or [True])[0] is False, u"quiet flags: {}".format(T.get("shown_quiet"))))
        if mode:
            C.safe("every clicked valve was taken", lambda: (
                T.get("looped") == len(click_ids), u"clicks taken: {} of {}".format(T.get("looped"), len(click_ids))))
        else:
            C.safe("no clicking after a schedule selection", lambda: (
                T.get("looped") == 0 and len(T.get("loop_ids") or []) == 1,
                u"clicks taken: {}".format(T.get("looped"))))
            C.safe("the selected pipe was ignored", lambda: (
                u"Ignored 1 selected" in u((T.get("shown") or [u""])[0]), u((T.get("shown") or [u""])[0])[:200]))
        by_old = dict((r["old_id"], r) for r in results)
        bad = []
        for k, b in enumerate(runs[:n_swap]):
            r = by_old.get(id_value(b["valve"]))
            new = doc.GetElement(DB.ElementId(r["new_id"])) if r and r.get("new_id") is not None else None
            if new is None:
                bad.append(u"run {}: no new valve".format(k + 1))
                continue
            if not all(c.IsConnected for c in get_connectors(new)):
                bad.append(u"run {}: an end is open".format(k + 1))
            net = reachable(new)
            if id_value(b["pipe1"]) not in net or id_value(b["pipe2"]) not in net:
                bad.append(u"run {}: not continuous".format(k + 1))
            if gaps([e.Id for e in net.values()]) > GAP_TOL_FT:
                bad.append(u"run {}: gap".format(k + 1))
            if get_connectors(doc.GetElement(b["pipe1"]))[0].Origin.DistanceTo(p1_far[k]) > GAP_TOL_FT:
                bad.append(u"run {}: first pipe's far end moved".format(k + 1))
            if abs(dia(get_connectors(new)[0]) - b["d"]) > SIZE_TOL_FT:
                bad.append(u"run {}: new valve is {} in, pipe is {} in".format(
                    k + 1, inch(dia(get_connectors(new)[0])), inch(b["d"])))
            for name, v in pmis[k].items():
                if read_param(new, name) != v:
                    bad.append(u"run {}: {} not copied".format(k + 1, name))
        C.check("every swapped run is connected, gap-free, right size, PMI copied", not bad, u"; ".join(bad))

        def c_strays():
            nets = {}
            for b in runs:
                for eid in reachable(doc.GetElement(b["pipe1"])):
                    nets[eid] = 1
            strays = [describe(e) for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart)
                      if id_value(e.Id) > max_id and id_value(e.Id) not in nets]
            return not strays, u"; ".join(strays)
        C.safe("no leftover or loose parts", c_strays)
        res["pass"] = all(c["ok"] for c in res["checks"])
        return res
    except Exception as ex:
        C.check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
        return res
    finally:
        try:
            tg.RollBack()
        except Exception:
            pass


def run_open_case(case):
    """Two runs swapped in one click; on the first, Revit is made to refuse the other side's connect.
    That side must be left open (nothing undone), listed with a link, and the second valve must
    still be swapped and connected."""
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    C = Checks(res)
    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test open side")
    tg.Start()
    try:
        def build_both():
            runs = []
            for k in range(2):
                b = build_run(case["service"], case["straight"], case["orig"][1], case["d"])
                move_run(b, k)
                runs.append(b)
            return runs
        runs = build_in(case, build_both, C)
        if runs is None:
            return res
        C.check("build the test runs", True, u"2 runs")
        max_id = 0
        for b in runs:
            max_id = max([max_id] + [id_value(e.Id) for e in reachable(doc.GetElement(b["pipe1"])).values()])
        tgt = case["target"]
        first = id_value(runs[0]["valve"])
        ns, T = run_swap([b["valve"] for b in runs], tgt[0], tgt[1], tgt[2],
                         hooks={"fail_other_side": [first]})
        res["swap_message"] = T.get("final")
        res["swap_log"] = swap_log(T)
        res["revit_messages"] = list(failure_log)
        res["problem_list"] = T.get("problem_list")
        if not C.check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        results = T.get("results") or []
        skipped = T.get("skipped") or []
        C.check("both valves swapped (nothing undone)",
                len([r for r in results if r["status"] == "swapped"]) == 2 and not skipped,
                u"swapped {}, skipped {}: {}".format(len(results), len(skipped),
                                                     u"; ".join(u(x["reason"]) for x in skipped)))
        by_old = dict((r["old_id"], r) for r in results)
        r1 = by_old.get(first) or {}
        r2 = by_old.get(id_value(runs[1]["valve"])) or {}
        C.check("first valve: Swap Valve reports the other side left open", r1.get("result_ok") == "open",
                u(r1.get("result_msg") or u""))
        new1 = doc.GetElement(DB.ElementId(r1["new_id"])) if r1.get("new_id") is not None else None
        new2 = doc.GetElement(DB.ElementId(r2["new_id"])) if r2.get("new_id") is not None else None
        if not C.check("both new valves placed", new1 is not None and new2 is not None):
            return res
        C.safe("first old valve removed, both pipes kept", lambda: (
            doc.GetElement(runs[0]["valve"]) is None and doc.GetElement(runs[0]["pipe1"]) is not None
            and doc.GetElement(runs[0]["pipe2"]) is not None, u""))
        C.safe("first valve: one end connected, the other left open", lambda: (
            sorted(c.IsConnected for c in inline_pair(new1)) == [False, True],
            u", ".join(u"{}: {}".format(conn_label(c), c.IsConnected) for c in inline_pair(new1))))
        C.safe("first valve: the open connection is recorded with the new valve's id", lambda: (
            len(r1.get("open") or []) == 1 and id_value(new1.Id) in r1["open"][0]["ids"],
            u"{}".format(r1.get("open"))))
        C.safe("second valve: both ends connected (the run kept going)", lambda: (
            r2.get("result_ok") is True and all(c.IsConnected for c in inline_pair(new2)),
            u(r2.get("result_msg") or u"")))
        C.safe("second valve: continuous pipe to pipe", lambda: (
            id_value(runs[1]["pipe1"]) in reachable(new2) and id_value(runs[1]["pipe2"]) in reachable(new2), u""))
        C.safe("the list of things to check has the open connection, with a link", lambda: (
            len(T.get("problem_list") or []) == 1 and u"Left open" in u(T["problem_list"][0])
            and u"[link" in u(T["problem_list"][0]) and u(id_value(new1.Id)) in u(T["problem_list"][0]),
            u"; ".join(u(x) for x in T.get("problem_list") or [])))
        C.safe("the message says a connection was left open", lambda: (
            u"left open" in u(T.get("final") or u"").lower(), u(T.get("final") or u"")[:200]))

        def c_strays():
            nets = {}
            for b in runs:
                for k in ("pipe1", "pipe2"):
                    for eid in reachable(doc.GetElement(b[k])):
                        nets[eid] = 1
            strays = [describe(e) for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart)
                      if id_value(e.Id) > max_id and id_value(e.Id) not in nets]
            return not strays, u"; ".join(strays)
        C.safe("no leftover or loose parts", c_strays)
        res["pass"] = all(c["ok"] for c in res["checks"])
        return res
    except Exception as ex:
        C.check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
        return res
    finally:
        try:
            tg.RollBack()
        except Exception:
            pass


def run_chain(start):
    """The run in order, end to end, with each part's connectors: what the simulator replays."""
    out = []
    try:
        net = reachable(start)
        # find an open end to start from
        first = None
        for e in net.values():
            if any(not c.IsConnected for c in get_connectors(e)):
                first = e
                break
        if first is None:
            return out
        prev_id = None
        cur = first
        for _ in range(60):
            out.append({"part": describe(cur), "type": u(stype(cur)),
                        "ends": [conn_label(c) for c in get_connectors(cur)],
                        "length_in": inch(cur.CenterlineLength) if is_straight(cur) else None})
            nxt = None
            for c in get_connectors(cur):
                pr = partner(c)
                if pr is not None and id_value(pr[0].Id) != prev_id:
                    nxt = pr[0]
                    break
            if nxt is None:
                break
            prev_id = id_value(cur.Id)
            cur = nxt
    except Exception as ex:
        out.append({"part": u"(stopped: {})".format(first_line(ex))})
    return out


# ---- Plan the cases ---------------------------------------------------------
started = time.time()
skipped = []
cases = []
plan_failures = []
FULL = bool(globals().get("__shiftclick__", False))   # Shift+click runs every case
PLAN_PATH = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots",
                         "SwapValveTest plan.json")
plan_cache = {}
plan_cache_used = [0, 0]   # [entries reused, entries searched]
try:
    if os.path.isfile(PLAN_PATH):
        plan_cache = json.loads(io.open(PLAN_PATH, encoding="utf-8").read())
except Exception:
    plan_cache = {}


def ref_of(btn):
    return {"palette": btn.PaletteIndex, "button": btn.ButtonIndex, "name": btn.Name}


def button_from(service_name_text, ref):
    """The button a saved ref points to, or None if the config changed."""
    try:
        s = services.get(service_name_text)
        if s is None:
            return None
        b = s.GetButton(ref["palette"], ref["button"])
        return b if b is not None and b.Name == ref["name"] else None
    except Exception:
        return None


def size_plan(service, size_in):
    """Straight, valves and reducer for one service and size: from the saved plan when every
    button there still matches, otherwise searched (and saved for next time)."""
    key = u"{} | {}".format(service.Name, size_in)
    d = size_in / 12.0
    saved = plan_cache.get(key)
    if saved is not None:
        try:
            out = {"straight": None, "orig": None, "same": None, "ends": None, "cross": None, "reducer": None}
            ok = True
            if saved.get("straight"):
                out["straight"] = button_from(service.Name, saved["straight"])
                ok = ok and out["straight"] is not None
            for k in ("orig", "same", "ends"):
                if saved.get(k):
                    b = button_from(service.Name, saved[k]["ref"])
                    ok = ok and b is not None
                    out[k] = (saved[k]["palette_name"], b, tuple(saved[k]["ends"]))
            if saved.get("cross"):
                cs = saved["cross"]
                b = button_from(cs["service"], cs["ref"])
                ok = ok and b is not None
                out["cross"] = (cs["service"], (cs["palette_name"], b, tuple(cs["ends"])))
            if saved.get("reducer"):
                b = button_from(service.Name, saved["reducer"]["ref"])
                ok = ok and b is not None
                out["reducer"] = (b, saved["reducer"]["small"])
            if ok:
                plan_cache_used[0] += 1
                return out
        except Exception:
            pass
    plan_cache_used[1] += 1
    out = {"straight": straight_for(service, d), "orig": None, "same": None, "ends": None,
           "cross": None, "reducer": None}
    if out["straight"] is not None:
        vs = pick_valves(service, d)
        out.update(vs)
        if vs["orig"] is not None:
            out["cross"] = pick_cross(service, d, vs["orig"][2])
            if abs(size_in - REDUCER_SIZE_IN) < 1e-6:
                out["reducer"] = find_reducer(service, d)
    saved = {"straight": ref_of(out["straight"]) if out["straight"] is not None else None}
    for k in ("orig", "same", "ends"):
        v = out[k]
        saved[k] = {"palette_name": v[0], "ref": ref_of(v[1]), "ends": list(v[2])} if v else None
    cr = out["cross"]
    saved["cross"] = {"service": cr[0], "palette_name": cr[1][0], "ref": ref_of(cr[1][1]),
                      "ends": list(cr[1][2])} if cr else None
    rd = out["reducer"]
    saved["reducer"] = {"ref": ref_of(rd[0]), "small": rd[1]} if rd else None
    plan_cache[key] = saved
    return out


def make_case(service, size_in, sp, kind):
    """One case of this kind from a size plan, or None (with the reason added to skipped)."""
    sname = service.Name
    base = {"service": service, "straight": sp["straight"], "d": size_in / 12.0, "orig": sp["orig"],
            "kind": kind}
    if kind == "cross":
        if sp["cross"] is None:
            skipped.append(u"{} {} in: no valve in another {} service".format(sname, size_in, system_of(sname)))
            return None
        tservice, cand = sp["cross"]
    elif kind == "reducer":
        if sp["reducer"] is None:
            skipped.append(u"{} {} in: no reducer found".format(sname, size_in))
            return None
        cand = sp["same"] or sp["ends"] or sp["orig"]
        tservice = sname
        base["reducer"] = sp["reducer"]
    else:
        if sp[kind] is None:
            skipped.append(u"{} {} in: no '{}' valve found".format(sname, size_in, kind))
            return None
        tservice, cand = sname, sp[kind]
    base["target"] = (tservice, cand[0], cand[1])
    if kind == "reducer":
        base["name"] = u"{} | {} in | reducer ({} to {} in) next to valve: {} -> {}".format(
            sname, size_in, sp["reducer"][0].Name, inch(sp["reducer"][1]), sp["orig"][1].Name, cand[1].Name)
    else:
        base["name"] = u"{} | {} in | {}: {} -> {}".format(sname, size_in, kind, sp["orig"][1].Name, cand[1].Name)
    return base


def plug_plan(service, word):
    """(tee button, plug/cap button) for the plug case at PLUG_SIZE_IN, cached in the plan file."""
    key = u"{} | {} | {}".format(service.Name, PLUG_SIZE_IN, word)
    saved = plan_cache.get(key)
    if saved is not None:
        if saved.get("tee") is None or saved.get("plug") is None:
            return None, None
        tee = button_from(service.Name, saved["tee"])
        plug = button_from(service.Name, saved["plug"])
        if tee is not None and plug is not None:
            plan_cache_used[0] += 1
            return tee, plug
    plan_cache_used[1] += 1
    d = PLUG_SIZE_IN / 12.0
    tee = straight_tees.get(service.Name, 0)
    if tee == 0:
        tee = straight_tees[service.Name] = find_tee(service, d)
    plug = find_plug(service, d, word) if tee is not None else None
    plan_cache[key] = {"tee": ref_of(tee) if tee is not None else None,
                       "plug": ref_of(plug) if plug is not None else None}
    return tee, plug


straight_tees = {}


def make_plug_cases(service, words):
    """Plug cases for this service, one per word that has a part (plug, cap)."""
    sname = service.Name
    sp = size_plan(service, PLUG_SIZE_IN)
    if sp["straight"] is None or sp["orig"] is None:
        skipped.append(u"{} {} in: plug case: no pipe or valve at this size".format(sname, PLUG_SIZE_IN))
        return []
    out = []
    for word in words:
        tee, plug = plug_plan(service, word)
        if tee is None or plug is None:
            skipped.append(u"{} {} in: {} case: no {} found".format(
                sname, PLUG_SIZE_IN, word, u"tee" if tee is None else word))
            continue
        cand = sp["same"] or sp["ends"] or sp["orig"]
        out.append({"service": service, "straight": sp["straight"], "d": PLUG_SIZE_IN / 12.0, "orig": sp["orig"],
                    "kind": "plug", "tee": tee, "plug": plug, "target": (sname, cand[0], cand[1]),
                    "valve_end": len(out) % 2,
                    "name": u"{} | {} in | {}: valve on a tee branch with {} on it: {} -> {}".format(
                        sname, PLUG_SIZE_IN, word, plug.Name, sp["orig"][1].Name, cand[1].Name)})
    return out


def make_rotation_case(service, size_in, sp, deg):
    return {"service": service, "straight": sp["straight"], "d": size_in / 12.0, "orig": sp["orig"],
            "kind": "rotation", "rotate": float(deg), "target": (service.Name, sp["orig"][0], sp["orig"][1]),
            "name": u"{} | {} in | rotation {} deg: {} -> same valve".format(
                service.Name, size_in, deg, sp["orig"][1].Name)}


def make_batch_case(n, plans, loop=False):
    """n runs over the services of the system with the most services here, at alternating sizes,
    plus one run of another system (must be skipped). plans: [(service, size_in, size plan)]."""
    by_sys = {}
    for service, size_in, sp in plans:
        if sp["straight"] is not None and sp["orig"] is not None:
            by_sys.setdefault(system_of(service.Name), []).append((service, size_in, sp))
    if not by_sys:
        skipped.append(u"batch of {}: no planned runs".format(n))
        return None
    home_sys = sorted(by_sys, key=lambda k: (-len(set(x[0].Name for x in by_sys[k])), k))[0]
    home = by_sys[home_sys]
    # the new valve: a valve of the first home service that places at every size used
    tservice, tsize, tsp = home[0]
    cand = tsp["ends"] or tsp["same"] or tsp["orig"]
    sizes = sorted(set(x[1] for x in home))
    ok_sizes = [z for z in sizes if probe(cand[1], z / 12.0, lambda p: valve_ends(p, z / 12.0) or None)]
    home = [x for x in home if x[1] in ok_sizes]
    if not home:
        skipped.append(u"batch of {}: the new valve doesn't place at any planned size".format(n))
        return None
    runs = []
    for k in range(n):
        service, size_in, sp = home[k % len(home)]
        runs.append({"service": service, "straight": sp["straight"], "orig": sp["orig"], "d": size_in / 12.0})
    others = [x for s_, xs in sorted(by_sys.items()) if s_ != home_sys for x in xs]
    skip_last = bool(others)
    if skip_last:
        service, size_in, sp = others[0]
        runs.append({"service": service, "straight": sp["straight"], "orig": sp["orig"], "d": size_in / 12.0})
    title = {False: u"schedule batch", True: u"batch then clicks", "empty": u"clicks from nothing selected"}[loop]
    extra = u""
    if skip_last:
        extra = u" + 1 {} valve ({})".format(system_of(others[0][0].Name),
                                             u"its own window" if loop else u"window cancelled")
    return {"kind": "batch", "runs": runs, "skip_last": skip_last, "service": tservice, "loop": loop,
            "target": (tservice.Name, cand[0], cand[1]),
            "other_target": (others[0][0].Name, others[0][2]["orig"][0], others[0][2]["orig"][1]) if skip_last else None,
            "name": u"{} of {} ({}, sizes {} in){}: -> {}".format(
                title, n, home_sys, u"/".join(u(z) for z in ok_sizes), extra, cand[1].Name)}


def side_port_plan(plans):
    """(service, size_in, size plan, (palette, button, ends)) for a valve with a side port, like
    Chris's ML233E, searched once and kept in the plan file. None if this model has none."""
    saved = plan_cache.get(u"side-port")
    if saved is not None:
        if not saved:
            return None
        service = services.get(saved["service"])
        b = button_from(saved["service"], saved["ref"]) if service is not None else None
        if b is not None:
            sp = size_plan(service, saved["size"])
            if sp["straight"] is not None and sp["orig"] is not None:
                plan_cache_used[0] += 1
                return service, saved["size"], sp, (saved["palette_name"], b, tuple(saved["ends"]))
    plan_cache_used[1] += 1
    loaded = [services[n] for n in SERVICES if n in services]
    for size_in in SIDE_PORT_SIZES_IN:
        for service in loaded:
            sp = None
            for (sv, z, p_) in plans:
                if sv is service and z == size_in:
                    sp = p_
            d = size_in / 12.0
            cands = list(buttons(service, lambda g, b: (not b.IsStraight) and VALVE_WORD in (g + " " + b.Name).lower()))
            cands.sort(key=lambda x: 0 if any(h in x[1].Name.lower() for h in SIDE_PORT_HINTS) else 1)
            for gname, btn in cands[:SIDE_PORT_PROBES]:
                ends = probe(btn, d, lambda p: side_port_ends(p, d))
                if not ends:
                    continue
                if sp is None:
                    sp = size_plan(service, size_in)
                if sp["straight"] is None or sp["orig"] is None:
                    break
                plan_cache[u"side-port"] = {"service": service.Name, "size": size_in, "palette_name": gname,
                                            "ref": ref_of(btn), "ends": list(ends)}
                return service, size_in, sp, (gname, btn, ends)
    plan_cache[u"side-port"] = {}
    return None


def add_build22_1_cases(plans):
    """Build 22.1: valves with a side port (both ways), a pinned plug, a valve with nothing connected."""
    found = side_port_plan(plans)
    if found is None:
        skipped.append(u"side-port valve: none of the test services has a valve with a side port at {} in".format(
            u"/".join(u(z) for z in SIDE_PORT_SIZES_IN)))
    else:
        service, size_in, sp, spv = found
        plain = sp["ends"] or sp["same"] or sp["orig"]
        base = {"service": service, "straight": sp["straight"], "d": size_in / 12.0, "kind": "sideport"}
        a = dict(base, orig=spv, target=(service.Name, plain[0], plain[1]),
                 name=u"{} | {} in | side-port valve: {} -> {}".format(service.Name, size_in, spv[1].Name, plain[1].Name))
        b = dict(base, orig=plain, target=(service.Name, spv[0], spv[1]),
                 name=u"{} | {} in | to a side-port valve: {} -> {}".format(service.Name, size_in, plain[1].Name, spv[1].Name))
        busy = dict(base, kind="busy", orig=spv, target=(service.Name, plain[0], plain[1]),
                    name=u"{} | {} in | side port connected, clicked: {} is left alone".format(
                        service.Name, size_in, spv[1].Name))
        cases.extend([a, b, busy])
    usable = [x for x in plans if x[2]["straight"] is not None and x[2]["orig"] is not None]
    if usable:
        service, size_in, sp = usable[-1]
        cand = sp["ends"] or sp["same"] or sp["orig"]
        cases.append({"service": service, "straight": sp["straight"], "d": size_in / 12.0, "orig": sp["orig"],
                      "kind": "alone", "target": (service.Name, cand[0], cand[1]),
                      "name": u"{} | {} in | nothing connected, turned 90 deg: {} -> {}".format(
                          service.Name, size_in, sp["orig"][1].Name, cand[1].Name)})
    else:
        skipped.append(u"nothing-connected case: no planned run")
    # Revit refuses a connect: that side is left open, listed, and the run goes on
    if usable:
        service, size_in, sp = usable[0]
        cand = sp["ends"] or sp["same"] or sp["orig"]
        cases.append({"service": service, "straight": sp["straight"], "d": size_in / 12.0, "orig": sp["orig"],
                      "kind": "open", "target": (service.Name, cand[0], cand[1]),
                      "name": u"{} | {} in | 2 valves, Revit refuses the 1st one's other side: left open, "
                              u"listed, 2nd still swapped: {} -> {}".format(
                                  service.Name, size_in, sp["orig"][1].Name, cand[1].Name)})


QUICK_KINDS = ["ends", "cross", "reducer", "same"]   # quick mode: one case per service, rotating


def add_new_cases(plans):
    """Build 21 cases: plug, rotation and batch."""
    loaded = [services[n] for n in SERVICES if n in services]
    # plug: every service (full) or the first that has a tee and a plug (quick)
    for service in loaded:
        if FULL:
            cases.extend(make_plug_cases(service, PLUG_WORDS))
            continue
        n_skipped = len(skipped)
        found = make_plug_cases(service, PLUG_WORDS[:1]) or make_plug_cases(service, PLUG_WORDS[1:])
        del skipped[n_skipped:]
        if found:
            cases.extend(found)
            break
    plug_cases = [c for c in cases if c["kind"] == "plug"]
    if plug_cases:
        pinned = dict(plug_cases[0], pin_plug=True, valve_end=1 - plug_cases[0].get("valve_end", 0))
        pinned["name"] = plug_cases[0]["name"] + u" (plug pinned)"
        cases.append(pinned)
    else:
        if not FULL:
            skipped.append(u"plug case: no service here has a tee and a plug or cap at {} in".format(PLUG_SIZE_IN))
    # rotation: on the first planned service and size with a valve
    usable = [x for x in plans if x[2]["straight"] is not None and x[2]["orig"] is not None]
    if usable:
        angles = ROTATIONS_FULL if FULL else [ROTATION_QUICK]
        for i, deg in enumerate(angles):
            service, size_in, sp = usable[i % len(usable)]
            cases.append(make_rotation_case(service, size_in, sp, deg))
    else:
        skipped.append(u"rotation: no planned run")
    for n in (BATCH_SIZES_FULL if FULL else [BATCH_SIZE_QUICK]):
        c = make_batch_case(n, plans)
        if c is not None:
            cases.append(c)
    for loop in (True, "empty"):
        c = make_batch_case(LOOP_SIZE, plans, loop=loop)
        if c is not None:
            cases.append(c)


def plan_cases(pb):
    t = DB.Transaction(doc, "Swap Valve Test - finding parts (rolled back)")
    t.Start()
    plans = []
    try:
        for i, sname in enumerate(SERVICES):
            pb.update_progress(i, len(SERVICES))
            if pb.cancelled:
                return
            service = services.get(sname)
            if service is None:
                skipped.append(u"{}: not loaded in this model".format(sname))
                continue
            sizes = list(SIZES_IN)
            for key, extra in EXTRA_SIZES_IN.items():
                if key.lower() in sname.lower():
                    sizes += extra
            if not FULL:
                sizes = [REDUCER_SIZE_IN] if REDUCER_SIZE_IN in sizes else sizes[:1]
            for size_in in sizes:
                sp = size_plan(service, size_in)
                plans.append((service, size_in, sp))
                if sp["straight"] is None:
                    skipped.append(u"{} {} in: no straight pipe at this size".format(sname, size_in))
                    continue
                if sp["orig"] is None:
                    skipped.append(u"{} {} in: no valve places at this size".format(sname, size_in))
                    continue
                if FULL:
                    kinds = list(SWAP_KINDS) + (["reducer"] if abs(size_in - REDUCER_SIZE_IN) < 1e-6 else [])
                    for kind in kinds:
                        c = make_case(service, size_in, sp, kind)
                        if c is not None:
                            cases.append(c)
                else:
                    # rotate the kind per service; fall back to the next kind if this one has no parts
                    order = QUICK_KINDS[i % len(QUICK_KINDS):] + QUICK_KINDS[:i % len(QUICK_KINDS)]
                    n_skipped = len(skipped)
                    for kind in order:
                        c = make_case(service, size_in, sp, kind)
                        if c is not None:
                            cases.append(c)
                            break
                    del skipped[n_skipped:]     # quick mode: only report if nothing could run
                    if not cases or cases[-1]["service"] is not service:
                        skipped.append(u"{} {} in: no swap could be set up".format(sname, size_in))
        add_new_cases(plans)
        add_build22_1_cases(plans)
    except Exception as ex:
        plan_failures.append(u"{}\n{}".format(first_line(ex), traceback.format_exc()))
    finally:
        t.RollBack()
    try:
        folder = os.path.dirname(PLAN_PATH)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        f = open(PLAN_PATH, "wb")
        try:
            f.write(json.dumps(plan_cache, indent=1, ensure_ascii=False).encode("utf-8"))
        finally:
            f.close()
    except Exception as ex:
        plan_failures.append(u"couldn't save the plan for next time: {}".format(first_line(ex)))


results = []
cancelled = False
handler = None
try:
    from System import EventHandler
    from Autodesk.Revit.DB.Events import FailuresProcessingEventArgs
    handler = EventHandler[FailuresProcessingEventArgs](on_failures)
    app.FailuresProcessing += handler
except Exception as ex:
    handler = None
    plan_failures.append(u"couldn't watch Revit warnings: {}".format(first_line(ex)))

try:
    with forms.ProgressBar(title="Swap Valve Test: finding test parts ({value} of {max_value} services)",
                           cancellable=True) as pb:
        plan_cases(pb)
        cancelled = pb.cancelled
    if not cancelled:
        with forms.ProgressBar(title="Swap Valve Test: case {value} of {max_value}",
                               cancellable=True) as pb:
            for i, case in enumerate(cases):
                pb.update_progress(i, len(cases))
                if pb.cancelled:
                    cancelled = True
                    break
                r_ = run_case(case)
                if r_.get("not_run"):
                    skipped.append(u"not run: " + r_["not_run"])
                else:
                    results.append(r_)
finally:
    if handler is not None:
        try:
            app.FailuresProcessing -= handler
        except Exception:
            pass
    try:
        uidoc.Selection.SetElementIds(List[DB.ElementId]())
    except Exception:
        pass

# ---- Report -----------------------------------------------------------------
swap_build = u"?"
try:
    for line in io.open(SWAP_SCRIPT, encoding="utf-8"):
        if line.startswith(u"BUILD = "):
            swap_build = line.split(u"=", 1)[1].strip().strip(u'"')
            break
except Exception:
    pass

passed = sum(1 for r in results if r["pass"])
L = []
L.append(u"SWAP VALVE TEST  {}  {}".format(TEST_BUILD, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
L.append(u"Swap Valve: {}".format(swap_build))
L.append(u"Revit {}  | model: {}".format(app.VersionNumber, doc.Title))
L.append(u"Mode: {}  | plan: {} reused from last time, {} searched".format(
    u"FULL (Shift+click)" if FULL else u"quick (Shift+click for every case)",
    plan_cache_used[0], plan_cache_used[1]))
L.append(u"RESULT: {} of {} cases passed{}  ({} s)".format(
    passed, len(results), u" (CANCELLED)" if cancelled else u"", int(time.time() - started)))
if len(results) < len(cases):
    L.append(u"Not run: {} cases".format(len(cases) - len(results)))
L.append(u"")
if plan_failures:
    L.append(u"=== PROBLEMS WHILE SETTING UP ===")
    L.extend(plan_failures)
    L.append(u"")
if skipped:
    L.append(u"=== SKIPPED ===")
    L.extend(skipped)
    L.append(u"")
L.append(u"=== SUMMARY ===")
for r in results:
    bad = [c["check"] for c in r["checks"] if not c["ok"]]
    L.append(u"{}  {}{}".format(u"PASS" if r["pass"] else u"FAIL", r["case"],
                                u"" if r["pass"] else u"  <- " + u"; ".join(bad)))
L.append(u"")
L.append(u"=== DETAILS ===")
for r in results:
    L.append(u"--- {} {}".format(u"PASS" if r["pass"] else u"FAIL", r["case"]))
    for c in r["checks"]:
        L.append(u"  [{}] {}{}".format(u"ok" if c["ok"] else u"XX", c["check"],
                                       u"  ({})".format(c["detail"]) if c["detail"] else u""))
    for key in ("old_valve", "old_ends", "new_valve", "new_ends", "em_types_after_build", "pmi_set",
                "pipe_lengths_in", "tag", "seconds", "swap_picks", "swap_message", "swap_alerts"):
        if r.get(key):
            L.append(u"  {}: {}".format(key, u(r[key])))
    if r.get("built"):
        L.append(u"  built:")
        L.extend(u"    " + x for x in r["built"])
    if r.get("new_sides"):
        for i, s in enumerate(r["new_sides"]):
            L.append(u"  new valve side {}: {} -> {}".format(i + 1, s["between"], s["end"]))
    if r.get("log"):
        L.append(u"  build log: " + u"; ".join(r["log"]))
    if r.get("revit_messages"):
        L.append(u"  Revit messages:")
        L.extend(u"    " + x for x in r["revit_messages"])
    if not r["pass"] and r.get("swap_log"):
        L.append(u"  Swap Valve log:")
        L.extend(u"    " + x for x in r["swap_log"])
    L.append(u"")

folder = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots")
if not os.path.isdir(folder):
    os.makedirs(folder)
stamp = datetime.datetime.now().strftime("%Y%m%d %H%M%S")
path = os.path.join(folder, u"{} SwapValveTest.txt".format(stamp))
f = open(path, "wb")
try:
    f.write(u"\r\n".join(L).encode("utf-8"))
finally:
    f.close()
jpath = os.path.join(folder, u"{} SwapValveTest.json".format(stamp))
f = open(jpath, "wb")
try:
    f.write(json.dumps({"test": TEST_BUILD, "swap_build": swap_build, "revit": u(app.VersionNumber),
                        "model": doc.Title, "cancelled": cancelled, "skipped": skipped,
                        "setup_problems": plan_failures, "results": results},
                       indent=1, ensure_ascii=False, default=u).encode("utf-8"))
finally:
    f.close()

if ui.message(u"{} of {} cases passed".format(passed, len(results)),
              u"{} test.{}\n\nReport saved (send me both files):\n{}\n{}".format(
                  u"Full" if FULL else u"Quick", u" Cancelled early." if cancelled else u"", path, jpath),
              kind="ok" if passed == len(results) and not cancelled else "warn",
              buttons=[u"Open report", u"OK"]) == u"Open report":
    ui.open_path(path)
