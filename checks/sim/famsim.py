# -*- coding: utf-8 -*-
"""A small stand-in for Revit's family editor, for the P-Trap and Disposal Builders. It is NOT Revit.

It does the family math for real: types, instance values, formulas, nested families, labeled dimensions,
hinges on reference lines and connectors that ride on faces of nested parts. It also refuses what Revit is
documented to refuse: edits outside a transaction, loading inside one, open or too short profiles, a sketch off
its plane, a type formula that reads an instance parameter, a label whose value doesn't match the drawing.
What it can't tell is which hinge methods Revit itself accepts, so BROKEN lets a test switch methods off."""
from __future__ import division
import math
import os
import re

FAULT = {"n": 0, "at": None}      # makes the at-th change to any document throw
BROKEN = set()          # any of: faces, built, align, lineardim, symbolfaces, connectors, diameter, drift, facehost, partangle,
                        # linesketch, flip, angular, levelhost, levelsketch, point, deep, edges, nosolid, viewonly, downonly,
                        # norefs, stuckdim, projects, isref, oddrefs, linehandle, stuckhandle, tips, unseen, originref, nolineref, blanktext, handlejam,
                        # planedim, setbackcommit, keepplanes, endlock, drainjam, trig, rimplane, stuckring, nopurge, purgejam, stubborn, secondpass, loosechrome,
                        # Disposal Builder: noelevation, planehost, offsetparam, standflip, backplanes, planesketch, zdim, hiddenseen, stucklevel, minusnormal
                        # Shower Builder: radial, diametric, sketchrefs, edgerefs, loosecircle, facealign, startparam, ydim, badrange
MIN_CURVE = 0.00256
EPS = 1e-6


class ApiError(Exception):
    pass


def need(ok, text):
    if not ok:
        raise ApiError(text)


class XYZ(object):
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.X, self.Y, self.Z = float(x), float(y), float(z)

    def __add__(self, o):
        return XYZ(self.X + o.X, self.Y + o.Y, self.Z + o.Z)

    def __sub__(self, o):
        return XYZ(self.X - o.X, self.Y - o.Y, self.Z - o.Z)

    def __mul__(self, k):
        return XYZ(self.X * k, self.Y * k, self.Z * k)

    def DotProduct(self, o):
        return self.X * o.X + self.Y * o.Y + self.Z * o.Z

    def CrossProduct(self, o):
        return XYZ(self.Y * o.Z - self.Z * o.Y, self.Z * o.X - self.X * o.Z, self.X * o.Y - self.Y * o.X)

    def GetLength(self):
        return math.sqrt(self.DotProduct(self))


XYZ.Zero, XYZ.BasisX, XYZ.BasisY, XYZ.BasisZ = XYZ(), XYZ(1, 0, 0), XYZ(0, 1, 0), XYZ(0, 0, 1)


def near(a, b, tol=EPS):
    return (a - b).GetLength() < tol


class Transform(object):
    def __init__(self, o, x, y, z):
        self.Origin, self.BasisX, self.BasisY, self.BasisZ = o, x, y, z

    def OfVector(self, v):
        return self.BasisX * v.X + self.BasisY * v.Y + self.BasisZ * v.Z

    def OfPoint(self, p):
        return self.Origin + self.OfVector(p)

    def Multiply(self, t):
        return Transform(self.OfPoint(t.Origin), self.OfVector(t.BasisX), self.OfVector(t.BasisY),
                         self.OfVector(t.BasisZ))


Transform.Identity = Transform(XYZ.Zero, XYZ.BasisX, XYZ.BasisY, XYZ.BasisZ)


def turn(origin, angle):
    c, s = math.cos(angle), math.sin(angle)
    return Transform(origin, XYZ(c, s, 0), XYZ(-s, c, 0), XYZ.BasisZ)


# ---- curves and profiles
class Curve(object):
    Reference = None

    def GetEndPointReference(self, i):
        return Ref("end", self.owner, index=i)

    owner = None

    def GetEndPoint(self, i):
        if self.owner is None:          # not in a document yet
            return (self.a, self.b)[i]
        w, vals = self.owner, self.owner.doc.values()
        near_plane, off = w.auto.get(i, (None, 0))
        d = (self.a, self.b)[i] - w.start
        p = moved(w.start, w.dims if "stuckhandle" not in BROKEN else {}, vals) + d
        for plane in w.ends.get(i, ()):       # an end locked to a plane goes along with it
            if abs(plane.Normal.Y) > 0.5:
                return XYZ(p.X, plane.at(vals).Y, p.Z)
            if abs(plane.Normal.X) > 0.5 and w.level:
                return XYZ(plane.at(vals).X, p.Y, p.Z)
        if near_plane is not None and near_plane.Id.Value in w.doc.els:
            if w.level:
                return XYZ(near_plane.at(vals).X + off, p.Y, p.Z)
            return XYZ(p.X, near_plane.at(vals).Y + off, p.Z)
        return p


class Line(Curve):
    @staticmethod
    def CreateBound(a, b):
        need((b - a).GetLength() > MIN_CURVE, "curve too short")
        c = Line()
        c.a, c.b, c.pts = a, b, [a, b]
        return c


class Arc(Curve):
    full = False

    @staticmethod
    def Create(a, b, mid, end=None, xaxis=None, yaxis=None):
        if xaxis is not None:                # center, radius, from, to, x axis, y axis: a full circle
            need(b > MIN_CURVE and abs(end - mid - 2 * math.pi) < 1e-9, "only full circles here")
            need(abs(xaxis.DotProduct(yaxis)) < EPS, "the axes aren't square")
            c = Arc()
            c.a = c.b = c.mid = a + xaxis * b
            c.center, c.radius, c.full, c.pts = a, b, True, [a, a + xaxis * b, a + yaxis * b, a - yaxis * b]
            return c
        n = (b - a).CrossProduct(mid - a)
        need(n.GetLength() > 1e-9, "arc points are in line")
        c = Arc()
        c.a, c.b, c.mid, c.pts = a, b, mid, [a, mid, b]
        u, v = b - a, mid - a
        uu, vv, uv = u.DotProduct(u), v.DotProduct(v), u.DotProduct(v)
        d = 2 * (uu * vv - uv * uv)
        c.center = a + u * (vv * (uu - uv) / d) + v * (uu * (vv - uv) / d)
        c.radius = (a - c.center).GetLength()
        return c


class _Array(list):
    Append = list.append


class CurveArray(_Array):
    pass


class CurveArrArray(_Array):
    pass


class ReferenceArray(_Array):
    pass


def check_loops(profile, plane):
    for lp in profile:
        for i, c in enumerate(lp):
            need(near(c.b, lp[(i + 1) % len(lp)].a), "the loop isn't closed")
            for p in c.pts:
                need(abs((p - plane.Origin).DotProduct(plane.Normal)) < EPS, "the sketch is off its plane")


class Plane(object):
    @staticmethod
    def CreateByNormalAndOrigin(n, o):
        p = Plane()
        p.Normal, p.Origin = n, o
        return p


class Ref(object):
    def __init__(self, kind, owner, **more):
        self.kind, self.owner = kind, owner
        self.__dict__.update(more)

    def ConvertToStableRepresentation(self, doc):
        return "{}:{}".format(self.owner.UniqueId, self.kind)


class Reference(object):
    @staticmethod
    def ParseFromStableRepresentation(doc, text):
        need("built" not in BROKEN, "The stable representation is not valid")
        uid, fid, kind = text.split(":")
        need(kind == "SURFACE" and fid in "0123", "bad representation")
        line = [e for e in doc.els.values() if e.UniqueId == uid][0]
        return Ref("lineface", line, up=fid == "1")


