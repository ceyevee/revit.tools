"""Tiny stand-in for the Revit fabrication API, good enough to run CI Tools scripts end to end
outside Revit. It is NOT Revit: it catches script errors and logic slips, not Revit behavior."""
import copy, math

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
        s.ServiceType = {"straight": 1, "valve": 2, "joint": 3, "coupling": 4, "reducer": 5, "bolts": 1}[kind]
        r = d / 2.0
        if kind == "straight":
            L = 10.0
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, button._ends[0]),
                        Connector(s, 1, XYZ(L, 0, 0), XYZ(1, 0, 0), r, button._ends[1])]
            s.Location = LocationCurve()
        elif kind in ("joint", "coupling", "bolts"):
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, button._ends[0]),
                        Connector(s, 1, XYZ(0, 0, 0), XYZ(1, 0, 0), r, button._ends[1])]
            s.Location = LocationPoint()
        elif kind == "reducer":
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, button._ends[0]),
                        Connector(s, 1, XYZ(0.5, 0, 0), XYZ(1, 0, 0), r * 0.5, button._ends[1])]
            s.Location = LocationPoint()
        else:
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, button._ends[0]),
                        Connector(s, 1, XYZ(0.6, 0, 0), XYZ(1, 0, 0), r, button._ends[1])]
            s.Location = LocationPoint()
        s._params = {"eM_Service Type": Param("eM_Service Type", StorageType.String, None, True)}
        if kind == "valve":
            for n in ("PMI Valve#", "PMI Area Served", "PMI Comments"):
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
        if a.Origin.DistanceTo(b.Origin) > 0.002 or a._z.DotProduct(b._z) > -0.999:
            raise Exception("The fabrication part connectors are not aligned")
        if a.IsConnected or b.IsConnected:
            return False
        svc = a.Owner._btn._service
        jb = svc._joint_for(a._body, b._body)
        if a.Owner._btn._kind in ("joint", "coupling", "bolts") or b.Owner._btn._kind in ("joint", "coupling", "bolts"):
            jb = None
        if jb is None:
            a.ConnectTo(b)
            return True
        j = FabricationPart(doc, jb, a.Radius * 2)
        for c in j._conns:
            c.Origin = XYZ(a.Origin.X, a.Origin.Y, a.Origin.Z)
        j._conns[0]._z = b._z; j._conns[1]._z = a._z
        j._conns[0].ConnectTo(a); j._conns[1].ConnectTo(b)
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
    def __init__(s, service, pal, idx, name, kind, ends, sizes=(1, 3, 4)):
        s._service = service; s.ServiceId = service.ServiceId; s.PaletteIndex = pal; s.ButtonIndex = idx
        s.Name = name; s._kind = kind; s._ends = ends; s._sizes = sizes
        s.IsAHanger = kind == "hanger"; s.IsStraight = kind == "straight"; s.IsExcluded = True
        s.ConditionCount = 1
    def GetConditionLowerValue(s, i): return 0.0
    def GetConditionUpperValue(s, i): return 1e9
    def IsUnrestrictedCondition(s, i): return True
    def GetConditionDescription(s, i): return "all"


class Service(object):
    def __init__(s, sid, name, abbr):
        s.ServiceId = sid; s.Name = name; s.Abbreviation = abbr; s.FabricationSystemName = abbr
        s._pal = []; s._joint_rules = {}
    def add(s, pal, name, kind, ends, sizes=(1, 3, 4)):
        names = [p[0] for p in s._pal]
        if pal not in names:
            s._pal.append((pal, []))
            names.append(pal)
        g = names.index(pal)
        b = Button(s, g, len(s._pal[g][1]), name, kind, ends, sizes)
        s._pal[g][1].append(b)
        return b
    @property
    def PaletteCount(s): return len(s._pal)
    def GetPaletteName(s, g): return s._pal[g][0]
    def GetButtonCount(s, g): return len(s._pal[g][1])
    def GetButton(s, g, b): return s._pal[g][1][b]
    def _joint_for(s, a, b):
        return s._joint_rules.get(frozenset((a, b)))


