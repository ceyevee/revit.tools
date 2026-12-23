"""Tiny stand-in for the Revit fabrication API, good enough to run CI Tools scripts end to end
outside Revit. It is NOT Revit: it catches script errors and logic slips, not Revit behavior."""
from __future__ import print_function
import math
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


def _cross(a, b):
    return XYZ(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X)


def _rot(v, axis, ang):
    """Rotate vector v about unit axis by ang (right hand rule)."""
    c, s_ = math.cos(ang), math.sin(ang)
    return v.Multiply(c).Add(_cross(axis, v).Multiply(s_)).Add(axis.Multiply(axis.DotProduct(v) * (1 - c)))


XYZ.CrossProduct = lambda s, o: _cross(s, o)
XYZ.BasisX = XYZ(1, 0, 0); XYZ.BasisY = XYZ(0, 1, 0); XYZ.BasisZ = XYZ(0, 0, 1)


class Transform(object):
    def __init__(s, o, x, y, z): s.Origin = o; s.BasisX = x; s.BasisY = y; s.BasisZ = z


class ElementId(object):
    def __init__(s, v): s.Value = getattr(v, "number", None) or int(v)      # a number, or a BuiltInCategory
    def __eq__(s, o): return isinstance(o, ElementId) and o.Value == s.Value
    def __ne__(s, o): return not s.__eq__(o)
    def __hash__(s): return hash(s.Value)
    def __repr__(s): return "Id(%d)" % s.Value
ElementId.InvalidElementId = ElementId(-1)


class Enum(object):
    def __init__(s, name, number=None): s.name = name; s.number = number
    def __repr__(s): return s.name
    __str__ = __repr__


class ConnectorDomainType(object):
    Undefined = Enum("Undefined")


class ConnectorProfileType(object):
    Invalid = Enum("Invalid")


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
    def __init__(s, z, x=None, o=None):
        s.BasisZ = z; s.BasisX = x; s.Origin = o


class Connector(object):
    def __init__(s, owner, cid, origin, z, radius, body_id):
        s.Owner = owner; s.Id = cid; s.Origin = origin; s._z = z; s.Radius = radius
        s._body = body_id; s.refs = []; s.ConnectorType = ConnectorType.Physical
    @property
    def CoordinateSystem(s): return Basis(s._z, s.Owner._X, s.Origin)
    @property
    def IsConnected(s): return bool(s.refs)
    @property
    def AllRefs(s): return list(s.refs)
    @property
    def Width(s): return s.Radius * 2
    def GetFabricationConnectorInfo(s):
        return _ConnInfo(s)
    def ConnectTo(s, o):
        if s.Origin.DistanceTo(o.Origin) > 0.002:
            raise Exception("The connectors are not at the same location")
        if o not in s.refs: s.refs.append(o)
        if s not in o.refs: o.refs.append(s)
    def DisconnectFrom(s, o):
        if o in s.refs: s.refs.remove(o)
        if s in o.refs: o.refs.remove(s)


class _ConnInfo(object):
    """Like Revit's FabricationConnectorInfo: setting BodyConnectorId changes the part's end."""
    def __init__(s, c): s._c = c; s.IsBodyConnectorLocked = False
    @property
    def BodyConnectorId(s): return s._c._body
    @BodyConnectorId.setter
    def BodyConnectorId(s, v): s._c._body = v


class ConnMgr(object):
    def __init__(s, conns): s.Connectors = conns


class CategoryType(object):
    Model = Enum("Model"); Annotation = Enum("Annotation")


class Category(object):
    def __init__(s, name, cid, ctype=None):
        s.Name = name; s.Id = ElementId(cid); s.CategoryType = ctype or CategoryType.Model


class Param(object):
    """doc: when given, Set outside a transaction fails, as in Revit."""
    def __init__(s, name, st, value=None, ro=False, doc=None):
        s.Definition = type("Def", (), {"Name": name})(); s._doc = doc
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
        if s._doc is not None and not s._doc._open: raise Exception("sim: Set outside a transaction")
        s.v = v; return True