# ---- parameters
class Named(object):
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


def names(cls, text):
    for n in text.split():
        setattr(cls, n, Named(cls.__name__ + "." + n))


class BuiltInParameter(object):
    pass


names(BuiltInParameter, "FAMILY_WORK_PLANE_BASED FAMILY_ALWAYS_VERTICAL IS_VISIBLE_PARAM MATERIAL_ID_PARAM "
      "EXTRUSION_START_PARAM EXTRUSION_END_PARAM CONNECTOR_DIAMETER CONNECTOR_RADIUS SYMBOL_NAME_PARAM ELEM_REFERENCE_NAME "
      "ELEM_IS_REFERENCE INSTANCE_FREE_HOST_OFFSET_PARAM")


class BuiltInCategory(object):
    OST_PlumbingFixtures = "Plumbing Fixtures"


class Category(object):
    @staticmethod
    def GetCategory(doc, c):
        return c


class SpecTypeId(object):
    class Boolean(object):
        YesNo = "yesno"

    class Reference(object):
        Material = "material"
    Length, Angle = "length", "angle"


class GroupTypeId(object):
    pass


names(GroupTypeId, "Visibility Materials Geometry Constraints Data")


class EParam(object):
    """A parameter of an element inside a family."""
    def __init__(self, el, key, spec):
        self.el, self.key, self.spec = el, key, spec

    def Set(self, v):
        self.el.doc.edit()
        self.el.own[self.key] = v

    def AsString(self):
        return self.el.own[self.key]


IS_REFERENCE = {0: "Left", 1: "Center (Left/Right)", 2: "Right", 3: "Front", 4: "Center (Front/Back)", 5: "Back",
                6: "Bottom", 7: "Center (Elevation)", 8: "Top", 12: "Not a Reference", 13: "Strong Reference",
                14: "Weak Reference"}


LINE_REFERENCE = {0: "Strong Reference", 1: "Weak Reference", 2: "Not a Reference"}      # Weak = 1 in Revit 2024


class RefParam(object):
    """The Is Reference setting of a plane or reference line."""
    def __init__(self, el):
        self.el, self.texts = el, el.ref_texts

    def AsInteger(self):
        return self.el.refkind

    def AsValueString(self):
        return None if "blanktext" in BROKEN else self.texts[self.el.refkind]

    def Set(self, n):
        self.el.doc.edit()
        need(n in self.texts, "The value is out of range")
        need(n > 8 or self.texts is LINE_REFERENCE or not [
            p for p in self.el.doc.of(ReferencePlane) if p is not self.el and p.refkind == n], "only one plane can have this name")
        need("isref" not in BROKEN or n == self.el.refkind, "The parameter is read-only")
        need("originref" not in BROKEN or not self.el.origin, "The parameter is read-only")
        self.el.refkind = n


class FamilyParameter(object):
    def __init__(self, name, spec, inst):
        self.name, self.spec, self.inst, self.formula, self.tip = name, spec, inst, None, None

    @property
    def Definition(self):
        return type("Definition", (), {"Name": self.name})

    @property
    def IsDeterminedByFormula(self):
        return self.formula is not None


class FamilyType(object):
    def __init__(self, fm, name):
        self.fm, self.Name, self.vals = fm, name, {}

    def AsInteger(self, p):
        return int(self.fm.doc.values()[p.name])

    def AsDouble(self, p):
        return float(self.fm.doc.values()[p.name])


class FamilyManager(object):
    def __init__(self, doc):
        self.doc, self.params, self.Types, self._cur, self.order = doc, {}, [], None, None

    @property
    def CurrentType(self):
        return self._cur

    @CurrentType.setter
    def CurrentType(self, t):
        self.doc.edit()
        # instance values stay with each type in Revit; keep the simple rule: every type has its own values
        self._cur = t

    @property
    def Parameters(self):
        return list(self.params.values())

    def SetDescription(self, p, text):
        self.doc.edit()
        need("tips" not in BROKEN, "The description cannot be set")
        p.tip = text

    def NewType(self, name):
        self.doc.edit()
        need(name not in [t.Name for t in self.Types], "type name in use")
        t = FamilyType(self, name)
        if self._cur:
            t.vals.update(self._cur.vals)
        self.Types.append(t)
        self._cur = t
        return t

    def RenameCurrentType(self, name):
        self.doc.edit()
        need(name not in [t.Name for t in self.Types], "type name in use")
        self._cur.Name = name

    def AddParameter(self, name, group, spec, inst):
        self.doc.edit()
        need(isinstance(group, Named) and not isinstance(spec, Named), "group and spec are swapped")
        need(name not in self.params, "parameter name in use")
        p = self.params[name] = FamilyParameter(name, spec, inst)
        self.order = None
        for t in self.Types:
            t.vals[name] = 0.0 if spec in ("length", "angle") else 0
        return p

    def get_Parameter(self, name):
        return self.params.get(name)

    def Set(self, p, v):
        self.doc.edit()
        need(self._cur is not None, "there is no current type")
        need(p.formula is None, "the parameter is determined by a formula")
        want = {"length": float, "angle": float, "yesno": int, "material": ElementId}[p.spec]
        need(type(v) is want, "{} needs {}, got {}".format(p.name, want, type(v)))
        need(p.spec != "length" or v > 0 or not [
            e for e in self.doc.els.values() for d in getattr(e, "dims", {}).values() if d[2] == p.name],
            "a labeled distance has to stay above 0")
        need("handlejam" not in BROKEN or self.doc.closed or p.name != "Escutcheon Handle" or abs(v - 0.25) < 0.01 or not [
            e for e in self.doc.of(ModelCurve) if e.dims and self._cur.Name.startswith("1-1/2")], "Constraints are not satisfied")
        need("drainjam" not in BROKEN or p.name != "Trap Swing" or abs(v) < 2 or not self._cur.Name.startswith("1-1/2") or not [
            e for e in self.doc.of(ModelCurve) for ps in e.ends.values() for q in ps
            if "Handle Near" in [d[2] for d in q.dims.values()]], "Constraints are not satisfied")
        self._cur.vals[p.name] = v

    def SetFormula(self, p, text):
        self.doc.edit()
        need("trig" not in BROKEN or "sin(" not in text and "cos(" not in text, "The formula is not valid")
        code, used = translate(text, self.params)
        for n in used:
            need(p.inst or not self.params[n].inst, "a type formula reads the instance parameter " + n)
            need(p.name != n and p.name not in deps(self.params, n), "circular formula")
        p.formula, p.code, p.used = text, compile(code, p.name, "eval"), used
        self.order = None
        self.doc.values()

    def AssociateElementParameterToFamilyParameter(self, ep, p):
        self.doc.edit()
        need("startparam" not in BROKEN or ep.key != "EXTRUSION_START_PARAM", "the start can't be associated")
        need(ep.spec == p.spec, "parameter types differ: {} / {}".format(ep.key, p.name))
        ep.el.driven[ep.key] = p.name


def deps(params, name):
    p = params[name]
    out = set()
    for n in (p.used if p.formula else ()):
        out |= set([n]) | deps(params, n)
    return out


def translate(text, params):
    used, spots = [], []
    for n in sorted(params, key=len, reverse=True):
        pat = r"(?<![A-Za-z]){}(?![A-Za-z])".format(re.escape(n))
        if re.search(pat, text):
            spots.append(n)
            used.append(n)
            text = re.sub(pat, "@{}@".format(len(spots) - 1), text)
    need("badrange" not in BROKEN or "atan" not in text, "The formula is not valid")
    for f in ("if", "or", "not", "and"):
        text = re.sub(r"\b{}\(".format(f), "f_{}(".format(f), text)
    need(not re.search(r"[A-Za-z ]*[A-Z][a-z]+", text), "unknown name in formula: " + text)
    return re.sub(r"@(\d+)@", lambda m: "v[{!r}]".format(spots[int(m.group(1))]), text), used


