# -*- coding: utf-8 -*-
__title__ = "Swap Valve\nTest"
__doc__ = ("Builds short test runs (pipe, valve, pipe) in the common services, runs the real Swap Valve "
           "button on each valve, checks the result, and writes a pass/fail report. Every case is undone "
           "when it finishes, so nothing is left in the model. Click: quick test (one case per service). "
           "Shift+click: every case.")

import os
import io
import json
import time
import datetime
import traceback
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script

TITLE = "Swap Valve Test"
TEST_BUILD = "test 4"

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
VALVE_WORD = "valve"            # same rule as Swap Valve: palette or button name contains this
REDUCER_WORDS = ["concentric reducer", "reducing coupling", "reducer"]   # preferred first
NOT_REDUCER = ["tee", "elbow", "ell", "wye", "closet", " 90", " 45", "bush", "eccentric"]
MAX_VALVE_PROBES = 150          # buttons tried per service and size when looking for valves
SIZE_TOL_FT = 0.002
GAP_TOL_FT = 0.002
SWAP_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                           "Piping.panel", "Swap Valve.pushbutton", "script.py")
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
    forms.alert("No fabrication configuration is loaded in this model.", title=TITLE, exitscript=True)
if not os.path.isfile(SWAP_SCRIPT):
    forms.alert("Can't find the Swap Valve script:\n" + SWAP_SCRIPT, title=TITLE, exitscript=True)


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
        forms.alert("No level found in this model.", title=TITLE, exitscript=True)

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


def build_run(service, straight, valve_btn, d, reducer=None):
    """pipe1 - valve - (reducer) - pipe2, joined the way placing by hand would.
    Returns dict of element ids."""
    log = []
    p1 = create(straight, d)
    c1 = get_connectors(p1)[1]
    v = create(valve_btn, d)
    if not join(get_connectors(v)[0], c1, log):
        raise Exception("couldn't connect the valve to the first pipe")
    v = doc.GetElement(v.Id)
    nxt = free_conn(v)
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
    return {"pipe1": p1.Id, "valve": v.Id, "reducer": red_id, "pipe2": p2.Id, "log": log}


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
    worst = 0.0
    for eid in part_ids:
        e = doc.GetElement(eid)
        if e is None:
            continue
        for c in get_connectors(e):
            pr = partner(c)
            if pr is not None:
                worst = max(worst, c.Origin.DistanceTo(pr[1].Origin))
    return worst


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


def run_swap(valve_id, target_service, target_palette, target_btn):
    picks = []

    def select(items):
        if isinstance(items, dict):
            for sname, labels in items.items():
                for lb in labels:
                    if label_matches(lb, target_service, target_btn.Name, target_palette):
                        picks.append(u"[{}] {}".format(sname, lb))
                        return lb
            picks.append(u"(not in the grouped list)")
            return None
        for lb in items:
            if label_matches(lb, target_service, target_btn.Name, target_palette):
                picks.append(lb)
                return lb
        for lb in items:
            if lb.startswith(u"<< Choose a different service"):
                picks.append(lb)
                return lb
        for lb in items:
            if lb.startswith(u"<< Show every part"):
                picks.append(lb)
                return lb
        picks.append(u"(no matching entry)")
        return None

    T = {"select": select, "side": 0, "alerts": []}
    uidoc.Selection.SetElementIds(List[DB.ElementId]([valve_id]))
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