CONN_NAMES = {1: ("Grooved Ends", "Grooved End"), 2: ("Victaulic Ends", "Vic Grooved Male"),
              3: ("Flanged 150# Bolt Pattern", "150 # Flange"), 4: ("Solder/Ftg", "Copper Ftg"),
              5: ("Solder/Cup", "Copper Solder Cup"), 6: ("Viega", "Viega Copper Ftg"),
              7: ("Viega", "VIE_ProPress-Socket"), 8: ("Brass Female Pipe Threads", "Hex End Female Pipe Thread"),
              9: ("Lug Patterns", "150# Lug Pattern")}
TYPE_NAMES = {1: "Pipework", 2: "Valve", 3: "Joint", 4: "Coupling", 5: "Pipework"}


class Config(object):
    def __init__(s): s._services = []
    def GetAllLoadedServices(s): return list(s._services)
    def GetServiceTypeName(s, i): return TYPE_NAMES[i]
    def GetFabricationConnectorGroup(s, c): return CONN_NAMES[c][0]
    def GetFabricationConnectorName(s, c): return CONN_NAMES[c][1]


def build_config():
    cfg = Config()
    sid = [100]

    def svc(name, abbr, pipe_end, valves, joint_rules):
        sid[0] += 1
        s = Service(sid[0], name, abbr)
        s.add("Pipe", "Pipe", "straight", (pipe_end, pipe_end), sizes=())
        s.add("Fittings", "Concentric Reducer", "reducer", (pipe_end, pipe_end))
        s.add("Fittings", "Reducing Tee", "valve", (pipe_end, pipe_end))
        for name_, ends in valves:
            s.add("Valves", name_, "valve", ends)
        s.add("Valves", "Broken Valve", "valve", (1, 1))
        for (a, b), (jname, kind) in joint_rules.items():
            jb = s.add("Joints", jname, kind, (a, b))
            s._joint_rules[frozenset((a, b))] = jb
        s.add("Hangers", "Clevis", "hanger", (0, 0))
        cfg._services.append(s)

    grooved_j = {(1, 1): ("Grooved Coupling", "coupling"), (1, 2): ("Grooved Coupling", "coupling"),
                 (1, 3): ("150# Cap Screw Set", "bolts")}   # a Pipework part, not a joint
    solder_j = {(4, 5): ("Soldered Joint", "joint"), (4, 8): ("Copper x Brass FPT", "joint"),
                (4, 4): ("Soldered Joint", "joint")}
    press_j = {(6, 7): ("ProPress Joint", "joint"), (6, 6): ("ProPress Joint", "joint"),
               (6, 8): ("ProPress x FPT", "joint")}
    svc("Mechanical Piping: CHWS (CS Grooved Victaulic)", "CHWS", 1,
        [("Lug Butterfly Valve LD", (3, 3)), ("Grooved Ball Valve", (2, 2)), ("Grooved Butterfly Valve", (2, 2)), ("Lug Butterfly Valve", (3, 3))], grooved_j)
    svc("Mechanical Piping: CHWS (CU Victaulic)", "CHWS", 4,
        [("Solder Ball Valve", (5, 5)), ("Solder Gate Valve", (5, 5)), ("Threaded Ball Valve", (8, 8))], solder_j)
    for sys_ in ("HHWS", "DCW"):
        grp = "Mechanical Piping" if sys_ == "HHWS" else "Plumbing - Water"
        svc("%s: %s (CU Soldered Nibco)" % (grp, sys_), sys_, 4,
            [("Solder Ball Valve", (5, 5)), ("Solder Check Valve", (5, 5)), ("Threaded Ball Valve", (8, 8))], solder_j)
        svc("%s: %s (CU Viega ProPress)" % (grp, sys_), sys_, 6,
            [("ProPress Ball Valve", (7, 7)), ("ProPress Check Valve", (7, 7)), ("Threaded Ball Valve", (8, 8))], press_j)
    svc("Mechanical Piping: HHWS (CU Solder Nibco x BW Weld Bend)", "HHWS", 4,
        [("Solder Ball Valve", (5, 5)), ("Solder Balance Valve", (5, 5))], solder_j)
    svc("Mechanical Piping: CWS (CU Soldered Nibco)", "CWS", 4, [("Solder Ball Valve", (5, 5))], solder_j)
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


class _FArgs(object):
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