class Dim(object):
    def __init__(s, name): s.Name = name


class FabricationPart(object):
    def __init__(s, doc, button, d):
        s._id = ElementId(doc._next()); s._deleted = False; s.Pinned = False; s._btn = button
        s.ServiceId = button.ServiceId
        # Like Revit: a part shows the service name without its group ("CHWR (CU ...)"), not the
        # config's "Mechanical Piping: CHWR (CU ...)" (Chris's runs 2026-12-16).
        full = button._service.Name
        s.ServiceName = full.split(":", 1)[1].strip() if ":" in full else full
        s.ServiceAbbreviation = button._service.Abbreviation
        s.ProductLongDescription = button.Name; s.Name = button.Name
        s.Category = Category("MEP Fabrication Pipework", -2008208)
        s.LevelId = ElementId(5)
        kind = button._kind
        s.ServiceType = KIND_TYPE[kind]
        s._X, s._Y, s._Z = XYZ(1, 0, 0), XYZ(0, 1, 0), XYZ(0, 0, 1)   # the part's own frame
        s._o = XYZ(0, 0, 0)
        r = d / 2.0
        ends = button.ends_at(d)

        def two(L, r2=None):
            return [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0]),
                    Connector(s, 1, XYZ(L, 0, 0), XYZ(1, 0, 0), r if r2 is None else r2, ends[1])]
        if kind == "straight":
            s._conns = two(21.0)
            s.Location = LocationCurve()
        elif kind in CHAIN_KINDS:
            s._conns = two(button._len)
            s.Location = LocationPoint()
        elif kind == "reducer":
            s._conns = two(0.5, r * (2.0 / 3.0))
            s.Location = LocationPoint()
        elif kind == "tee":
            # run along X, branch toward +Y
            s._conns = two(0.6) + [Connector(s, 2, XYZ(0.3, 0.3, 0), XYZ(0, 1, 0), r, ends[2])]
            s.Location = LocationPoint()
        elif kind == "plug":
            # two connectors like Chris's 3/4" plug: one on the valve, the other open
            s._conns = two(0.08)
            s.Location = LocationPoint()
        elif kind == "cap":
            s._conns = [Connector(s, 0, XYZ(0, 0, 0), XYZ(-1, 0, 0), r, ends[0])]
            s.Location = LocationPoint()
        else:
            # valves: a length of their own, so a swap changes the length to make up
            L = 0.4 + (sum(ord(ch) for ch in button.Name) % 7) * 0.05
            s._conns = two(L)
            if kind == "valve3":
                # like Chris's Milwaukee ML233E (LUG): a third, 1 in side connector of type None
                s._conns.append(Connector(s, 2, XYZ(L / 2.0, 0.35, 0), XYZ(0, 1, 0), 0.5 / 12, 0))
            s.Location = LocationPoint()
        s._params = {"eM_Service Type": Param("eM_Service Type", StorageType.String, None, True),
                     "eM_Service Abbreviation": Param("eM_Service Abbreviation", StorageType.String,
                                                      button._service.Abbreviation, True),
                     "eM_Service Name": Param("eM_Service Name", StorageType.String, s.ServiceName, True)}
        if kind in ("valve", "valve3"):
            for n in ("PMI Valve#", "PMI Area Served", "PMI Comments", "PMI Location"):
                s._params[n] = Param(n, StorageType.String, None)
        doc._els[s.Id.Value] = s
    # --- geometry
    def _translate(s, v):
        s._o = s._o.Add(v)
        for c in s._conns:
            c.Origin = c.Origin.Add(v)
    def _rotate(s, point, axis, ang):
        axis = axis.Normalize()
        def rp(p): return point.Add(_rot(p.Subtract(point), axis, ang))
        s._o = rp(s._o)
        for c in s._conns:
            c.Origin = rp(c.Origin); c._z = _rot(c._z, axis, ang)
        s._X, s._Y, s._Z = _rot(s._X, axis, ang), _rot(s._Y, axis, ang), _rot(s._Z, axis, ang)
    def GetTransform(s): return Transform(s._o, s._X, s._Y, s._Z)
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
        """Turn the part the shortest way so mover faces fixed, then move it onto fixed.
        (Whether Revit keeps the roll this way is unknown; Swap Valve measures and fixes the roll.)"""
        part = mover.Owner
        want = fixed._z.Negate()
        dot = max(-1.0, min(1.0, mover._z.DotProduct(want)))
        if dot < 1 - 1e-9:
            axis = _cross(mover._z, want)
            if axis.GetLength() < 1e-9:      # opposite: turn half way round a side axis
                axis = part._Z if abs(part._Z.DotProduct(mover._z)) < 0.9 else part._Y
                axis = axis.Subtract(mover._z.Multiply(axis.DotProduct(mover._z)))
            part._rotate(mover.Origin, axis, math.acos(dot))
        part._translate(fixed.Origin.Subtract(mover.Origin))
        if ang:
            part._rotate(mover.Origin, mover._z, ang)
        for c in part._conns:
            for o in list(c.refs):
                if o.Origin.DistanceTo(c.Origin) > 0.002 or o._z.DotProduct(c._z) > -0.999:
                    c.DisconnectFrom(o)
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
        # an added part's end is "Matching End" (50) unless its button names the real type
        ab = a._body if a._body != 50 else getattr(a.Owner._btn, "_mate", 50)
        bb = b._body if b._body != 50 else getattr(b.Owner._btn, "_mate", 50)
        chain = svc._chain_between(bb, ab)     # listed from b's side
        if not chain:
            # Revit 2024 (run 8, 2026-12-17): when the service puts nothing between two fittings
            # (cap screw set to a lug/flange valve, threaded plug or reducing coupling to a valve),
            # ConnectAndCouple returns false and connects nothing. (A straight pipe end still connects.)
            if not isinstance(a.Owner.Location, LocationCurve) and not isinstance(b.Owner.Location, LocationCurve):
                return False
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
        for btn in chain:
            part = FabricationPart(doc, btn, b.Radius * 2)
            FabricationPart.AlignPartByConnectors(doc, part._conns[0], prev, 0.0)
            c0, c1 = part._conns
            p = c1.Origin
            c0.ConnectTo(prev)
            prev = c1
        shift = p.Subtract(a.Origin)
        if shift.GetLength() > 1e-9:
            # Revit 2024 (runs 7 and 9): a's part moves out together with the zero-length joint
            # behind it; the straight behind that is NOT stretched: it stays connected with a gap.
            group, todo = [a.Owner], [a.Owner]
            while todo:
                e = todo.pop()
                for c in e._conns:
                    if c is a:
                        continue
                    for o in c.refs:
                        op = o.Owner
                        if op in group or isinstance(op.Location, LocationCurve):
                            continue
                        if getattr(op, "_btn", None) is not None and op._btn._kind == "joint" and op._btn._len == 0:
                            group.append(op)
                            todo.append(op)
            for e in group:
                e._translate(shift)
        a.ConnectTo(prev)
        return True

    @staticmethod
    def RotateConnectedPartByConnector(doc, c, ang):
        """Turns c's part about c's axis. The sign is the opposite of the right hand rule on c's
        direction, on purpose: Revit's sign is not documented, so Swap Valve must measure."""
        c.Owner._rotate(c.Origin, c._z, -ang)
        return True