FUNCS = {"f_if": lambda a, b, c: b if a else c, "f_or": lambda *a: int(any(a)), "f_not": lambda a: int(not a),
         "f_and": lambda *a: int(all(a)), "cos": math.cos, "sin": math.sin, "atan": math.atan, "sqrt": math.sqrt}


# ---- elements
class ElementId(object):
    def __init__(self, n):
        self.Value = n


DEAD = "The referenced object is not valid, possibly because it has been deleted from the database"


class Element(object):
    """Like Revit's: unusable once its document closes, or it is deleted, or its creation is undone."""
    _next = [100]

    def __getattribute__(self, name):
        get = object.__getattribute__
        if name[0] != "_" and name not in ("alive", "doc"):
            need(get(self, "alive") and not get(self, "doc").closed, DEAD)
        return get(self, name)
    alive = True

    def __init__(self, doc):
        doc.edit()
        Element._next[0] += 1
        self.doc = doc
        self.Id, self.own, self.driven = ElementId(Element._next[0]), {}, {}
        self.UniqueId = "uid{}".format(Element._next[0])
        doc.els[self.Id.Value] = self

    def read(self, key, vals, default=None):
        return vals[self.driven[key]] if key in self.driven else self.own.get(key, default)

    def get_Parameter(self, bip):
        key = bip.name.split(".")[1]
        spec = {"IS_VISIBLE_PARAM": "yesno", "MATERIAL_ID_PARAM": "material", "SYMBOL_NAME_PARAM": "text"}.get(
            key, "length")
        return EParam(self, key, spec) if key in self.has else None

    has = ()


class ReferencePlane(Element):
    def __init__(self, doc, normal, origin):
        Element.__init__(self, doc)
        self.Normal, self.o, self.dims = normal, origin, {}
        self.refkind, self.origin, self.label = 14, False, None

    Pinned, ref_texts, born = False, IS_REFERENCE, -1

    @property
    def Name(self):
        return self.label

    @Name.setter
    def Name(self, v):
        self.doc.edit()
        need(v not in [p.label for p in self.doc.of(ReferencePlane)], "The name is in use")
        self.label = v

    def get_Parameter(self, bip):
        return RefParam(self) if "ELEM_REFERENCE_NAME" in bip.name else None

    def GetPlane(self):
        return Plane.CreateByNormalAndOrigin(self.Normal, self.now())

    def GetReference(self):
        return Ref("plane", self)

    def at(self, vals):
        return moved(self.o, self.dims, vals)

    def now(self):
        return self.at(self.doc.values())


def moved(o, dims, vals):
    p = {"X": o.X, "Y": o.Y, "Z": o.Z}
    for axis, (base, sign, name) in dims.items():
        p[axis] = getattr(base.at(vals), axis) + sign * vals[name]
    return XYZ(p["X"], p["Y"], p["Z"])


def across(normal):
    """The axis a plane or a distance runs along."""
    return "X" if abs(normal.X) > 0.5 else "Y" if abs(normal.Y) > 0.5 else "Z"


class ViewType(object):
    FloorPlan, Elevation = "FloorPlan", "Elevation"


class View(Element):
    IsTemplate, ViewType, ViewDirection = False, "FloorPlan", XYZ.BasisZ


class ViewPlan(View):
    pass


class ViewSection(View):
    ViewType = "Elevation"

    def __init__(self, doc, direction):
        View.__init__(self, doc)
        self.ViewDirection = direction


class Level(Element):
    Elevation = 0.0

    def GetPlaneReference(self):
        return Ref("level", self)


class SketchPlane(Element):
    @staticmethod
    def Create(doc, plane):
        s = SketchPlane(doc)
        s.plane = plane
        if isinstance(plane, ElementId):
            need("levelsketch" not in BROKEN, "no sketch plane on this level")
            s.plane = Plane.CreateByNormalAndOrigin(XYZ.BasisZ, XYZ.Zero)
            on = doc.els[plane.Value]
            if isinstance(on, ReferencePlane):
                need("planesketch" not in BROKEN, "no sketch plane on this plane")
                s.plane, s.on = on.GetPlane(), on
        if isinstance(plane, Ref):
            need(plane.kind == "lineface" and "linesketch" not in BROKEN, "The reference is not a planar face")
        return s

    def GetPlane(self):
        if isinstance(self.plane, Ref):
            return Plane.CreateByNormalAndOrigin(XYZ.BasisZ * (1 if self.plane.up else -1), XYZ.Zero)
        return self.plane

    on = None

    def GetPlaneReference(self):
        if self.on is not None:
            return Ref("plane", self.on, sketched=True)
        if not isinstance(self.plane, Ref):
            return Ref("level", self, sketched=True)
        return Ref("lineface", self.plane.owner, up=self.plane.up, sketched=True)


class Color(object):
    def __init__(self, r, g, b):
        pass


class Material(Element):
    @staticmethod
    def Create(doc, name):
        return Material(doc).Id


class Leftover(Element):
    """What a template brings along that nothing uses. inside: what is only used by this one."""
    inside = None


class Face(object):
    pass


class Edge(object):
    """A round edge. Its center is the face's center; the face's own Origin is off it, as Revit may do."""
    def __init__(self, face):
        self.face = face

    def AsCurve(self):
        a = Arc()
        a.Center = self.face.true_center
        return a

    @property
    def Reference(self):
        ref = self.face.Reference
        need(ref is not None and "edgerefs" not in BROKEN, "no reference")
        return Ref("arc", ref.owner, full=getattr(ref.owner.profile[0][0], "full", False))


class PlanarFace(Face):
    """Geometry read before a change to the document can't be used after it."""
    def __getattribute__(self, name):
        get = object.__getattribute__
        if name[0] != "_" and name != "ref":
            doc, stamp = get(self, "_from")
            need(not doc.closed and doc.stamp == stamp, "stale geometry")
        return get(self, name)

    def __init__(self, origin, normal, ref, fid=0, area=0.0, doc=None):
        self._from = (doc, doc.stamp)
        self.Area = area
        self.true_center, self.Origin = origin, origin + XYZ(0.01, 0.01, 0.01)
        self.FaceNormal, self.Reference, self.Id = normal, ref, fid
        self.EdgeLoops = [[Edge(self)], [Edge(self)]]


class Solid(object):
    def __init__(self, faces):
        self.Faces = faces


class GeometryInstance(object):
    def __init__(self, inst):
        self.inst, self.Transform = inst, inst.GetTransform()

    def GetSymbolGeometry(self):
        return self.inst.sub.geometry(self.inst.params(), (self.inst,), Transform.Identity, "symbolfaces" in BROKEN)

    def GetInstanceGeometry(self):
        return self.inst.sub.geometry(self.inst.params(), (self.inst,), self.Transform, True, flat=True)


class Options(object):
    View = None
    ComputeReferences = IncludeNonVisibleObjects = False


class Form(Element):
    has = ("IS_VISIBLE_PARAM", "MATERIAL_ID_PARAM")

    def faces(self, vals):
        """(center, normal) of the flat faces."""
        return []

    def area(self, i, vals):
        return 0.0

    def get_Geometry(self, opts):
        need(opts.ComputeReferences, "references were not asked for")
        return [Solid([PlanarFace(o, n, Ref("face", self, path=(), index=i), area=self.area(i, self.doc.values()), doc=self.doc)
                       for i, (o, n) in enumerate(self.faces(self.doc.values()))])]


