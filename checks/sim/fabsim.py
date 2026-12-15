"""Tiny stand-in for the Revit fabrication API, good enough to run CI Tools scripts end to end
outside Revit. It is NOT Revit: it catches script errors and logic slips, not Revit behavior."""
from __future__ import print_function
import copy, math
from Autodesk.Revit.DB.Events import FailuresProcessingEventArgs as _FPArgsBase

TOL = 1e-6


class XYZ(object):
    def __init__(s, x=0.0, y=0.0, z=0.0):
        s.X, s.Y, s.Z = float(x), float(y), float(z)
    def Add(s, o): return XYZ(s.X + o.X, s.Y + o.Y, s.Z + o.Z)
    def Subtract(s, o): return XYZ(s.X - o.X, s.Y - o.Y, s.Z - o.Z)
    def Multiply(s, k): return XYZ(s.X * k, s.Y * k, s.Z * k)
    def Negate(s): return s.Multiply(-1)
    def DotProduct(s, o): return s.X * o.X + s.Y * o.Y + s.Z * o.Z
    def GetLength(s): return math.sqrt(s.DotProduct(s))
    def DistanceTo(s, o): return s.Subtract(o).GetLength()
    def Normalize(s):
        l = s.GetLength()
        return s.Multiply(1.0 / l) if l else s
    def __repr__(s): return "XYZ(%.4f,%.4f,%.4f)" % (s.X, s.Y, s.Z)


class ElementId(object):
    def __init__(s, v): s.Value = int(v)
    def __eq__(s, o): return isinstance(o, ElementId) and o.Value == s.Value
    def __ne__(s, o): return not s.__eq__(o)
    def __hash__(s): return hash(s.Value)
    def __repr__(s): return "Id(%d)" % s.Value
ElementId.InvalidElementId = ElementId(-1)


class Enum(object):
    def __init__(s, name): s.name = name
    def __repr__(s): return s.name
    __str__ = __repr__


class ConnectorType(object):
    Physical = Enum("Physical"); Logical = Enum("Logical")


class StorageType(object):
    String = Enum("String"); Integer = Enum("Integer"); Double = Enum("Double"); ElementId = Enum("ElementId"); None_ = Enum("None")


class FailureSeverity(object):
    Warning = Enum("Warning"); Error = Enum("Error")


class FailureProcessingResult(object):
    Continue = Enum("Continue"); ProceedWithRollBack = Enum("ProceedWithRollBack")


class TransactionStatus(object):
    Uninitialized = Enum("Uninitialized"); Started = Enum("Started"); Committed = Enum("Committed"); RolledBack = Enum("RolledBack")


class MEPSystem(object): pass
class Level(object): pass


class LocationCurve(object): pass
class LocationPoint(object): pass


class Basis(object):
    def __init__(s, z): s.BasisZ = z


class Connector(object):
    def __init__(s, owner, cid, origin, z, radius, body_id):
        s.Owner = owner; s.Id = cid; s.Origin = origin; s._z = z; s.Radius = radius
        s._body = body_id; s.refs = []; s.ConnectorType = ConnectorType.Physical
    @property
    def CoordinateSystem(s): return Basis(s._z)
    @property
    def IsConnected(s): return bool(s.refs)
    @property
    def AllRefs(s): return list(s.refs)
    @property
    def Width(s): return s.Radius * 2
    def GetFabricationConnectorInfo(s):
        c = s
        class Info(object):
            BodyConnectorId = c._body
            IsBodyConnectorLocked = False
        return Info()
    def ConnectTo(s, o):
        if s.Origin.DistanceTo(o.Origin) > 0.002:
            raise Exception("The connectors are not at the same location")
        if o not in s.refs: s.refs.append(o)
        if s not in o.refs: o.refs.append(s)
    def DisconnectFrom(s, o):
        if o in s.refs: s.refs.remove(o)
        if s in o.refs: o.refs.remove(s)


class ConnMgr(object):
    def __init__(s, conns): s.Connectors = conns


class Param(object):
    def __init__(s, name, st, value=None, ro=False):
        s.Definition = type("Def", (), {"Name": name})()
        s.StorageType = st; s.v = value; s.IsReadOnly = ro
    @property
    def HasValue(s): return s.v is not None
    def AsString(s): return s.v if s.StorageType is StorageType.String else None
    def AsValueString(s): return None if s.v is None else str(s.v)
    def AsInteger(s): return s.v
    def AsDouble(s): return s.v
    def AsElementId(s): return s.v
    def Set(s, v):
        if s.IsReadOnly: raise Exception("read only")
        s.v = v; return True