def _box(s, view):
    ends = [c.Origin for c in s._conns] or [s._o]
    b = type("Box", (), {})()
    b.Min = XYZ(*[min(getattr(p, k) for p in ends) for k in "XYZ"])
    b.Max = XYZ(*[max(getattr(p, k) for p in ends) for k in "XYZ"])
    return b


FabricationPart.get_BoundingBox = _box


class FamilyInstance(object):
    """A loaded .rfa part (an outside valve, a pump, a lavatory): connectors like a fab part's, no service."""
    def __init__(s, doc, family, category, at=None, d=1.0 / 12, length=0.5):
        s.Id = ElementId(doc._next()); s.Name = family; s.Category = category; s.Pinned = False; s._deleted = False
        s.Symbol = type("Symbol", (), {"FamilyName": family})()
        s._o = at or XYZ(); s._X, s._Y, s._Z = XYZ(1, 0, 0), XYZ(0, 1, 0), XYZ(0, 0, 1)
        s._conns = [Connector(s, 0, s._o, XYZ(-1, 0, 0), d / 2, 0),
                    Connector(s, 1, s._o.Add(XYZ(length, 0, 0)), XYZ(1, 0, 0), d / 2, 0)]
        s.MEPModel = type("MEPModel", (), {"ConnectorManager": ConnMgr(s._conns)})()
        s._params = {}
        doc._els[s.Id.Value] = s
    @property
    def Parameters(s): return list(s._params.values())
    def LookupParameter(s, n): return s._params.get(n)
    get_BoundingBox = _box