class Sketch(object):
    def __init__(self, form):
        self.form = form

    @property
    def Profile(self):
        for lp in self.form.profile:
            for c in lp:
                c.Reference = None if "sketchrefs" in BROKEN else Ref("arc", self.form, full=getattr(c, "full", False))
        return self.form.profile


class Extrusion(Form):
    """Round or straight sided. A single loop of four lines also shows its side faces, which can be aligned to planes."""
    has = Form.has + ("EXTRUSION_START_PARAM", "EXTRUSION_END_PARAM")
    size = None              # (parameter, 1 for a radius or 2 for a diameter)

    def __init__(self, doc):
        Form.__init__(self, doc)
        self.sides = {}      # side number: the plane it is locked to

    @property
    def Sketch(self):
        return Sketch(self)

    def points(self, vals):
        """The corners, with the sides that are locked to planes where those are now."""
        pts = [XYZ(c.a.X, c.a.Y, c.a.Z) for c in self.profile[0]]
        for i, plane in self.sides.items():
            axis = across(plane.Normal)
            for q in (pts[i], pts[(i + 1) % len(pts)]):
                setattr(q, axis, getattr(plane.at(vals), axis))
        return pts

    def boxed(self):
        return len(self.profile) == 1 and len(self.profile[0]) == 4 and not [c for c in self.profile[0] if isinstance(c, Arc)]

    def span(self, vals):
        start = self.read("EXTRUSION_START_PARAM", vals, 0.0) if "stuckring" not in BROKEN else 0.0
        end = self.read("EXTRUSION_END_PARAM", vals)
        if "stuckring" in BROKEN and "EXTRUSION_START_PARAM" in self.driven:
            end = self.own["EXTRUSION_END_PARAM"]
        need(end - start > MIN_CURVE, "the extrusion has no thickness")
        return start, end

    def area(self, i, vals):
        if self.boxed():
            start, end = self.span(vals)
            p = self.points(vals)
            if i > 1:
                return (p[i - 2] - p[(i - 1) % 4]).GetLength() * (end - start)
            return (p[1] - p[0]).CrossProduct(p[3] - p[0]).GetLength()
        loops = [[c.radius for c in lp if isinstance(c, Arc)] for lp in self.profile]
        if self.size:
            return math.pi * (vals[self.size[0]] / self.size[1]) ** 2
        return math.pi * (loops[0][0] ** 2 - (loops[1][0] ** 2 if len(loops) > 1 else 0)) if loops[0] else 0.0

    def faces(self, vals):
        start, end = self.span(vals)
        n, c = self.plane.Normal, self.center
        if not self.boxed():
            if self.size and "loosecircle" in BROKEN:          # the circle grows from its edge, not from its center
                arc = self.profile[0][0]
                c = c + (arc.a - c) * (1 - vals[self.size[0]] / self.size[1] / arc.radius)
            return [(c + n * start, n * -1), (c + n * end, n)]
        p = self.points(vals)
        c = (p[0] + p[2]) * 0.5
        out = [(c + n * start, n * -1), (c + n * end, n)]
        for i in range(4):
            mid = (p[i] + p[(i + 1) % 4]) * 0.5
            need((p[(i + 1) % 4] - p[i]).GetLength() > MIN_CURVE, "a side has no length")
            d = mid - c
            out.append((mid + n * ((start + end) / 2), d * (1 / d.GetLength())))
        return out


class Revolution(Form):
    def area(self, i, vals):
        return self.areas[i]

    def faces(self, vals):
        d = (self.axis.b - self.axis.a) * (1 / (self.axis.b - self.axis.a).GetLength())
        out = []
        pts = [c.a for c in self.loop]
        area, self.areas = 0, []
        flat = [((p - self.axis.a).DotProduct(d), ((p - self.axis.a) - d * (p - self.axis.a).DotProduct(d)).GetLength())
                for p in pts]
        for i, (h, r) in enumerate(flat):
            h2, r2 = flat[(i + 1) % len(flat)]
            area += r * h2 - r2 * h
        for i, (h, r) in enumerate(flat):
            h2, r2 = flat[(i + 1) % len(flat)]
            if abs(h - h2) < EPS:
                sign = 1 if (r2 - r) * area < 0 else -1
                out.append((self.axis.a + d * h, d * sign))
                self.areas.append(abs(math.pi * (r2 ** 2 - r ** 2)))
        return out


class Sweep(Form):
    pass


class ModelCurve(Element):
    def __init__(self, doc, curve):
        Element.__init__(self, doc)
        self.curve, self.is_ref, self.label = curve, False, None
        self.dims, self.refkind, self.origin, self.ends = {}, 1, False, {}
        self.start, self.auto = curve.a, {}
        self.level = abs(curve.a.Y - curve.b.Y) < EPS and abs(curve.a.Z - curve.b.Z) < EPS      # drawn along X

    ref_texts, tied = LINE_REFERENCE, None

    def get_Parameter(self, bip):
        return RefParam(self) if self.is_ref and "ELEM_IS_REFERENCE" in bip.name and "nolineref" not in BROKEN else None

    def ChangeToReferenceLine(self):
        self.doc.edit()
        self.is_ref = True

    @property
    def GeometryCurve(self):
        self.curve.owner = self
        self.curve.Reference = Ref("line", self)
        return self.curve

    def angle(self, vals):
        d = self.curve.b - self.curve.a
        return vals[self.label] if self.label else math.atan2(d.Y, d.X)

    def get_Geometry(self, opts):
        need(self.is_ref, "not a reference line")
        ref = (lambda up: None) if "faces" in BROKEN else (lambda up: Ref("lineface", self, up=up))
        if "nosolid" in BROKEN or "viewonly" in BROKEN and not opts.View:
            return []

        def face(n, fid, up):
            return PlanarFace(XYZ.Zero, n, ref(up), fid, doc=self.doc)
        faces = [face(XYZ.BasisZ * -1, 0, False), face(XYZ.BasisZ, 1, True), face(XYZ.BasisY, 2, True)]
        return [Solid(faces[:1] if "downonly" in BROKEN else faces)]


class Dimension(Element):
    def __init__(self, doc, kind, target, value):
        Element.__init__(self, doc)
        self.kind, self.target, self.value = kind, target, value

    def _label(self, p):
        self.doc.edit()
        need(p.spec == ("angle" if self.kind == "angle" else "length"), "wrong label type")
        need(abs(self.doc.values()[p.name] - self.value) < EPS, "Constraints are not satisfied")
        if self.kind == "angle":
            self.target.label = p.name
        else:
            self.target.dims[self.axis] = (self.base, self.sign, p.name)

    FamilyLabel = property(None, _label)


class RoundDimension(Element):
    def __init__(self, doc, form, share):
        Element.__init__(self, doc)
        self.form, self.share = form, share

    def _label(self, p):
        self.doc.edit()
        need(p.spec == "length", "wrong label type")
        need(abs(self.doc.values()[p.name] / self.share - self.form.profile[0][0].radius) < EPS, "Constraints are not satisfied")
        self.form.size = (p.name, self.share)

    FamilyLabel = property(None, _label)


class FamilyInstanceReferenceType(object):
    CenterFrontBack, CenterLeftRight = "CenterFrontBack", "CenterLeftRight"
    WeakReference, StrongReference = "Weak Reference", "Strong Reference"