class Dim(object):
    def __init__(s, name): s.Name = name


class FabricationPart(object):
    def __init__(s, doc, button, d):
        s._id = ElementId(doc._next()); s._deleted = False; s.Pinned = False; s._btn = button
        s.ServiceId = button.ServiceId; s.ServiceName = button._service.Name
        s.ServiceAbbreviation = button._service.Abbreviation
        s.ProductLongDescription = button.Name; s.Name = button.Name
        s.Category = type("Cat", (), {"Name": "MEP Fabrication Pipework"})()
        s.LevelId = ElementId(5)
        kind = button._kind
        s.ServiceType = KIND_TYPE[kind]
        r = d / 2.0
        ends = button.ends_at(d)
        if kind == "straight":
            L = 21.0
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0]),
                        Connector(s, 1, XYZ(L, 0, 0), XYZ(1, 0, 0), r, ends[1])]
            s.Location = LocationCurve()
        elif kind in CHAIN_KINDS:
            L = button._len
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0]),
                        Connector(s, 1, XYZ(L, 0, 0), XYZ(1, 0, 0), r, ends[1])]
            s.Location = LocationPoint()
        elif kind == "reducer":
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0]),
                        Connector(s, 1, XYZ(0.5, 0, 0), XYZ(1, 0, 0), r * (2.0 / 3.0), ends[1])]
            s.Location = LocationPoint()
        else:
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0]),
                        Connector(s, 1, XYZ(0.6, 0, 0), XYZ(1, 0, 0), r, ends[1])]
            s.Location = LocationPoint()
        s._params = {"eM_Service Type": Param("eM_Service Type", StorageType.String, None, True)}
        if kind == "valve":
            for n in ("PMI Valve#", "PMI Area Served", "PMI Comments", "PMI Location"):
                s._params[n] = Param(n, StorageType.String, None)
        doc._els[s.Id.Value] = s
    # --- read
    @property
    def Id(s):
        if s._deleted:
            raise Exception("The referenced object is not valid, possibly because it has been "
                            "deleted from the database, or its creation was undone.")
        return s._id
    @property
    def ConnectorManager(s): return ConnMgr(s._conns)
    @property
    def Parameters(s): return list(s._params.values())
    def LookupParameter(s, n): return s._params.get(n)
    @property
    def CenterlineLength(s): return s._conns[0].Origin.DistanceTo(s._conns[-1].Origin)
    @property
    def Origin(s): return s._conns[0].Origin
    def IsProductList(s): return False
    ProductListEntry = -1
    def IsAStraight(s): return isinstance(s.Location, LocationCurve)
    def GetDimensions(s):
        return [Dim("Length")] if isinstance(s.Location, LocationCurve) else [Dim("Collar")]
    def CanAdjustEndLength(s, c): return isinstance(s.Location, LocationCurve)
    def AdjustEndLength(s, c, amount, flag):
        if not isinstance(s.Location, LocationCurve):
            raise Exception("not a straight")
        c = [x for x in s._conns if x.Id == c.Id][0]
        c.Origin = c.Origin.Add(c._z.Multiply(amount))
        for o in c.refs:
            if o.Origin.DistanceTo(c.Origin) > 0.002:
                raise Exception("would disconnect")
    def GetDimensionValue(s, d): return s.CenterlineLength
    def SetDimensionValue(s, d, v):
        if d.Name != "Length": raise Exception("can't")
        c = s._conns[1]
        c.Origin = s._conns[0].Origin.Add(c._z.Multiply(v))
    # --- static API
    @staticmethod
    def Create(doc, button, *args):
        if button.Name.startswith("Broken"):
            raise Exception("Fabrication service button contains invalid fittings.")
        if len(args) == 3:
            d = args[0]
        else:
            d = 1.0 / 12
        if button._sizes and not any(abs(d - x / 12.0) < 1e-6 for x in button._sizes):
            raise Exception("No condition for this size")
        return FabricationPart(doc, button, d)

    @staticmethod
    def AlignPartByConnectors(doc, mover, fixed, ang):
        part = mover.Owner
        if mover._z.DotProduct(fixed._z) > 0:   # same direction: turn the part around
            o = mover.Origin
            for c in part._conns:
                rel = c.Origin.Subtract(o)
                c.Origin = o.Subtract(rel)
                c._z = c._z.Negate()
        if abs(abs(mover._z.DotProduct(fixed._z)) - 1) > 1e-6:
            raise Exception("sim: only in-line alignment is simulated")
        v = fixed.Origin.Subtract(mover.Origin)
        _move_part(part, v, drag=False)
        return True

    @staticmethod
    def ConnectAndCouple(doc, a, b):
        """Like Revit with a fab service: connects, adding whatever the service puts between these
        two connector types (joints, couplings, bolt sets, flanges, adapters, welds). Parts with
        length push a's part away (a straight behind it stretches)."""
        if a.Origin.DistanceTo(b.Origin) > 0.002 or a._z.DotProduct(b._z) > -0.999:
            raise Exception("The fabrication part connectors are not aligned")
        if a.IsConnected or b.IsConnected:
            return False
        if abs(a.Radius - b.Radius) > 1e-4:
            raise Exception("sim: connector sizes differ")
        svc = a.Owner._btn._service
        chain = svc._chain_between(b._body, a._body)     # listed from b's side
        if not chain:
            a.ConnectTo(b)
            return True
        total = sum(btn._len for btn in chain)
        # Make room like Revit: trim a straight on either side; otherwise push a's part away.
        if total > 1e-9 and isinstance(b.Owner.Location, LocationCurve):
            b.Origin = b.Origin.Subtract(b._z.Multiply(total))
        elif total > 1e-9 and isinstance(a.Owner.Location, LocationCurve):
            a.Origin = a.Origin.Subtract(a._z.Multiply(total))
        prev = b
        p = b.Origin
        z = b._z
        for btn in chain:
            part = FabricationPart(doc, btn, b.Radius * 2)
            c0, c1 = part._conns
            c0.Origin = XYZ(p.X, p.Y, p.Z); c0._z = z.Negate()
            p = p.Add(z.Multiply(btn._len))
            c1.Origin = XYZ(p.X, p.Y, p.Z); c1._z = z
            c0.ConnectTo(prev)
            prev = c1
        shift = p.Subtract(a.Origin)
        if shift.GetLength() > 1e-9:
            ElementTransformUtils.MoveElements(doc, [a.Owner.Id], shift)
        a.ConnectTo(prev)
        return True

    @staticmethod
    def RotateConnectedPartByConnector(doc, c, ang): return True