# ---- One case ---------------------------------------------------------------
def run_case(case):
    """Builds, swaps, checks. Everything happens inside a TransactionGroup that is rolled back.
    Each check runs on its own: if one breaks, it is reported and the others still run."""
    res = {"case": case["name"], "checks": [], "log": [], "pass": False}
    chk = res["checks"]

    def check(name, ok, detail=u""):
        chk.append({"check": name, "ok": bool(ok), "detail": u(detail)})
        return ok

    def safe_check(name, fn):
        """fn() -> (ok, detail). An error inside fn fails this check only."""
        try:
            ok, detail = fn()
        except Exception as ex:
            ok, detail = False, u"check itself failed: {} | {}".format(
                first_line(ex), traceback.format_exc().strip().split("\n")[-2].strip())
        return check(name, ok, detail)

    del failure_log[:]
    tg = DB.TransactionGroup(doc, "Swap Valve Test case")
    tg.Start()
    try:
        # build
        t = DB.Transaction(doc, "Swap Valve Test - build")
        t.Start()
        try:
            built = build_run(case["service"], case["straight"], case["orig"][1], case["d"],
                              case.get("reducer"))
            t.Commit()
        except Exception as ex:
            if t.HasStarted() and not t.HasEnded():
                t.RollBack()
            check("build the test run", False, first_line(ex))
            return res
        res["log"].extend(built["log"])
        if t.GetStatus() != DB.TransactionStatus.Committed:
            check("build the test run", False, u"Revit rolled the build back: " + u"; ".join(failure_log))
            return res
        old = doc.GetElement(built["valve"])
        p1 = doc.GetElement(built["pipe1"])
        p2 = doc.GetElement(built["pipe2"])
        res["built"] = [describe(e) for e in reachable(p1).values()]
        res["built_chain"] = run_chain(p1)
        res["old_valve"] = describe(old)
        res["old_ends"] = [conn_label(c) for c in get_connectors(old)]
        res["em_types_after_build"] = sorted(set(u(em_type(e)) for e in reachable(p1).values()))
        check("build the test run", True, u"{} parts".format(len(res["built"])))
        p1_far = get_connectors(p1)[0].Origin
        p1_len = p1.CenterlineLength
        p2_len = p2.CenterlineLength

        t = DB.Transaction(doc, "Swap Valve Test - PMI")
        t.Start()
        pmi = set_pmi_test_values(old)
        t.Commit()
        res["pmi_set"] = sorted(pmi.keys())

        max_id = max(id_value(e.Id) for e in reachable(p1).values())
        before_failures = len(failure_log)

        # swap
        tgt = case["target"]
        ns, T = run_swap(built["valve"], tgt[0], tgt[1], tgt[2])
        res["swap_picks"] = T.get("picks")
        res["swap_message"] = T.get("final") or T.get("report_status")
        res["swap_alerts"] = T.get("alerts")
        res["swap_log"] = [u(x) for x in ns.get("stretch_log", [])] + [u(x) for x in ns.get("notes", [])]
        res["revit_messages"] = failure_log[before_failures:]
        if not check("Swap Valve ran to the end", T.get("crash") is None, T.get("crash") or u""):
            return res
        check("Swap Valve reports the other side connected", ns.get("result_ok") is True,
              ns.get("result_msg", u""))

        # checks (each on its own)
        safe_check("old valve removed", lambda: (doc.GetElement(built["valve"]) is None, u""))
        cur = ns.get("cur") or {}
        new = None
        try:
            new = doc.GetElement(cur["part"].Id) if cur.get("part") is not None else None
        except Exception:
            new = None
        if not check("new valve placed", new is not None):
            return res
        res["new_valve"] = describe(new)
        res["new_ends"] = [conn_label(c) for c in get_connectors(new)]
        res["after_chain"] = run_chain(doc.GetElement(built["pipe1"]) or new)

        def c_picked():
            picked = u(ns.get("picked_label") or u"")
            return picked.endswith(u" > " + tgt[2].Name), u"picked: {}".format(picked)
        safe_check("new valve is the one picked", c_picked)
        safe_check("new valve's system matches the pipe", lambda: (
            system_of(service_name(new)) == system_of(case["service"].Name),
            u"{} vs {}".format(service_name(new), case["service"].Name)))

        conns = get_connectors(new)
        stop_ids = set([id_value(built["pipe1"]), id_value(built["pipe2"])])
        if built["reducer"] is not None:
            stop_ids.add(id_value(built["reducer"]))
        sides = []
        for c in conns:
            try:
                joints, end = chain_from(c, stop_ids)
                sides.append({"between": [describe(x) for x in joints],
                              "end": describe(end) if end is not None else None,
                              "end_id": id_value(end.Id) if end is not None else None})
            except Exception as ex:
                sides.append({"between": [], "end": u"(couldn't walk: {})".format(first_line(ex)),
                              "end_id": None})
        res["new_sides"] = sides
        ends = set(s["end_id"] for s in sides)
        safe_check("both ends of the new valve connected", lambda: (
            all(c.IsConnected for c in conns),
            u", ".join(u"{}: {}".format(conn_label(c), c.IsConnected) for c in conns)))
        safe_check("first pipe kept (same element)", lambda: (
            doc.GetElement(built["pipe1"]) is not None and id_value(built["pipe1"]) in ends,
            u"sides end at: " + u", ".join(u(s["end"]) for s in sides)))
        want2 = id_value(built["reducer"] if built["reducer"] is not None else built["pipe2"])
        safe_check("other side reaches the original {}".format(
            "reducer" if built["reducer"] is not None else "pipe"),
            lambda: (want2 in ends, u"sides end at: " + u", ".join(u(s["end"]) for s in sides)))
        safe_check("second pipe kept (same element)", lambda: (doc.GetElement(built["pipe2"]) is not None, u""))

        def c_far():
            moved = get_connectors(doc.GetElement(built["pipe1"]))[0].Origin.DistanceTo(p1_far)
            return moved <= GAP_TOL_FT, u"{} in".format(inch(moved))
        safe_check("first pipe's far end didn't move", c_far)
        try:
            res["pipe_lengths_in"] = [inch(p1_len), inch(doc.GetElement(built["pipe1"]).CenterlineLength),
                                      inch(p2_len), inch(doc.GetElement(built["pipe2"]).CenterlineLength)]
        except Exception:
            pass
        net = reachable(new)

        def c_gaps():
            worst = gaps([e.Id for e in net.values()])
            return worst <= GAP_TOL_FT, u"largest {} in".format(inch(worst))
        safe_check("no gaps at any connection", c_gaps)
        safe_check("run is continuous pipe to pipe", lambda: (
            id_value(built["pipe1"]) in net and id_value(built["pipe2"]) in net, u""))

        def c_strays():
            strays = []
            for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart):
                if id_value(e.Id) > max_id and id_value(e.Id) not in net:
                    strays.append(describe(e))
            return not strays, u"; ".join(strays)
        safe_check("no leftover or loose parts", c_strays)

        def c_pmi():
            missing = []
            for name, v in pmi.items():
                got = read_param(new, name)
                if got != v:
                    missing.append(u"{} = {}".format(name, u(got)))
            return not missing, ((u"not copied: " + u"; ".join(missing)) if missing
                                 else u"{} values".format(len(pmi)))
        safe_check("PMI values copied", c_pmi)
        res["pass"] = all(c["ok"] for c in chk)
        return res
    except Exception as ex:
        check("test ran without errors", False, u"{}\n{}".format(first_line(ex), traceback.format_exc()))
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


QUICK_KINDS = ["ends", "cross", "reducer", "same"]   # quick mode: one case per service, rotating


def plan_cases(pb):
    t = DB.Transaction(doc, "Swap Valve Test - finding parts (rolled back)")
    t.Start()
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
                results.append(run_case(case))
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
                "pipe_lengths_in", "swap_picks", "swap_message", "swap_alerts"):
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

forms.alert(u"{} of {} cases passed ({} test).{}\n\nReport saved (send me both files):\n{}\n{}".format(
    passed, len(results), u"full" if FULL else u"quick", u" Cancelled early." if cancelled else u"",
    path, jpath), title=TITLE)