class FamilyInstance(Element):
    has = ("INSTANCE_FREE_HOST_OFFSET_PARAM",)

    def __init__(self, doc, ref, loc, direction, sym):
        Element.__init__(self, doc)
        self.sym, self.sub, self.loc, self.dir = sym, sym.sub, loc, math.atan2(direction.Y, direction.X)
        self.ref, self.dims, self.plane, self.follow, self.pinned = ref, {}, None, None, False
        self.way = direction
        self.Host = None

    def LookupParameter(self, name):
        p = self.sub.fm.params.get(name)
        if p is None or not p.inst:
            return None
        return EParam(self, name, p.spec)

    CanFlipWorkPlane = True
    flipped = False
    plane_y = None
    label = None

    @property
    def IsWorkPlaneFlipped(self):
        return self.flipped

    @IsWorkPlaneFlipped.setter
    def IsWorkPlaneFlipped(self, v):
        self.doc.edit()
        need("flip" not in BROKEN, "Work plane cannot be flipped for this instance.")
        need("standflip" not in BROKEN or self.ref is None or self.ref.kind != "plane", "Work plane cannot be flipped for this instance.")
        self.flipped = v

    def GetReferenceName(self, ref):
        return ref.which.label if isinstance(ref.which, ReferencePlane) else ""

    def GetReferences(self, kind):
        if kind in ("Weak Reference", "Strong Reference"):
            got = [p for p in self.sub.of(ReferencePlane) + [c for c in self.sub.of(ModelCurve) if c.is_ref]
                   if p.ref_texts[p.refkind] == kind]
            return [Ref("inst", self, which=p) for p in got] if got and "unseen" not in BROKEN else None
        return [Ref("inst", self, which=kind)]

    def params(self, vals=None):
        """This instance's values for its own family's parameters."""
        vals = vals or self.doc.values()
        over = dict((n, self.read(n, vals)) for n, p in self.sub.fm.params.items()
                    if p.inst and not p.formula and self.read(n, vals) is not None)
        return self.sub.values(over, self.sym.type)

    def GetTransform(self, vals=None):
        vals = vals or self.doc.values()
        t = self._transform(vals)
        if self.plane_y is not None:
            t.Origin = XYZ(t.Origin.X, self.plane_y.at(vals).Y, t.Origin.Z)
        return t

    def _transform(self, vals):
        o, a = self.loc, self.dir
        if self.ref is not None and self.ref.kind == "plane":       # on a plane: goes along with it, X as placed, Z its normal
            on = self.ref.owner
            z = on.Normal * (-1 if self.flipped else 1)
            if "stucklevel" not in BROKEN or across(z) != "Z":
                o = o + z * (on.at(vals) - o).DotProduct(z)
            o = moved(o, self.dims if "stuckdim" not in BROKEN else {}, vals)
            if self.plane:
                o = XYZ(self.plane.at(vals).X, o.Y, o.Z)
            return Transform(o, self.way, z.CrossProduct(self.way), z)
        if self.ref is None or self.ref.kind == "level":
            need("offsetparam" not in BROKEN or "INSTANCE_FREE_HOST_OFFSET_PARAM" not in self.driven, "the offset is read-only")
            o = o + XYZ.BasisZ * self.read("INSTANCE_FREE_HOST_OFFSET_PARAM", vals, 0.0)
        if self.ref is not None and self.ref.kind == "lineface":
            a = self.ref.owner.angle(vals)
            if self.ref.up == self.flipped:
                t = turn(o, a)
                return Transform(o, t.BasisX, t.BasisY * -1, t.BasisZ * -1)
        if self.label:
            a = vals[self.label]
        if self.follow:
            a = self.follow.angle(vals)
            if "drift" in BROKEN and not self.pinned:
                o = XYZ(0.01 * a, 0, 0)
        if self.plane:
            o = self.plane.at(vals)
        o = moved(o, self.dims if "stuckdim" not in BROKEN else {}, vals)
        return turn(o, a)

    def get_Geometry(self, opts):
        need(opts.ComputeReferences, "references were not asked for")
        return [GeometryInstance(self)]

    @property
    def MEPModel(self):
        return self

    @property
    def ConnectorManager(self):
        return self

    @property
    def Connectors(self):
        vals, t = self.params(), self.GetTransform()
        out = []
        for c in self.sub.of(ConnectorElement):
            w = c.where(vals)
            out.append(PlacedConnector(t.OfPoint(w.Origin), Transform(XYZ.Zero, None, None, t.OfVector(w.BasisZ))))
        return out


class PlacedConnector(object):
    def __init__(self, o, cs):
        self.Origin, self.CoordinateSystem = o, cs


class Plumbing(object):
    class PipeSystemType(object):
        Sanitary = "Sanitary"


class ConnectorElement(Element):
    @property
    def has(self):
        return ("CONNECTOR_RADIUS",) if "diameter" in BROKEN else ("CONNECTOR_DIAMETER", "CONNECTOR_RADIUS")

    @staticmethod
    def CreatePipeConnector(doc, system, ref, edge=None):
        need(ref.kind == "face" and ref.good and "connectors" not in BROKEN, "The reference is not a planar face")
        need(edge is None or "edges" not in BROKEN, "The edge does not belong to the face")
        need(len(ref.path) < 2 or "deep" not in BROKEN, "The reference is not a planar face")
        c = ConnectorElement(doc)
        c.ref = ref
        return c

    def where(self, vals):
        t = Transform.Identity
        for inst in self.ref.path:
            t = t.Multiply(inst.GetTransform(vals))
            vals = inst.params(vals)
        need(self.ref.owner.read("IS_VISIBLE_PARAM", vals, 1), "the connector's face is hidden in this type")
        o, n = self.ref.owner.faces(vals)[self.ref.index]
        return Transform(t.OfPoint(o), None, None, t.OfVector(n))

    @property
    def CoordinateSystem(self):
        return self.where(self.doc.values())

    @property
    def Origin(self):
        return self.CoordinateSystem.Origin

    @property
    def Radius(self):
        v = self.doc.values()
        d = self.read("CONNECTOR_DIAMETER", v)
        return d / 2 if d else self.read("CONNECTOR_RADIUS", v, 0)


Ref.good, Ref.sketched = True, False


# ---- documents
class ProfilePlaneLocation(object):
    Start = "Start"


class FamilyPlacementType(object):
    OneLevelBased, WorkPlaneBased = "OneLevelBased", "WorkPlaneBased"


class ElementTransformUtils(object):
    @staticmethod
    def RotateElement(doc, eid, axis, angle):
        doc.edit()
        doc.els[eid.Value].dir += angle


class Structure(object):
    class StructuralType(object):
        NonStructural = 0


class UnitSystem(object):
    Imperial = 0


class Family(Element):
    has = ("FAMILY_WORK_PLANE_BASED", "FAMILY_ALWAYS_VERTICAL")
    FamilyCategory = "Generic Models"

    @property
    def FamilyPlacementType(self):
        return "WorkPlaneBased" if self.own.get("FAMILY_WORK_PLANE_BASED") else "OneLevelBased"

    def GetFamilySymbolIds(self):
        return self.symbols


class TypeParam(object):
    """A type parameter of a family loaded in another document."""
    def __init__(self, sym, p):
        self.sym, self.p = sym, p

    def Set(self, v):
        self.sym.doc.edit()
        need(self.p.formula is None, "The parameter is read-only.")
        self.sym.type.vals[self.p.name] = v


class FamilySymbol(Element):
    has = ("SYMBOL_NAME_PARAM",)
    IsActive = False

    def Duplicate(self, name):
        s = FamilySymbol(self.doc)
        s.sub, s.wpb, s.own["SYMBOL_NAME_PARAM"] = self.sub, self.wpb, name
        s.type = FamilyType(self.sub.fm, name)
        s.type.vals.update(self.type.vals)
        return s

    def LookupParameter(self, name):
        p = self.sub.fm.params.get(name)
        return TypeParam(self, p) if p is not None and not p.inst else None

    def Activate(self):
        self.doc.edit()
        self.IsActive = True