class AssemblyInstance(object):
    def __init__(s, doc, members):
        s.Id = ElementId(doc._next()); s._members = [m.Id for m in members]; s.Pinned = False; s._conns = []
        s.Category = Category("Assemblies", -2000267); s._params = {}
        s._o, s._X, s._Y, s._Z = XYZ(), XYZ(1, 0, 0), XYZ(0, 1, 0), XYZ(0, 0, 1)
        doc._els[s.Id.Value] = s
    def GetMemberIds(s): return list(s._members)


class ElementTransformUtils(object):
    @staticmethod
    def MoveElement(doc, eid, v):
        ElementTransformUtils.MoveElements(doc, [eid], v)

    @staticmethod
    def MoveElements(doc, ids, v):
        moved = set(i.Value for i in ids)
        if any(doc._els[i.Value].Pinned for i in ids):
            # Revit's behavior here isn't confirmed; Swap Valve unpins before moving, so refuse
            raise Exception("sim: can't move a pinned element")
        for i in ids:
            doc._els[i.Value]._translate(v)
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


    @staticmethod
    def RotateElement(doc, eid, line, ang):
        """Right-hand turn about the line. Connections to parts that don't turn along are dropped."""
        p = doc._els[eid.Value]
        if p.Pinned:
            raise Exception("sim: can't rotate a pinned element")
        p._rotate(line._o, line._d, ang)
        for c in p._conns:
            for o in list(c.refs):
                if o.Origin.DistanceTo(c.Origin) > 0.002 or o._z.DotProduct(c._z) > -0.999:
                    c.DisconnectFrom(o)


class Line(object):
    @staticmethod
    def CreateUnbound(origin, direction):
        ln = Line(); ln._o = origin; ln._d = direction.Normalize(); return ln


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
              14: ("Threaded Ends", "Male Pipe Thread"), 15: ("Weld Ends", "Bevel End 37.5"), 0: ("", "None"),
              50: ("Fitting", "Matching End")}
TYPE_NAMES = {1: "Pipework", 2: "Valve", 3: "Joint", 4: "Coupling", 6: "Weld"}
KIND_TYPE = {"straight": 1, "valve": 2, "valve3": 2, "joint": 3, "coupling": 4, "reducer": 1, "bolts": 1,
             "adapter": 1, "weld": 6, "tee": 1, "plug": 1, "cap": 1}
CHAIN_KINDS = ("joint", "coupling", "bolts", "adapter", "weld")


class Config(object):
    def __init__(s): s._services = []
    def GetAllLoadedServices(s): return list(s._services)
    def GetServiceTypeName(s, i): return TYPE_NAMES[i]
    def GetFabricationConnectorGroup(s, c): return CONN_NAMES[c][0]
    def GetFabricationConnectorName(s, c): return CONN_NAMES[c][1]
    def GetAllFabricationConnectorDefinitions(s, domain, profile): return sorted(CONN_NAMES)