def _move_part(part, v, drag=True, moved=None):
    for c in part._conns:
        c.Origin = c.Origin.Add(v)
        if not drag:
            for o in list(c.refs):
                c.DisconnectFrom(o)


class ElementTransformUtils(object):
    @staticmethod
    def MoveElement(doc, eid, v):
        ElementTransformUtils.MoveElements(doc, [eid], v)

    @staticmethod
    def MoveElements(doc, ids, v):
        moved = set(i.Value for i in ids)
        for i in ids:
            p = doc._els[i.Value]
            for c in p._conns:
                c.Origin = c.Origin.Add(v)
        for i in ids:
            p = doc._els[i.Value]
            for c in p._conns:
                for o in list(c.refs):
                    if o.Owner.Id.Value in moved:
                        continue
                    if isinstance(o.Owner.Location, LocationCurve):
                        o.Origin = o.Origin.Add(v)   # the straight stretches behind
                    else:
                        c.DisconnectFrom(o)


class Button(object):
    def __init__(s, service, pal, idx, name, kind, ends, sizes=(1, 3, 4), length=0.0):
        s._service = service; s.ServiceId = service.ServiceId; s.PaletteIndex = pal; s.ButtonIndex = idx
        s.Name = name; s._kind = kind; s._ends = ends; s._sizes = sizes; s._len = length
        s.IsAHanger = kind == "hanger"; s.IsStraight = kind == "straight"; s.IsExcluded = True
        s.ConditionCount = 1
    def ends_at(s, d):
        """Connector body ids at size d (feet). _ends may be a function of size."""
        return s._ends(d) if callable(s._ends) else s._ends
    def GetConditionLowerValue(s, i): return 0.0
    def GetConditionUpperValue(s, i): return 1e9
    def IsUnrestrictedCondition(s, i): return True
    def GetConditionDescription(s, i): return "all"