class SaveAsOptions(object):
    OverwriteExistingFile = False


class Create(object):
    """Stands for doc.FamilyCreate, doc.Create and app.Create."""
    def __init__(self, doc=None):
        self.doc = doc

    def NewCurveLoopsProfile(self, arrs):
        check_loops(arrs, Plane.CreateByNormalAndOrigin(XYZ.BasisZ, XYZ.Zero))
        return arrs

    def NewExtrusion(self, solid, profile, sk, end):
        check_loops(profile, sk.plane)
        need(end > 0, "no thickness")
        f = Extrusion(self.doc)
        f.plane, f.profile, f.own["EXTRUSION_END_PARAM"], f.own["EXTRUSION_START_PARAM"] = sk.plane, profile, end, 0.0
        pts = [c.center if getattr(c, "full", False) else c.a for c in profile[0]]
        f.center = XYZ(sum(p.X for p in pts) / len(pts), sum(p.Y for p in pts) / len(pts),
                       sum(p.Z for p in pts) / len(pts))
        return f

    def NewRevolution(self, solid, profile, sk, axis, a0, a1):
        check_loops(profile, sk.plane)
        need(a1 - a0 > 0, "empty revolution")
        f = Revolution(self.doc)
        f.loop, f.axis = profile[0], axis
        return f

    def NewSweep(self, solid, path, sk, profile, index, where):
        for i, c in enumerate(path):
            need(i == 0 or near(path[i - 1].b, c.a), "the path is broken")
            for p in c.pts:
                need(abs((p - sk.plane.Origin).DotProduct(sk.plane.Normal)) < EPS, "the path is off its plane")
            if isinstance(c, Arc):
                need(c.radius > abs(profile[0][0].radius), "the tube is wider than its bend")
        f = Sweep(self.doc)
        f.path = path
        return f

    def NewModelCurve(self, curve, sk):
        """Revit quietly ties a new line to what it is drawn on: a plane first, else a nested part (run 4, 1.3)."""
        c = ModelCurve(self.doc, curve)
        if abs(curve.a.X - curve.b.X) < EPS:
            on = [p for p in self.doc.of(ReferencePlane) if abs(p.Normal.X) > 0.5 and abs(p.now().X - curve.a.X) < 1e-5]
            on = on or [i for i in self.doc.of(FamilyInstance) if abs(i.GetTransform().Origin.X - curve.a.X) < 1e-5]
            c.tied = on[0] if on else None
            # an end nothing holds keeps its distance to the nearest plane, also when that plane moves (run 6, 1.4)
            for i, end in enumerate((curve.a, curve.b)):
                planes = sorted((abs(end.Y - p.now().Y), p.Id.Value, p) for p in self.doc.of(ReferencePlane)
                                if abs(p.Normal.Y) > 0.5)
                if planes:
                    c.auto[i] = (planes[0][2], end.Y - planes[0][2].now().Y)
        if c.level:
            on = [p for p in self.doc.of(ReferencePlane) if abs(p.Normal.Z) > 0.5 and abs(p.now().Z - curve.a.Z) < 1e-5]
            c.tied = on[0] if on else None
            for i, end in enumerate((curve.a, curve.b)):
                planes = sorted((abs(end.X - p.now().X), p.Id.Value, p) for p in self.doc.of(ReferencePlane)
                                if abs(p.Normal.X) > 0.5)
                c.auto[i] = (planes[0][2], end.X - planes[0][2].now().X)
        return c

    def NewReferencePlane(self, a, b, cut, view):
        need("rimplane" not in BROKEN or a.X == b.X or min(abs(a.Y * 12 - y) for y in (0.9, 2.1)) > EPS, "no plane")
        n = (b - a).CrossProduct(cut) * (-1 if "minusnormal" in BROKEN else 1)
        need(n.GetLength() > EPS, "the input geometry is not correct to lay out the reference plane")
        n = n * (1 / n.GetLength())
        axis = across(n)
        need(near(n * (1 if getattr(n, axis) > 0 else -1), getattr(XYZ, "Basis" + axis)), "a slanted plane")
        p = ReferencePlane(self.doc, n, XYZ(*[getattr(a, k) if k == axis else 0 for k in "XYZ"]))
        p.born = self.doc.regens
        return p

    def NewAngularDimension(self, view, arc, r1, r2):
        need("angular" not in BROKEN, "Failed to create the dimension")
        need(r1.kind == "plane" and (r2.kind == "line" or r2.kind == "inst" and "partangle" not in BROKEN),
             "invalid reference")
        a = r2.owner.angle(self.doc.values()) if r2.kind == "line" else r2.owner.dir
        need(near(arc.center, XYZ.Zero) and near(arc.b, XYZ(math.cos(a), math.sin(a)) * arc.radius)
             and abs(arc.a.Y) < EPS, "the arc doesn't span the references")
        return Dimension(self.doc, "angle", r2.owner, a)

    def _round(self, view, ref, spot, share):
        need(ref is not None and ref.kind == "arc" and ref.full, "One of the conditions for the inputs was not satisfied")
        arc = ref.owner.profile[0][0]
        need(abs(abs(view.ViewDirection.DotProduct(ref.owner.plane.Normal)) - 1) < EPS, "the view can't show this circle")
        need(abs((spot - arc.center).GetLength() - arc.radius) < EPS, "the point is not on the circle")
        return RoundDimension(self.doc, ref.owner, share)

    def NewRadialDimension(self, view, ref, spot):
        need("radial" not in BROKEN, "One of the conditions for the inputs was not satisfied")
        return self._round(view, ref, spot, 1)

    def NewDiameterDimension(self, view, ref, spot):
        need("diametric" not in BROKEN, "One of the conditions for the inputs was not satisfied")
        return self._round(view, ref, spot, 2)

    def NewLinearDimension(self, view, line, refs):
        need("lineardim" not in BROKEN or refs[1].kind == "plane", "invalid reference")
        need(refs[0].kind == "plane" and refs[1].kind in ("inst", "plane", "line"), "invalid reference")
        # a plane has no usable reference until the document regenerates (run 4, 1.3)
        need(not [r for r in refs if r.kind == "plane" and r.owner.born == self.doc.regens],
             "One of the conditions for the inputs was not satisfied")
        need(refs[1].kind != "plane" or "planedim" not in BROKEN, "invalid reference")
        need(refs[1].kind != "line" or "linehandle" not in BROKEN, "invalid reference")
        a, b = refs[0].owner, refs[1].owner
        axis = across(a.Normal)
        need(axis != "Y" or refs[1].kind != "inst" or "ydim" not in BROKEN, "invalid reference")
        need(axis == "Z" and "zdim" not in BROKEN or abs(view.ViewDirection.Z) > 0.5, "the view can't show this distance")
        need(axis != "Z" or abs(view.ViewDirection.Z) < 0.5, "the view can't show this distance")
        need(abs(getattr(line.b - line.a, axis)) > EPS and (line.b - line.a).GetLength() - abs(getattr(line.b - line.a, axis)) < EPS,
             "the dimension line doesn't run across the references")
        need(refs[1].kind != "inst" or refs[1].which == {"X": "CenterLeftRight", "Y": "CenterFrontBack"}.get(axis),
             "the references are not parallel")
        base = getattr(a.now(), axis)
        span = getattr({"inst": lambda: b.loc, "plane": lambda: b.o, "line": lambda: b.start}[refs[1].kind](), axis) - base
        need(abs(span) > MIN_CURVE, "no distance to dimension")
        d = Dimension(self.doc, "length", b, abs(span))
        d.axis, d.base, d.sign = axis, a, 1 if span > 0 else -1
        return d

    def NewAlignment(self, view, a, b):
        self.doc.edit()
        need("align" not in BROKEN, "The references are not geometrically aligned")
        if b.kind == "end":
            a, b = b, a
        if a.kind == "line" and b.kind == "inst":
            b.owner.follow = a.owner
        elif a.kind == "end" and b.kind == "plane":
            need("endlock" not in BROKEN or not b.owner.dims, "The references are not geometrically aligned")
            at, on = a.owner.GeometryCurve.GetEndPoint(a.index), b.owner.now()
            need(abs((at - on).DotProduct(b.owner.Normal)) < 1e-5, "The references are not geometrically aligned")
            a.owner.ends[a.index] = a.owner.ends.get(a.index, ()) + (b.owner,)
        elif a.kind == "end" and b.kind == "inst":
            b.owner.pinned = True
        elif a.kind == "plane" and b.kind == "face":
            need("facealign" not in BROKEN, "The references are not geometrically aligned")
            need(b.owner.boxed() and b.index > 1 and not b.path, "The references are not geometrically aligned")
            o, n = b.owner.faces(self.doc.values())[b.index]
            need(abs(abs(n.DotProduct(a.owner.Normal)) - 1) < EPS and abs((o - a.owner.now()).DotProduct(n)) < 1e-5,
                 "The references are not geometrically aligned")
            need(abs(view.ViewDirection.DotProduct(n)) < EPS, "the view can't show this side")
            b.owner.sides[b.index - 2] = a.owner
        elif a.kind == "plane" and b.kind == "inst" and b.which == "CenterFrontBack":
            need("ydim" not in BROKEN and abs(b.owner.loc.Y - a.owner.o.Y) < EPS, "not aligned")
            b.owner.plane_y = a.owner
        elif a.kind == "plane" and b.kind == "inst" and b.which == "CenterLeftRight":
            need(abs(b.owner.loc.X - a.owner.o.X) < EPS, "not aligned")
            b.owner.plane = a.owner

    def NewFamilyInstance(self, *a):
        if len(a) == 4 and isinstance(a[0], Ref):
            ref, loc, direction, sym = a
            need(sym.wpb, "the family is not work plane based")
            if ref.kind == "plane":
                need("planehost" not in BROKEN or ref.sketched, "The reference is not a face")
                n = ref.owner.Normal
                need(ref.owner.born != self.doc.regens, "the plane has no geometry yet")
                need(abs(n.DotProduct(direction)) < EPS, "the direction is not on the plane")
            need("facehost" not in BROKEN or ref.kind != "lineface" or ref.sketched, "can't get the face")
            need("levelhost" not in BROKEN or ref.kind != "level", "The reference is not a face")
        elif len(a) == 3:
            loc, sym, _ = a
            ref, direction = None, XYZ.BasisX
            need("point" not in BROKEN, "can't place at a point")
        else:
            loc, sym, _, _ = a
            ref, direction = None, XYZ.BasisX
            need(not sym.wpb, "the family is work plane based")
        need(sym.IsActive, "the symbol is not active")
        return FamilyInstance(self.doc, ref, loc, direction, sym)