# Added parts, from Chris's Revit 2024 runs (Swap Valve Test runs 1 and 2, 2026-12-15).
COUPLING_107N = ("Style 107N QuickVic Rigid Coupling EHP Gasket", "coupling", 0.0)
COUPLING_607 = ("Style 607 Rigid Coupling EHP Gasket", "coupling", 0.0)
NIPPLE_45F = ("No. 45F Flanged Adapter Nipple", "adapter", 0.33)
BOLTS = ("150# Cap Screw Set", "bolts", 0.0)
SOLDER = ("Solder Joint", "joint", 0.0)
THREAD = ("Copper Thread Joint", "joint", 0.0)
MALE_ADAPTER = ("604-2 Male Fitting Adapter FtgxMPT", "adapter", 0.1)
# Revit run 7/9 (2026-12-17): copper pipe > solder joint > 604 Male Adapter CxM (MPT) > thread joint > FPT valve.
# Swapped to an ML233E lug valve, Revit adds cap screw set > 775 threaded companion flange > thread joint
# between the adapter's MPT and the lug; that pushes the adapter 0.032 in out and the pipe isn't stretched.
MALE_ADAPTER_604 = ("604 Male Adapter CxM", "adapter", 0.1, 14)
COMPANION_775 = ("775 Threaded Companion Flange 150#", "adapter", 0.032 / 12.0)
COMPANION = ("741 Companion Flange 125#", "adapter", 0.1)
WELD = ("Butt Weld Joint", "weld", 0.0)
WELD_NECK = ("150# Raised Face Weld Neck Flange", "adapter", 0.3)
PP_MPT = ("ProPress x MPT Adapter", "adapter", 0.1)
PP_FLANGE = ("ProPress Companion Flange", "adapter", 0.1)
PP_CUP = ("ProPress x C Adapter", "adapter", 0.1)
CU_VIC = ("Copper x Grooved Adapter", "adapter", 0.2)
FEMALE_ADAPTER = ("603 Female Adapter CxFPT", "adapter", 0.1)
PP_FEMALE = ("ProPress x FPT Adapter", "adapter", 0.1)