class Service(object):
    def __init__(s, sid, name, abbr):
        s.ServiceId = sid; s.Name = name; s.Abbreviation = abbr; s.FabricationSystemName = abbr
        s._pal = []; s._rules = {}
    def add(s, pal, name, kind, ends, sizes=(1, 3, 4), length=0.0):
        names = [p[0] for p in s._pal]
        if pal not in names:
            s._pal.append((pal, []))
            names.append(pal)
        g = names.index(pal)
        b = Button(s, g, len(s._pal[g][1]), name, kind, ends, sizes, length)
        s._pal[g][1].append(b)
        return b
    @property
    def PaletteCount(s): return len(s._pal)
    def GetPaletteName(s, g): return s._pal[g][0]
    def GetButtonCount(s, g): return len(s._pal[g][1])
    def GetButton(s, g, b): return s._pal[g][1][b]
    def _chain_between(s, from_body, to_body):
        """Parts the service adds between two connector types, listed from from_body's side."""
        if (from_body, to_body) in s._rules:
            return s._rules[(from_body, to_body)]
        if (to_body, from_body) in s._rules:
            return list(reversed(s._rules[(to_body, from_body)]))
        return []


# Connector types. 50 is the end of an added part (joint, coupling, flange...): nothing more is
# added next to it, like a fitting end that matches what it meets.
CONN_NAMES = {1: ("Grooved Ends", "Grooved End"), 2: ("Victaulic Ends", "Vic Grooved Male"),
              3: ("Flanged 150# Bolt Pattern", "150 # Flange"), 4: ("Solder/Ftg", "Copper Ftg"),
              5: ("Solder/Cup", "Copper Solder Cup"), 6: ("Viega", "Viega Copper Ftg"),
              7: ("Viega", "VIE_ProPress-Socket"), 8: ("Brass Female Pipe Threads", "Hex End Female Pipe Thread"),
              9: ("Lug Patterns", "150# Lug Pattern"), 11: ("Grooved Ends", "Copper Grooved End"),
              12: ("Buttweld Ends", "Bevel End 37.5"), 13: ("Viega", "VIE_ProPress-Socket XL"),
              50: ("Fitting", "Matching End")}
TYPE_NAMES = {1: "Pipework", 2: "Valve", 3: "Joint", 4: "Coupling", 6: "Weld"}
KIND_TYPE = {"straight": 1, "valve": 2, "joint": 3, "coupling": 4, "reducer": 1, "bolts": 1,
             "adapter": 1, "weld": 6}
CHAIN_KINDS = ("joint", "coupling", "bolts", "adapter", "weld")


class Config(object):
    def __init__(s): s._services = []
    def GetAllLoadedServices(s): return list(s._services)
    def GetServiceTypeName(s, i): return TYPE_NAMES[i]
    def GetFabricationConnectorGroup(s, c): return CONN_NAMES[c][0]
    def GetFabricationConnectorName(s, c): return CONN_NAMES[c][1]


# Added parts, from Chris's Revit 2024 runs (Swap Valve Test runs 1 and 2, 2026-12-15).
COUPLING_107N = ("Style 107N QuickVic Rigid Coupling EHP Gasket", "coupling", 0.0)
COUPLING_607 = ("Style 607 Rigid Coupling EHP Gasket", "coupling", 0.0)
NIPPLE_45F = ("No. 45F Flanged Adapter Nipple", "adapter", 0.33)
BOLTS = ("150# Cap Screw Set", "bolts", 0.0)
SOLDER = ("Solder Joint", "joint", 0.0)
THREAD = ("Copper Thread Joint", "joint", 0.0)
MALE_ADAPTER = ("604-2 Male Fitting Adapter FtgxMPT", "adapter", 0.1)
COMPANION = ("741 Companion Flange 125#", "adapter", 0.1)
WELD = ("Butt Weld Joint", "weld", 0.0)
WELD_NECK = ("150# Raised Face Weld Neck Flange", "adapter", 0.3)
PP_MPT = ("ProPress x MPT Adapter", "adapter", 0.1)
PP_FLANGE = ("ProPress Companion Flange", "adapter", 0.1)
PP_CUP = ("ProPress x C Adapter", "adapter", 0.1)
CU_VIC = ("Copper x Grooved Adapter", "adapter", 0.2)