class Document(object):
    def __init__(self, app, family, title):
        self.Application, self.family, self.els, self.open, self.PathName = app, family, {}, None, ""
        self.Title, self.closed, self.busy, self.stamp = title, False, True, 0
        self.FamilyCreate = self.Create = Create(self)
        self.fm = self.FamilyManager = FamilyManager(self)
        lv = Level(self)
        ViewPlan(self)
        if family:
            self.OwnerFamily = Family(self)
            if "noelevation" not in BROKEN:
                for way in (XYZ.BasisX, XYZ.BasisY * -1):
                    ViewSection(self, way)
            for n in (XYZ.BasisX, XYZ.BasisY):
                rp = ReferencePlane(self, n * (-1 if "backplanes" in BROKEN else 1), XYZ.Zero)
                rp.refkind, rp.origin = (1 if n.X else 4), True
            for _ in range(3):
                outer, inner = Leftover(self), Leftover(self)
                outer.inside = inner
        self.level, self.busy = lv, False

    def __eq__(self, other):         # Revit's Document.Equals throws once the document is closed (run 1, 2026-12-22)
        need(not (self.closed or getattr(other, "closed", False)), "The referenced object is not valid")
        return self is other

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return id(self)

    @property
    def IsFamilyDocument(self):
        return self.family

    @property
    def GetUnusedElements(self):
        if "nopurge" in BROKEN:
            raise AttributeError("GetUnusedElements")        # before Revit 2024
        return self._unused

    def _unused(self, categories):
        need("purgejam" not in BROKEN, "can't look for unused elements")
        need(not categories, "all categories: an empty set")
        self.looks += 1
        left = self.of(Leftover)
        out = [e for e in left if e.Id.Value not in [x.inside.Id.Value for x in left if x.inside]]
        return [e.Id for e in out + (self.of(Material) if "loosechrome" in BROKEN else [])]

    def edit(self):
        FAULT["n"] += 1
        need(FAULT["n"] != FAULT["at"], "injected fault")
        need(self.busy or self.open, "Modifying the document needs an open transaction")
        need(not self.closed, "the document is closed")

    def of(self, cls):
        return [e for _, e in sorted(self.els.items()) if isinstance(e, cls)]

    def GetElement(self, eid):
        return self.els.get(eid.Value)

    def Delete(self, eid):
        self.edit()
        if not hasattr(eid, "Value"):        # a list of ids
            for i in eid:
                if i.Value in self.els:
                    self.Delete(i)
            return
        need("secondpass" not in BROKEN or not isinstance(self.els[eid.Value], Leftover) or not self.els[eid.Value].inside
             or self.looks > 2, "ElementId cannot be deleted")
        need("keepplanes" not in BROKEN or not isinstance(self.els[eid.Value], ReferencePlane), "can't be deleted")
        if "stubborn" in BROKEN and isinstance(self.els[eid.Value], Leftover) and not self.els[eid.Value].inside:
            FAILURES.append(Message(u"can't be deleted", FailureSeverity.Error))
        gone = self.els.pop(eid.Value)
        if isinstance(gone, ReferencePlane):
            for f in self.of(Extrusion):
                f.sides = dict((i, p) for i, p in f.sides.items() if p is not gone)
        for e in self.els.values():          # the distances measured from it, and what was locked to it, go too
            for axis in [k for k, d in getattr(e, "dims", {}).items() if d[0] is gone]:
                del e.dims[axis]
            for i, planes in list(getattr(e, "ends", {}).items()):
                e.ends[i] = tuple(p for p in planes if p is not gone)
        gone.alive = False

    regens = looks = 0

    def Regenerate(self):
        self.edit()
        self.regens += 1

    def torn(self):
        """Lines pulled off what Revit tied them to."""
        out = []
        for c in self.of(ModelCurve):
            t = c.tied
            if t is not None and t.Id.Value in self.els and c.level:
                if abs(c.GeometryCurve.GetEndPoint(0).Z - t.now().Z) > 1e-5:
                    out.append(c)
            elif t is not None and t.Id.Value in self.els:
                x = t.now().X if isinstance(t, ReferencePlane) else t.GetTransform().Origin.X
                if abs(c.GeometryCurve.GetEndPoint(0).X - x) > 1e-5:
                    out.append(c)
        return out

    def values(self, over=None, ftype=None):
        t = ftype or self.fm._cur
        v = dict(t.vals) if t else {}
        v.update(over or {})
        if self.fm.order is None:           # the order only changes with the parameters and formulas
            left, self.fm.order = [p for p in self.fm.params.values() if p.formula], []
            while left:
                names_left = [x.name for x in left]
                ready = [p for p in left if not [q for q in p.used if q in names_left]]
                self.fm.order += [(p.name, p.code) for p in ready]
                left = [p for p in left if p not in ready]
        space = dict(FUNCS, v=v)
        for name, code in self.fm.order:
            v[name] = eval(code, space)
        return v

    def geometry(self, vals, path, t, bad_refs, flat=False):
        """Solids of this family as seen from an instance: hidden sizes left out."""
        out = []
        for f in self.of(Form):
            if not f.read("IS_VISIBLE_PARAM", vals, 1) and "hiddenseen" not in BROKEN:
                continue
            faces = []
            for i, (o, n) in enumerate(f.faces(vals)):
                r = Ref("face", f, path=path, index=i)
                r.good = not (bad_refs and not flat)
                if "norefs" in BROKEN and len(path) > 1:
                    r = None
                faces.append(PlanarFace(t.OfPoint(o), t.OfVector(n), r, area=f.area(i, vals), doc=path[0].doc))
            out.append(Solid(faces))
        for i in self.of(FamilyInstance):
            it = i.GetTransform(vals)
            if flat:
                out += i.sub.geometry(i.params(vals), path + (i,), t.Multiply(it), bad_refs, True)
            else:
                out.append(NestedGeometry(i, vals, path, it, bad_refs))
        return out

    def LoadFamily(self, target):
        need(not target.open and not self.open, "can't load a family inside a transaction")
        target.busy = True
        fam = Family(target)
        fam.own.update(self.OwnerFamily.own)
        fam.symbols = []
        for ft in self.fm.Types:
            s = FamilySymbol(target)
            s.sub, s.type, s.own["SYMBOL_NAME_PARAM"] = self, ft, ft.Name
            s.wpb = bool(self.OwnerFamily.own.get("FAMILY_WORK_PLANE_BASED"))
            fam.symbols.append(s.Id)
        target.busy = False
        return fam

    def SaveAs(self, path, opts):
        need(not self.open, "can't save inside a transaction")
        need(opts.OverwriteExistingFile, "the file exists")
        with open(path, "w") as f:
            f.write("fake family")
        self.PathName = path

    def Close(self, save):
        need(not self.open, "open transaction")
        self.closed = True
        return True