# pipe connector -> valve connector: parts added, listed from the pipe side
RULES = {
    "grooved": {(8, 14): [THREAD],
                (1, 2): [COUPLING_107N], (1, 9): [COUPLING_107N, NIPPLE_45F, BOLTS],
                (1, 3): [COUPLING_107N, NIPPLE_45F, BOLTS], (1, 5): [COUPLING_107N, CU_VIC, SOLDER],
                (1, 8): [COUPLING_107N, MALE_ADAPTER, THREAD]},
    "cuvic": {(5, 14): [SOLDER, FEMALE_ADAPTER, THREAD], (8, 14): [THREAD],
              (11, 2): [COUPLING_607], (11, 5): [SOLDER], (11, 8): [SOLDER, MALE_ADAPTER, THREAD],
              (11, 9): [COUPLING_607, NIPPLE_45F, BOLTS]},
    "solder": {(5, 14): [SOLDER, FEMALE_ADAPTER, THREAD], (8, 14): [THREAD],
               (4, 5): [SOLDER], (4, 8): [SOLDER, MALE_ADAPTER_604, THREAD], (4, 9): [SOLDER, COMPANION, BOLTS],
               (14, 9): [THREAD, COMPANION_775, BOLTS],
               (4, 3): [SOLDER, COMPANION, BOLTS], (4, 2): [SOLDER, CU_VIC, COUPLING_107N],
               (4, 7): [PP_CUP], (4, 13): [PP_CUP], (12, 9): [WELD, WELD_NECK, BOLTS],
               (12, 5): [WELD, CU_VIC, SOLDER], (12, 2): [WELD, COUPLING_107N]},
    "propress": {(7, 14): [PP_FEMALE, THREAD], (13, 14): [PP_FEMALE, THREAD],
                 (6, 8): [PP_MPT, THREAD], (6, 9): [PP_FLANGE, BOLTS], (6, 3): [PP_FLANGE, BOLTS],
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
        if callable(pipe_ends):
            s.add("Fittings", "Tee", "tee", lambda d: tuple(pipe_ends(d)) + (pipe_ends(d)[0],))
        else:
            s.add("Fittings", "Tee", "tee", tuple(pipe_ends) + (pipe_ends[0],))
        if pipe_ends == (6, 6):
            s.add("Fittings", "ProPress Plug", "plug", (6, 0))     # pressed plug
        else:
            s.add("Fittings", "Threaded Plug", "plug", (14, 0))
        s.add("Fittings", "Cap", "cap", (50,))
        for v_ in valves:
            s.add("Valves", v_[0], v_[2] if len(v_) > 2 else "valve", v_[1])
        s.add("Valves", "Broken Valve", "valve", (1, 1))
        made = {}
        for key, chain in rules.items():
            btns = []
            for item in chain:
                pname, kind, length = item[:3]
                if pname not in made:
                    made[pname] = s.add("Joints", pname, kind, (50, 50), sizes=(), length=length)
                    if len(item) > 3:
                        made[pname]._mate = item[3]
                btns.append(made[pname])
            s._rules[key] = btns
        s.add("Hangers", "Clevis", "hanger", (0, 0))
        cfg._services.append(s)

    lug = ("LD-2000 Butterfly Valve", (9, 9))
    lug3 = ("Milwaukee Butterfly Valve for Potable Water ML233E (LUG)", (9, 9), "valve3")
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
             ("Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)", (8, 8)), lug, lug3],
            RULES["solder"], ("600 Reducing Coupling CxC", (50, 4)))
        svc("%s: %s (CU Viega ProPress)" % (grp, sys_), sys_, (6, 6),
            [("RWV 5020AB VALVE", (7, 7)), ("Viega No.2973 Ball Valve (PxP)", (13, 13)),
             ("Milwaukee Brass 2-Piece Ball Valve BA-400 (FPT)", (8, 8))],
            RULES["propress"], ("125# LF Threaded Brass Reducing Coupling", (50, 6)))
    # copper below 2.5", steel buttweld above (as in Chris's model)
    svc("Mechanical Piping: HHWS (CU Solder Nibco x BW Weld Bend)", "HHWS",
        lambda d: (12, 12) if d >= 2.5 / 12 else (4, 4),
        [("S-585-70 Ball Valve", (5, 5)), ("Apollo 77-200 Full Port Soldered End Ball Valve", (5, 5)),
         ("T-585-70 Ball Valve", (8, 8)), lug, ("Aquanomix AX2WV Series 2-Way Butterfly Valve", (9, 9)), lug3],
        RULES["solder"], ("Concentric Reducer", (50, 4)))
    # DHW and DHWR: a plain "contains DHW" would mix them up (not in the test's service list)
    for sys_ in ("DHWR", "DHW"):
        svc("Plumbing - Water: %s (CU Soldered Nibco)" % sys_, sys_, (4, 4),
            [("Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", (5, 5))], RULES["solder"],
            ("600 Reducing Coupling CxC", (50, 4)))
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
    _writes = False                 # only a Transaction lets you change the model
    def Start(s):
        s._snap = s.doc._snapshot(); s._status = TransactionStatus.Started
        s.doc._open += s._writes; return s._status
    def HasStarted(s): return s._status is not TransactionStatus.Uninitialized
    def HasEnded(s): return s._status in (TransactionStatus.Committed, TransactionStatus.RolledBack)
    def GetStatus(s): return s._status
    def Commit(s):
        s.doc._fire_failures()
        s.doc._open -= s._writes
        s._status = TransactionStatus.Committed; return s._status
    def Assimilate(s): return s.Commit()
    def RollBack(s):
        s.doc._open -= s._writes
        s.doc._restore(s._snap); s._status = TransactionStatus.RolledBack; return s._status