# pipe connector -> valve connector: parts added, listed from the pipe side
RULES = {
    "grooved": {(1, 2): [COUPLING_107N], (1, 9): [COUPLING_107N, NIPPLE_45F, BOLTS],
                (1, 3): [COUPLING_107N, NIPPLE_45F, BOLTS], (1, 5): [COUPLING_107N, CU_VIC, SOLDER],
                (1, 8): [COUPLING_107N, MALE_ADAPTER, THREAD]},
    "cuvic": {(11, 2): [COUPLING_607], (11, 5): [SOLDER], (11, 8): [SOLDER, MALE_ADAPTER, THREAD],
              (11, 9): [COUPLING_607, NIPPLE_45F, BOLTS]},
    "solder": {(4, 5): [SOLDER], (4, 8): [SOLDER, MALE_ADAPTER, THREAD], (4, 9): [SOLDER, COMPANION, BOLTS],
               (4, 3): [SOLDER, COMPANION, BOLTS], (4, 2): [SOLDER, CU_VIC, COUPLING_107N],
               (4, 7): [PP_CUP], (4, 13): [PP_CUP], (12, 9): [WELD, WELD_NECK, BOLTS],
               (12, 5): [WELD, CU_VIC, SOLDER], (12, 2): [WELD, COUPLING_107N]},
    "propress": {(6, 8): [PP_MPT, THREAD], (6, 9): [PP_FLANGE, BOLTS], (6, 3): [PP_FLANGE, BOLTS],
                 (6, 5): [PP_CUP, SOLDER], (6, 2): [CU_VIC, COUPLING_107N]},
}


def build_config():
    cfg = Config()
    sid = [100]

    def svc(name, abbr, pipe_ends, valves, rules, reducer):
        sid[0] += 1
        s = Service(sid[0], name, abbr)
        s.add("Pipe", "Pipe", "straight", pipe_ends, sizes=())
        s.add("Fittings", reducer[0], "reducer", reducer[1])
        s.add("Fittings", "Reducing Tee", "valve", (1, 1))
        for name_, ends in valves:
            s.add("Valves", name_, "valve", ends)
        s.add("Valves", "Broken Valve", "valve", (1, 1))
        made = {}
        for key, chain in rules.items():
            btns = []
            for (pname, kind, length) in chain:
                if pname not in made:
                    made[pname] = s.add("Joints", pname, kind, (50, 50), sizes=(), length=length)
                btns.append(made[pname])
            s._rules[key] = btns
        s.add("Hangers", "Clevis", "hanger", (0, 0))
        cfg._services.append(s)

    lug = ("LD-2000 Butterfly Valve", (9, 9))
    svc("Mechanical Piping: CHWS (CS Grooved Victaulic)", "CHWS", (1, 1),
        [lug, ("Aquanomix AX2WV Series 2-Way Butterfly Valve", (9, 9)), ("VIC-300 Butterfly Valve Lever Lock", (2, 2))],
        RULES["grooved"], ("125# Flanged Cast Iron Concentric Reducer", (50, 1)))
    svc("Mechanical Piping: CHWS (CU Victaulic)", "CHWS", (11, 11),
        [("Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", (5, 5)),
         ("Milwaukee Bronze 2-Piece Ball Valve BA-450 (CxC)", (5, 5)),
         ("Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)", (8, 8)),
         ("VIC SERIES 608-N BFLY VLV LL E SEAT", (2, 2))],
        RULES["cuvic"], ("125# LF Threaded Brass Reducing Coupling", (50, 11)))
    for sys_ in ("HHWS", "DCW"):
        grp = "Mechanical Piping" if sys_ == "HHWS" else "Plumbing - Water"
        svc("%s: %s (CU Soldered Nibco)" % (grp, sys_), sys_, (4, 4),
            [("Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", (5, 5)),
             ("Milwaukee Bronze 2-Piece Ball Valve BA-450 (CxC)", (5, 5)),
             ("Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)", (8, 8)), lug],
            RULES["solder"], ("600 Reducing Coupling CxC", (50, 4)))
        svc("%s: %s (CU Viega ProPress)" % (grp, sys_), sys_, (6, 6),
            [("RWV 5020AB VALVE", (7, 7)), ("Viega No.2973 Ball Valve (PxP)", (13, 13)),
             ("Milwaukee Brass 2-Piece Ball Valve BA-400 (FPT)", (8, 8))],
            RULES["propress"], ("125# LF Threaded Brass Reducing Coupling", (50, 6)))
    # copper below 2.5", steel buttweld above (as in Chris's model)
    svc("Mechanical Piping: HHWS (CU Solder Nibco x BW Weld Bend)", "HHWS",
        lambda d: (12, 12) if d >= 2.5 / 12 else (4, 4),
        [("S-585-70 Ball Valve", (5, 5)), ("Apollo 77-200 Full Port Soldered End Ball Valve", (5, 5)),
         ("T-585-70 Ball Valve", (8, 8)), lug, ("Aquanomix AX2WV Series 2-Way Butterfly Valve", (9, 9))],
        RULES["solder"], ("Concentric Reducer", (50, 4)))
    svc("Mechanical Piping: CWS (CU Soldered Nibco)", "CWS", (4, 4),
        [("Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", (5, 5))], RULES["solder"],
        ("600 Reducing Coupling CxC", (50, 4)))
    return cfg