class NestedGeometry(GeometryInstance):
    def __init__(self, inst, vals, path, t, bad):
        self.args, self.Transform = (inst, vals, path, bad), t

    def GetSymbolGeometry(self):
        inst, vals, path, bad = self.args
        return inst.sub.geometry(inst.params(vals), path + (inst,), Transform.Identity, bad)


class FilteredElementCollector(object):
    def __init__(self, doc):
        self.doc = doc

    def OfClass(self, cls):
        return self.doc.of(cls)


# ---- transactions
class TransactionStatus(object):
    Committed, RolledBack = "Committed", "RolledBack"


class FailureSeverity(object):
    Warning, Error = "Warning", "Error"


class FailureProcessingResult(object):
    Continue, ProceedWithRollBack = 0, 1


class IFailuresPreprocessor(object):
    pass


class Message(object):
    def __init__(self, text, severity):
        self.text, self.severity = text, severity

    def GetDescriptionText(self):
        return self.text

    def GetSeverity(self):
        return self.severity


FAILURES = []           # Message objects the next commit raises


class _Accessor(object):
    def GetFailureMessages(self):
        return list(FAILURES)

    def DeleteWarning(self, m):
        pass


class _FailureOptions(object):
    pre = None

    def SetFailuresPreprocessor(self, p):
        self.pre = p

    def SetClearAfterRollback(self, v):
        pass


def copy(state):
    out = dict(state)
    for k in ("own", "driven", "dims", "ends", "sides"):
        if isinstance(out.get(k), dict):
            out[k] = dict(out[k])
    return out


class Transaction(object):
    def __init__(self, doc, name):
        self.doc, self.name, self.opts, self.state = doc, name, _FailureOptions(), 0

    def Start(self):
        need(not self.doc.closed, DEAD)
        need(not self.doc.open, "a transaction is already open")
        fm = self.doc.fm
        self.before = (dict(self.doc.els), [(e, copy(e.__dict__)) for e in self.doc.els.values()],
                       dict(fm.params), [(p, dict(p.__dict__)) for p in fm.params.values()],
                       [(t, t.Name, dict(t.vals)) for t in fm.Types], fm._cur)
        self.doc.open, self.state = self, 1

    def GetFailureHandlingOptions(self):
        return self.opts

    def SetFailureHandlingOptions(self, o):
        self.opts = o

    def HasStarted(self):
        return self.state > 0

    def HasEnded(self):
        return self.state > 1

    def undo(self):
        """Puts everything back. What was created in the transaction is dead afterwards."""
        els, olds, params, pvals, types, cur = self.before
        for k, e in self.doc.els.items():
            if k not in els:
                e.alive = False
        self.doc.els = els
        for e, d in olds:
            e.__dict__.clear()
            e.__dict__.update(d)
        fm = self.doc.fm
        fm.params, fm.order = params, None
        for p, d in pvals:
            p.__dict__.clear()
            p.__dict__.update(d)
        fm.Types, fm._cur = [x[0] for x in types], cur
        for ft, name, vals in types:
            ft.Name, ft.vals = name, vals

    def RollBack(self):
        need(self.state == 1, "the transaction is not open")
        self.undo()
        self.doc.stamp += 1
        self.doc.open, self.state = None, 2

    def Commit(self):
        FAULT["commits"] = FAULT.get("commits", 0) + 1
        if FAULT["commits"] == FAULT.get("commit"):
            FAILURES.append(Message(u"injected failure", FailureSeverity.Error))
        if "setbackcommit" in BROKEN and [p for p in self.doc.of(ReferencePlane) for d in p.dims.values()
                                          if d[2] == "Escutcheon Setback"]:
            FAILURES.append(Message(u"Constraints are not satisfied", FailureSeverity.Error))
        if self.doc.torn():
            FAILURES.append(Message(u"Constraints are not satisfied", FailureSeverity.Error))
        res = self.opts.pre.PreprocessFailures(_Accessor()) if self.opts.pre else 0
        self.doc.regens += 1
        del FAILURES[:]
        if res:
            self.undo()
        self.doc.stamp += 1
        self.doc.open, self.state = None, 2
        return TransactionStatus.RolledBack if res else TransactionStatus.Committed


class SubTransaction(Transaction):
    """Inside an open transaction. Rolling it back undoes only what came after its Start."""
    def __init__(self, doc):
        Transaction.__init__(self, doc, "sub")

    def Start(self):
        need(self.doc.open, "a sub-transaction needs an open transaction")
        outer, self.doc.open = self.doc.open, None
        Transaction.Start(self)
        self.doc.open, self.outer = outer, outer

    def RollBack(self):
        Transaction.RollBack(self)
        self.doc.open = self.outer

    def Commit(self):
        need(self.state == 1, "the sub-transaction is not open")
        self.state = 2


class Application(object):
    VersionNumber, VersionBuild = "2024", "sim"

    def __init__(self, template_folder):
        self.FamilyTemplatePath, self.Create, self.docs = template_folder, Create(), []

    def NewFamilyDocument(self, path):
        need(os.path.isfile(path), "no template")
        return self._add(Document(self, True, "Family"))

    def NewProjectDocument(self, units):
        need("projects" not in BROKEN, "no new project")
        return self._add(Document(self, False, "Project"))

    def _add(self, d):
        self.docs.append(d)
        return d