class Transaction(_Txn): _writes = True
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
        s.Title = "SIM"; s.Application = App(); s._state = {"els": {}, "next": 1000, "tags": {},
                                                                       "looks": {}}
        s._open = 0; s.IsWorkshared = False
        s._cfg = build_config()
        lvl = Level(); lvl.Id = ElementId(5)
        s._levels = [lvl]
        s.ActiveView = ViewPlan(ElementId(7), lvl); s.ActiveView._doc = s
    @property
    def _els(s): return s._state["els"]
    @property
    def _tags(s): return s._state["tags"]
    def _next(s):
        s._state["next"] += 1; return s._state["next"]
    def _snapshot(s):
        data = {}
        for k, e in s._els.items():
            data[k] = (e.Pinned, [(c, c.Origin, c._z, c.Radius, list(c.refs), c._body) for c in e._conns],
                       dict((n, p.v) for n, p in e._params.items()), (e._o, e._X, e._Y, e._Z))
        tags = dict((k, t._state()) for k, t in s._tags.items())
        return {"els": dict(s._els), "next": s._state["next"], "data": data, "tags": dict(s._tags),
                "tagdata": tags, "looks": dict(s._state["looks"])}
    def _restore(s, snap):
        s._state = {"els": dict(snap["els"]), "next": snap["next"], "tags": dict(snap["tags"]),
                    "looks": dict(snap["looks"])}
        for k, st in snap["tagdata"].items():
            s._tags[k]._set_state(st)
        for k, (pinned, conns, params, frame) in snap["data"].items():
            e = s._els[k]
            e.Pinned = pinned
            e._deleted = False
            e._o, e._X, e._Y, e._Z = frame
            for c, o, z, r, refs, body in conns:
                c.Origin, c._z, c.Radius, c.refs, c._body = o, z, r, list(refs), body
            for n, v in params.items():
                e._params[n].v = v
    def _fire_failures(s):
        for h in s.Application.FailuresProcessing.handlers:
            h(s.Application, _FArgs())
    def GetElement(s, eid):
        v = eid.Value if isinstance(eid, ElementId) else int(eid)
        if v == 7:
            return s.ActiveView
        return s._els.get(v) or s._tags.get(v)
    def Delete(s, ids):
        if isinstance(ids, ElementId): ids = [ids]
        for i in list(ids):
            if s._tags.pop(i.Value, None) is not None:
                continue
            p = s._els.pop(i.Value, None)
            if p is None: continue
            for k, t in list(s._tags.items()):      # Revit deletes the tags of a deleted element
                if t._el == i.Value:
                    del s._tags[k]
            p._deleted = True
            for c in p._conns:
                for o in list(c.refs): c.DisconnectFrom(o)
    def Regenerate(s): pass


class View(object):
    def __init__(s, vid, lvl):
        s.Id = vid; s.GenLevel = lvl; s.Name = "Sim Plan"; s.ViewType = ViewType.FloorPlan
        s.RightDirection, s.UpDirection = XYZ(1, 0, 0), XYZ(0, 1, 0); s._doc = None
    # graphics of one element in this view
    def AreGraphicsOverridesAllowed(s): return True
    def GetElementOverrides(s, eid): return s._doc._state["looks"].get(eid.Value) or OverrideGraphicSettings()
    def SetElementOverrides(s, eid, look):
        if not s._doc._open: raise Exception("sim: SetElementOverrides outside a transaction")
        s._doc._state["looks"][eid.Value] = look


class ViewPlan(View): pass
class ViewSection(View): pass
class View3D(View): pass


class Color(object):
    def __init__(s, r, g, b): s.rgb = (r, g, b)


class OverrideGraphicSettings(object):
    def __init__(s): s.set = {}
    def SetProjectionLineColor(s, c): s.set["line"] = c.rgb
    def SetSurfaceForegroundPatternId(s, i): s.set["fill"] = i
    def SetSurfaceForegroundPatternColor(s, c): s.set["surface"] = c.rgb
    def SetHalftone(s, on): s.set["halftone"] = on
    def SetSurfaceTransparency(s, n): s.set["transparency"] = n


class FillPatternElement(object):
    Id = ElementId(3)
    def GetFillPattern(s): return type("FillPattern", (), {"IsSolidFill": True})()


class CheckoutStatus(object):
    NotOwned = Enum("NotOwned"); OwnedByOtherUser = Enum("OwnedByOtherUser")


class WorksharingUtils(object):
    others = set()                  # ids another user has checked out
    @staticmethod
    def GetCheckoutStatus(doc, eid):
        return CheckoutStatus.OwnedByOtherUser if eid.Value in WorksharingUtils.others else CheckoutStatus.NotOwned