class FabricationConfiguration(object):
    _cfg = None
    @staticmethod
    def GetFabricationConfiguration(doc):
        return doc._cfg


# ---- transactions ----------------------------------------------------------
class _Txn(object):
    def __init__(s, doc, name=""):
        s.doc = doc; s._status = TransactionStatus.Uninitialized; s._snap = None
    def Start(s):
        s._snap = s.doc._snapshot(); s._status = TransactionStatus.Started; return s._status
    def HasStarted(s): return s._status is not TransactionStatus.Uninitialized
    def HasEnded(s): return s._status in (TransactionStatus.Committed, TransactionStatus.RolledBack)
    def GetStatus(s): return s._status
    def Commit(s):
        s.doc._fire_failures()
        s._status = TransactionStatus.Committed; return s._status
    def Assimilate(s): return s.Commit()
    def RollBack(s):
        s.doc._restore(s._snap); s._status = TransactionStatus.RolledBack; return s._status


class Transaction(_Txn): pass
class SubTransaction(_Txn):
    def __init__(s, doc): _Txn.__init__(s, doc)
class TransactionGroup(_Txn): pass


# ---- document --------------------------------------------------------------
class _Event(object):
    def __init__(s): s.handlers = []
    def __iadd__(s, h): s.handlers.append(h); return s
    def __isub__(s, h): s.handlers.remove(h); return s


class App(object):
    def __init__(s):
        s.VersionNumber = "2024"; s.FailuresProcessing = _Event()


class _FA(object):
    def GetFailureMessages(s): return []
    def DeleteWarning(s, m): pass


class _FArgs(_FPArgsBase):
    def GetFailuresAccessor(s): return _FA()
    def SetProcessingResult(s, r): pass


class Doc(object):
    def __init__(s):
        s.Title = "SIM"; s.Application = App(); s._state = {"els": {}, "next": 1000}
        s._cfg = build_config()
        lvl = Level(); lvl.Id = ElementId(5)
        s._levels = [lvl]
        s.ActiveView = type("V", (), {"GenLevel": lvl})()
    @property
    def _els(s): return s._state["els"]
    def _next(s):
        s._state["next"] += 1; return s._state["next"]
    def _snapshot(s):
        data = {}
        for k, e in s._els.items():
            data[k] = (e.Pinned, [(c, c.Origin, c._z, c.Radius, list(c.refs)) for c in e._conns],
                       dict((n, p.v) for n, p in e._params.items()))
        return {"els": dict(s._els), "next": s._state["next"], "data": data}
    def _restore(s, snap):
        s._state = {"els": dict(snap["els"]), "next": snap["next"]}
        for k, (pinned, conns, params) in snap["data"].items():
            e = s._els[k]
            e.Pinned = pinned
            e._deleted = False
            for c, o, z, r, refs in conns:
                c.Origin, c._z, c.Radius, c.refs = o, z, r, list(refs)
            for n, v in params.items():
                e._params[n].v = v
    def _fire_failures(s):
        for h in s.Application.FailuresProcessing.handlers:
            h(s.Application, _FArgs())
    def GetElement(s, eid):
        v = eid.Value if isinstance(eid, ElementId) else int(eid)
        return s._els.get(v)
    def Delete(s, ids):
        if isinstance(ids, ElementId): ids = [ids]
        for i in list(ids):
            p = s._els.pop(i.Value, None)
            if p is None: continue
            p._deleted = True
            for c in p._conns:
                for o in list(c.refs): c.DisconnectFrom(o)
    def Regenerate(s): pass


class FilteredElementCollector(object):
    def __init__(s, doc): s.doc = doc
    def OfClass(s, cls):
        if cls is FabricationPart:
            return list(s.doc._els.values())
        if cls is Level:
            return list(s.doc._levels)
        return []


Button.__deepcopy__ = lambda s, memo: s
Service.__deepcopy__ = lambda s, memo: s