class ViewType(object):
    FloorPlan = Enum("FloorPlan"); ThreeD = Enum("ThreeD")


class TagOrientation(object):
    Horizontal = Enum("Horizontal"); Vertical = Enum("Vertical")


class LeaderEndCondition(object):
    Attached = Enum("Attached"); Free = Enum("Free")


class BuiltInCategory(object):
    OST_FabricationPipeworkTags = Enum("OST_FabricationPipeworkTags")
    OST_PlumbingFixtures = Enum("OST_PlumbingFixtures", -2001160)
    OST_MechanicalEquipment = Enum("OST_MechanicalEquipment", -2001140)
    OST_PipeAccessory = Enum("OST_PipeAccessory", -2008055)


class Reference(object):
    def __init__(s, element): s.ElementId = element.Id


TAG_TYPE_ID = ElementId(9)


class IndependentTag(object):
    """Just enough of a tag: owner view, head, leader, the element it tags."""
    def __init__(s, doc, type_id, view_id, el_id, leader, orient, pnt):
        s.Id = ElementId(doc._next()); s._type = type_id; s.OwnerViewId = view_id; s._el = el_id
        s.HasLeader = leader; s.TagOrientation = orient; s.TagHeadPosition = pnt
        s.LeaderEndCondition = LeaderEndCondition.Attached; s._end = None; s._elbow = None
        s.RotationAngle = 0.0
        doc._tags[s.Id.Value] = s
    def _state(s):
        return (s.TagHeadPosition, s.HasLeader, s.TagOrientation, s.LeaderEndCondition, s._end, s._elbow,
                s.RotationAngle)
    def _set_state(s, st):
        (s.TagHeadPosition, s.HasLeader, s.TagOrientation, s.LeaderEndCondition, s._end, s._elbow,
         s.RotationAngle) = st
    @staticmethod
    def Create(doc, type_id, view_id, ref, leader, orient, pnt):
        if type_id != TAG_TYPE_ID:
            raise Exception("sim: unknown tag type")
        if doc.GetElement(ref.ElementId) is None:
            raise Exception("sim: nothing to tag")
        # Like Revit (Chris's run 2026-12-16): the head doesn't land on the point given to Create.
        if leader:
            pnt = pnt.Add(XYZ(0.9, 1.9, 0.0))
        return IndependentTag(doc, type_id, view_id, ref.ElementId.Value, leader, orient, pnt)
    def GetTypeId(s): return s._type
    def GetTaggedLocalElementIds(s): return [ElementId(s._el)]
    def GetTaggedReferences(s):
        r = Reference.__new__(Reference); r.ElementId = ElementId(s._el); return [r]
    def HasLeaderElbow(s, ref): return s._elbow is not None
    def GetLeaderElbow(s, ref): return s._elbow
    def SetLeaderElbow(s, ref, p): s._elbow = p
    def GetLeaderEnd(s, ref):
        if s.LeaderEndCondition is not LeaderEndCondition.Free:
            raise Exception("sim: leader end is attached")
        return s._end
    def SetLeaderEnd(s, ref, p): s._end = p


class FilteredElementCollector(object):
    def __init__(s, doc, view_id=None): s.doc = doc; s._cat = None
    def OfClass(s, cls):
        if cls in (FabricationPart, FamilyInstance, AssemblyInstance):
            return [e for e in s.doc._els.values() if isinstance(e, cls)]
        if cls is FillPatternElement:
            return [FillPatternElement()]
        if cls is Level:
            return list(s.doc._levels)
        if cls is IndependentTag:
            return list(s.doc._tags.values())
        return []
    def OfCategory(s, cat): s._cat = cat; return s
    def WhereElementIsElementType(s): return s
    def WhereElementIsNotElementType(s): return list(s.doc._els.values())
    def FirstElementId(s):
        return TAG_TYPE_ID if s._cat is BuiltInCategory.OST_FabricationPipeworkTags else ElementId.InvalidElementId


Button.__deepcopy__ = lambda s, memo: s
Service.__deepcopy__ = lambda s, memo: s
