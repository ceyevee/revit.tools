# -*- coding: utf-8 -*-
"""Shared by the Dev buttons that build families (P-Trap Builder, Disposal Builder): the report, transactions, family
documents, geometry, hinges, sliding parts, connectors and the button itself. Proven in Revit 2024 by the P-Trap Builder.

Everything runs in new documents. State lives in the lists below; press() empties them, because pyRevit keeps lib
modules loaded between clicks."""
import datetime
import math
import os
import shutil
import sys
import tempfile
import traceback

from pyrevit import DB
import ci_ptrap as pt
from ci_family import purge_unused

TOL = 0.01              # inches
ANGLE_TOL = 0.05        # degrees
lines = []              # the report
warnings = []           # (step, text) of every Revit warning or error
results = []            # (ok, name, detail)
blocked = []            # parts that needed a stand-in: the family is tested further but never handed over
extras = []             # (ok, name, detail) of what the family can do without: reported, but no reason to hold it back
bars = []               # the open progress bar
purged = []             # what went wrong while purging
kept_back = []          # how many items Revit wouldn't delete, per purge
open_docs = []
FIXED = u"Fixed plane: "         # how the steps with a second way start, so their warnings can be told apart
place_of = {}           # "app" (Revit), "folder", "running" (the log on disk) and "temp" of this run


class BuildError(Exception):
    pass


def log(text):
    """Adds to the report, and to a running copy on disk that survives a Revit crash."""
    lines.append(text)
    try:
        with open(place_of["running"], "ab") as f:
            f.write((text + u"\r\n").encode("utf-8"))
    except Exception:
        pass


def check(ok, name, detail=u""):
    results.append((bool(ok), name, detail))
    log(u"  {} {}{}".format(u"PASS" if ok else u"FAIL", name, u": " + detail if detail else u""))
    return ok


def extra(ok, name, detail=u""):
    extras.append((bool(ok), name, detail))
    log(u"  {} {}{}".format(u"OK" if ok else u"MISSING", name, u": " + detail if detail else u""))
    return ok


def progress(percent, text):
    for bar in bars:
        bar.step(text, percent)


def reason(ex):
    """Every line of the message: Revit names the refused argument on the second one."""
    kind = getattr(ex, "clsException", None)         # the .NET exception behind an IronPython one
    kind = type(ex).__name__ if kind is None else kind.GetType().Name
    return u"{}: {}".format(kind, u" | ".join(v.strip() for v in unicode(ex).splitlines() if v.strip()))


def log_lines():
    """Writes the script lines the current exception came through."""
    try:
        tb, spots = sys.exc_info()[2], []
        while tb is not None:
            spots.append(u"{} line {}".format(tb.tb_frame.f_code.co_name, tb.tb_lineno))
            tb = tb.tb_next
        log(u"    at: {}".format(u" > ".join(spots)))
    except Exception:
        log(u"    (no line numbers)")


def ref_text(doc, ref):
    """A reference as Revit writes it, for the report."""
    if ref is None:
        return u"none"
    try:
        return unicode(ref.ConvertToStableRepresentation(doc))
    except Exception as ex:
        return reason(ex)


def P(x, y, z):
    """Point from inches."""
    return DB.XYZ(x / 12.0, y / 12.0, z / 12.0)


def inch(p):
    return (p.X * 12.0, p.Y * 12.0, p.Z * 12.0)


def gap(a, b):
    return math.sqrt(sum((i - j) ** 2 for i, j in zip(a, b)))


def show(p):
    return u"({})".format(u", ".join(u"{:.3f}".format(v) for v in p))


class Quiet(DB.IFailuresPreprocessor):
    """Writes down every warning, clears it, and rolls back on an error instead of showing a dialog."""
    def __init__(self, step):
        self.step = step

    def PreprocessFailures(self, accessor):
        bad = False
        for m in accessor.GetFailureMessages():
            warnings.append((self.step, m.GetDescriptionText()))
            if m.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(m)
            else:
                bad = True
        return DB.FailureProcessingResult.ProceedWithRollBack if bad else DB.FailureProcessingResult.Continue


class Change(object):
    """with Change(doc, step): one transaction. Raises BuildError when Revit refuses the result."""
    def __init__(self, doc, step):
        self.t = DB.Transaction(doc, step)
        self.step = step

    def __enter__(self):
        self.t.Start()
        opts = self.t.GetFailureHandlingOptions()
        opts.SetFailuresPreprocessor(Quiet(self.step))
        opts.SetClearAfterRollback(True)
        self.t.SetFailureHandlingOptions(opts)
        return self.t

    def __exit__(self, kind, value, tb):
        if kind is not None:
            if self.t.HasStarted() and not self.t.HasEnded():
                self.t.RollBack()
            return False
        if self.t.Commit() != DB.TransactionStatus.Committed:
            why = [t for s, t in warnings if s == self.step][-1:] or [u"no reason given"]
            raise BuildError(u"Revit rolled back '{}': {}".format(self.step, why[0]))
        return False


def find_template():
    names = ("generic model.rft", "metric generic model.rft")
    found = {}
    usual = os.path.join(os.environ.get("ProgramData", "C:\\ProgramData"), "Autodesk",
                         "RVT " + place_of["app"].VersionNumber, "Family Templates")
    for base in (place_of["app"].FamilyTemplatePath, usual):
        if base and os.path.isdir(base):
            for folder, _, files in os.walk(base):
                for f in files:
                    if f.lower() in names:
                        found.setdefault(f.lower(), os.path.join(folder, f))
    for n in names:
        if n in found:
            return found[n]
    return None


def new_family(template, name, nested):
    doc = place_of["app"].NewFamilyDocument(template)
    open_docs.append(doc)
    with Change(doc, "Set up " + name):
        fam = doc.OwnerFamily
        if nested:
            fam.get_Parameter(DB.BuiltInParameter.FAMILY_WORK_PLANE_BASED).Set(1)
            try:
                fam.get_Parameter(DB.BuiltInParameter.FAMILY_ALWAYS_VERTICAL).Set(0)
            except Exception as ex:
                log(u"  note: Always Vertical stays as the template has it ({})".format(reason(ex)))
        current = doc.FamilyManager.CurrentType
        if current is None or not (current.Name or u"").strip():
            doc.FamilyManager.NewType(name)
    return doc


def close(doc):
    # out of the list first, and by identity: comparing a closed document throws ("not valid", run of 2026-12-22)
    open_docs[:] = [d for d in open_docs if d is not doc]
    try:
        doc.Close(False)
    except Exception as ex:
        log(u"  note: a temporary document didn't close ({})".format(reason(ex)))


def purge(doc, what, keep=()):
    """Purge Unused in the family editor. Leaner is better, but a purge that doesn't work never stops the build."""
    try:
        got = purge_unused(doc, Change, keep, reason)
    except Exception as ex:
        purged.append(u"{}: {}".format(what, reason(ex)))
        log(u"  Purge unused, {}".format(purged[-1]))
        return
    if got is None:
        purged.append(u"this Revit has no purge for tools: use Manage > Purge Unused in the family")
        return
    counts, refused = got
    log(u"  Purge unused, {}: {} passes removed {}{}".format(
        what, len(counts), u" + ".join(unicode(n) for n in counts),
        u", Revit refused {}:".format(len(refused)) if refused else u""))
    kept_back.append(len(refused))
    for name, why in refused:
        log(u"    {}: {}".format(name, why))


def load_into(child, parent, name):
    """Saves the child under its name (that names the nested family) and loads it. Returns its symbol."""
    path = os.path.join(place_of["temp"], name + ".rfa")
    if not child.PathName:
        purge(child, name)
        opts = DB.SaveAsOptions()
        opts.OverwriteExistingFile = True
        child.SaveAs(path, opts)
    fam = child.LoadFamily(parent)
    sym = parent.GetElement(list(fam.GetFamilySymbolIds())[0])
    with Change(parent, "Activate " + name):
        if not sym.IsActive:
            sym.Activate()
    return sym


def plane_of(doc, axis):
    """The template's center plane whose normal is X (left/right) or Y (front/back)."""
    for rp in DB.FilteredElementCollector(doc).OfClass(DB.ReferencePlane):
        n, o = rp.Normal, rp.GetPlane().Origin
        along, off = (n.X, o.X) if axis == "X" else (n.Y, o.Y)
        if abs(abs(along) - 1.0) < 1e-6 and abs(off) < 1e-6:
            return rp
    raise BuildError(u"The template has no center plane across {}".format(axis))


def plan_view(doc):
    for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewPlan):
        if not v.IsTemplate and v.ViewType == DB.ViewType.FloorPlan:
            return v
    raise BuildError(u"The template has no floor plan view")


def front_view(doc):
    """An elevation that looks along Y, for distances up and down."""
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        if not v.IsTemplate and v.ViewType == DB.ViewType.Elevation and abs(v.ViewDirection.Y) > 0.999:
            return v
    raise BuildError(u"The template has no front elevation")


def base_level(doc):
    for lv in DB.FilteredElementCollector(doc).OfClass(DB.Level):
        return lv
    raise BuildError(u"The template has no level")


def sketch(doc, normal, origin):
    return DB.SketchPlane.Create(doc, DB.Plane.CreateByNormalAndOrigin(normal, origin))


def add_param(doc, name, spec, group, instance, value=None):
    p = doc.FamilyManager.AddParameter(name, group, spec, instance)
    if value is not None:
        doc.FamilyManager.Set(p, value)
    return p


def fam_param(doc, name):
    p = doc.FamilyManager.get_Parameter(name)
    if p is None:
        raise BuildError(u"Family parameter '{}' is missing".format(name))
    return p


def drive(doc, element_param, name):
    if element_param is None:
        raise BuildError(u"Nothing to connect '{}' to".format(name))
    doc.FamilyManager.AssociateElementParameterToFamilyParameter(element_param, fam_param(doc, name))


def pass_down(doc, inst, names):
    for n in names:
        drive(doc, inst.LookupParameter(n), n)


def add_tips(doc, tips, calculated):
    """Hover text on every family parameter."""
    fm = doc.FamilyManager
    for p in list(fm.Parameters):
        name = p.Definition.Name
        text = tips.get(name) or (calculated if p.IsDeterminedByFormula else None)
        if text is None:
            continue
        try:
            fm.SetDescription(p, text)
        except Exception as ex:
            log(u"  note: no tip on {} ({})".format(name, reason(ex)))


def loop(points):
    arr = DB.CurveArray()
    for i, p in enumerate(points):
        arr.Append(DB.Line.CreateBound(p, points[(i + 1) % len(points)]))
    return arr


def circle(center, radius, u, v):
    """Two half circles around center in the plane of u and v (radius in inches)."""
    r = radius / 12.0
    a, b = center + u * r, center - u * r
    arr = DB.CurveArray()
    arr.Append(DB.Arc.Create(a, b, center + v * r))
    arr.Append(DB.Arc.Create(b, a, center - v * r))
    return arr


def loops(*arrays):
    out = DB.CurveArrArray()
    for a in arrays:
        out.Append(a)
    return out


def turned(doc, outline, x):
    """Revolves a (radius, z) outline around the vertical line at x."""
    axis = DB.Line.CreateBound(P(x, 0, -10), P(x, 0, 10))
    return doc.FamilyCreate.NewRevolution(True, loops(loop([P(x + r, 0, z) for r, z in outline])),
                                          sketch(doc, DB.XYZ.BasisY, P(0, 0, 0)), axis, 0.0, 2 * math.pi)


def tube(doc, curves, size):
    """Hollow tube along curves in the X-Z plane."""
    path = DB.CurveArray()
    for c in curves:
        path.Append(c)
    r, ri = pt.circle_radii(size)
    zero = DB.XYZ.Zero
    profile = doc.Application.Create.NewCurveLoopsProfile(
        loops(circle(zero, r, DB.XYZ.BasisX, DB.XYZ.BasisY), circle(zero, ri, DB.XYZ.BasisX, DB.XYZ.BasisY)))
    return doc.FamilyCreate.NewSweep(True, path, sketch(doc, DB.XYZ.BasisY, P(0, 0, 0)), profile, 0,
                                     DB.ProfilePlaneLocation.Start)


def flat_ring(doc, center, seat, u, v):
    """Ring that carries a connector: its front face is at center, facing u x v. Always visible."""
    front = u.CrossProduct(v)
    back = center - front * (pt.SEAT_T / 12.0)
    return doc.FamilyCreate.NewExtrusion(True, loops(circle(back, seat[1], u, v), circle(back, seat[0], u, v)),
                                         sketch(doc, front, back), pt.SEAT_T / 12.0)


def nut(doc, size, x, foot):
    pts, hole, z, height = pt.nut_band(size, foot)
    band = doc.FamilyCreate.NewExtrusion(
        True, loops(loop([P(x + px, py, z) for px, py in pts]),
                    circle(P(x, 0, z), hole, DB.XYZ.BasisX, DB.XYZ.BasisY)),
        sketch(doc, DB.XYZ.BasisZ, P(0, 0, z)), height / 12.0)
    return [band, turned(doc, pt.nut_cap(size, foot), x)]


def solids_of(doc, element):
    """Solids of an element. A reference line may only show them in a view."""
    for in_view in (False, True):
        opts = DB.Options()
        opts.ComputeReferences = True
        opts.IncludeNonVisibleObjects = True
        if in_view:
            opts.View = plan_view(doc)
        geo = element.get_Geometry(opts)
        out = [g for g in geo if isinstance(g, DB.Solid)] if geo else []
        log(u"    line geometry{}: {} solids, {} faces".format(
            u" in the plan view" if in_view else u"", len(out), sum(len(list(s.Faces)) for s in out)))
        if any(len(list(s.Faces)) for s in out):
            return out
    return []


def built_ref(doc, ref_line, number):
    """Reference to face number of the line, put together by hand. None when Revit doesn't know it."""
    try:
        return DB.Reference.ParseFromStableRepresentation(doc, u"{}:{}:SURFACE".format(ref_line.UniqueId, number))
    except Exception as ex:
        log(u"    built reference {}: {}".format(number, reason(ex)))
        return None


def line_faces(doc, ref_line):
    """[(name, reference)] of the horizontal faces of a reference line's own work planes, best guess first."""
    out = []
    for solid in solids_of(doc, ref_line):
        for face in solid.Faces:
            if not isinstance(face, DB.PlanarFace):
                continue
            log(u"    line face {}: normal {}, reference {}".format(
                face.Id, show((face.FaceNormal.X, face.FaceNormal.Y, face.FaceNormal.Z)),
                ref_text(doc, face.Reference)))
            if abs(abs(face.FaceNormal.Z) - 1.0) > 1e-6:
                continue
            up = 0 if face.FaceNormal.Z > 0 else 1
            if face.Reference is not None:
                out.append((up, 0, u"face reference", face.Reference))
            made = built_ref(doc, ref_line, face.Id)
            if made is not None:
                out.append((up, 1, u"built reference", made))
    if not out:                      # Revit showed no usable face: try the face numbers one by one
        for n in range(11):
            made = built_ref(doc, ref_line, n)
            if made is None:
                continue
            log(u"    trying face number {}".format(n))
            try:
                z = DB.SketchPlane.Create(doc, made).GetPlane().Normal.Z
            except Exception as ex:
                log(u"    face number {}: {}".format(n, reason(ex)))
                continue
            if abs(abs(z) - 1.0) < 1e-6:
                out.append((0 if z > 0 else 1, 2, u"face number {}".format(n), made))
    out.sort(key=lambda o: o[:2])
    return [(o[2] + (u" (up)" if o[0] == 0 else u" (down)"), o[3]) for o in out]


def upright(doc, inst):
    """Turns a part that landed upside down."""
    doc.Regenerate()
    if inst.GetTransform().BasisZ.Z < 0 and inst.CanFlipWorkPlane:
        inst.IsWorkPlaneFlipped = not inst.IsWorkPlaneFlipped
        doc.Regenerate()
        log(u"    turned right side up")
    return inst


def place(doc, ref, sym, direction, at=None):
    return upright(doc, doc.FamilyCreate.NewFamilyInstance(ref, at or DB.XYZ.Zero, direction, sym))


def attempt(doc, work):
    """Runs work() inside the open transaction and takes back whatever it left when it fails."""
    st = DB.SubTransaction(doc)
    st.Start()
    try:
        out = work()
        doc.Regenerate()
        st.Commit()
        return out
    except Exception:
        if st.HasStarted() and not st.HasEnded():
            st.RollBack()
        raise


def by_point(doc, sym, at, direction):
    inst = doc.FamilyCreate.NewFamilyInstance(at, sym, DB.Structure.StructuralType.NonStructural)
    doc.Regenerate()
    DB.ElementTransformUtils.RotateElement(doc, inst.Id, DB.Line.CreateBound(at, at + DB.XYZ.BasisZ),
                                           math.atan2(direction.Y, direction.X))
    return inst


FLOOR_WAYS = [("the level", lambda doc, sym, at, d: doc.FamilyCreate.NewFamilyInstance(
                  base_level(doc).GetPlaneReference(), at, d, sym)),
              ("a sketch plane on the level", lambda doc, sym, at, d: doc.FamilyCreate.NewFamilyInstance(
                  DB.SketchPlane.Create(doc, base_level(doc).Id).GetPlaneReference(), at, d, sym)),
              ("a point", by_point)]


def place_flat(doc, sym, at, direction):
    """Places a nested part flat on the family's own level."""
    for n, (way, put) in enumerate(FLOOR_WAYS):
        try:
            inst = attempt(doc, lambda: upright(doc, put(doc, sym, at, direction)))
            if n:
                log(u"    placed on {}".format(way))
            return inst
        except Exception as ex:
            log(u"    can't place on {}: {}".format(way, reason(ex)))
    raise BuildError(u"Revit won't place a nested part")


def center_ref(inst, name):
    """The nested part's own center plane: CenterFrontBack or CenterLeftRight."""
    return list(inst.GetReferences(getattr(DB.FamilyInstanceReferenceType, name)))[0]


def lock(doc, view, a, b, what):
    """Aligns and locks two references, in either order. Only logs a refusal: the flex test decides."""
    for one, two in ((a, b), (b, a)):
        if one is None or two is None:
            log(u"    {} not locked: no reference".format(what))
            return False
        try:
            attempt(doc, lambda: doc.FamilyCreate.NewAlignment(view, one, two))
            return True
        except Exception as ex:
            log(u"    {} not locked: {}".format(what, reason(ex)))
    return False


def start_direction():
    a = math.radians(pt.HINGE_START)
    return DB.XYZ(math.cos(a), math.sin(a), 0)


def label_angle(doc, view, ref, radius):
    """Labels the angle between the front plane and ref with Hinge Angle."""
    a, r, direction = math.radians(pt.HINGE_START), radius / 12.0, start_direction()
    arc = DB.Arc.Create(DB.XYZ(r, 0, 0), direction * r, DB.XYZ(r * math.cos(a / 2), r * math.sin(a / 2), 0))
    dim = doc.FamilyCreate.NewAngularDimension(view, arc, plane_of(doc, "Y").GetReference(), ref)
    dim.FamilyLabel = fam_param(doc, "Hinge Angle")
    doc.Regenerate()


def hinge_line(doc, view, pin=True):
    """Reference line from the origin at the labeled angle."""
    try:
        plane = DB.SketchPlane.Create(doc, base_level(doc).Id)      # the level's own plane, as when drawn by hand
    except Exception as ex:
        log(u"    line drawn on a loose plane: {}".format(reason(ex)))
        plane = sketch(doc, DB.XYZ.BasisZ, DB.XYZ.Zero)
    line = doc.FamilyCreate.NewModelCurve(DB.Line.CreateBound(DB.XYZ.Zero, start_direction() * (4.0 / 12)), plane)
    line.ChangeToReferenceLine()
    doc.Regenerate()
    end = line.GeometryCurve.GetEndPointReference(0)
    log(u"    line {}, hinge point {}".format(ref_text(doc, line.GeometryCurve.Reference), ref_text(doc, end)))
    for axis in ("Y", "X") if pin else ():          # keep the hinge point on the axis
        lock(doc, view, end, plane_of(doc, axis).GetReference(), u"hinge point ({})".format(axis))
    label_angle(doc, view, line.GeometryCurve.Reference, 2.0)
    return line


# Each way places the nested part so that it turns with Hinge Angle.
def host_on_line(index, by_sketch_plane=False, pin=True):
    def attach(doc, view, sym):
        faces = line_faces(doc, hinge_line(doc, view, pin))
        if index >= len(faces):
            raise BuildError(u"the reference line offers {} usable faces".format(len(faces)))
        log(u"    {}".format(faces[index][0]))
        ref = faces[index][1]
        if by_sketch_plane:
            ref = DB.SketchPlane.Create(doc, ref).GetPlaneReference()
        return place(doc, ref, sym, start_direction())
    return attach


def align_to_line(pin):
    def attach(doc, view, sym):
        line = hinge_line(doc, view)
        inst = place_flat(doc, sym, DB.XYZ.Zero, start_direction())
        curve = line.GeometryCurve
        if not lock(doc, view, curve.Reference, center_ref(inst, "CenterFrontBack"), u"part to the line"):
            raise BuildError(u"the part can't be aligned to the line")
        if pin:
            lock(doc, view, curve.GetEndPointReference(0), center_ref(inst, "CenterLeftRight"), u"part to the line's end")
        return inst
    return attach


def angle_on_part(doc, view, sym):
    """No line at all: the labeled angle goes straight to the nested part's own center plane."""
    inst = place_flat(doc, sym, DB.XYZ.Zero, start_direction())
    label_angle(doc, view, center_ref(inst, "CenterFrontBack"), 3.0)
    return inst


def stand_still(doc, view, sym):
    """Not a hinge: lets the rest of the build and tests run, so one report covers everything. Fits swing 0."""
    return place_flat(doc, sym, DB.XYZ.Zero, DB.XYZ.BasisY)


HINGE_WAYS = [("hosted on the line, plane 1", host_on_line(0)), ("hosted on the line, plane 2", host_on_line(1)),
              ("hosted on the line, plane 3", host_on_line(2)), ("hosted on the line, plane 4", host_on_line(3)),
              ("sketch plane on the line, plane 1", host_on_line(0, True)),
              ("sketch plane on the line, plane 2", host_on_line(1, True)),
              ("hosted on the line, plane 1, point not locked", host_on_line(0, pin=False)),
              ("aligned to the line, end pinned", align_to_line(True)),
              ("aligned to the line", align_to_line(False)),
              ("angle on the part itself", angle_on_part)]


def hinge_error(doc, inst_id):
    """Turns the hinge there and back. Returns None, or what went wrong."""
    steps = [60, 15, 30, 45, 75, 90, 105, 120, 135, 150, 165, 90, 15, 165, 15, 60]
    for deg in steps:
        with Change(doc, "Flex hinge to {}".format(deg)):
            doc.FamilyManager.Set(fam_param(doc, "Hinge Angle"), math.radians(deg))
        t = doc.GetElement(inst_id).GetTransform()
        got = math.degrees(math.atan2(t.BasisX.Y, t.BasisX.X))
        if abs(got - deg) > ANGLE_TOL:
            return u"asked for {}, turned to {:.2f}".format(deg, got)
        if t.BasisZ.Z < 0.999:
            return u"the part is upside down or tilted"
        if gap(inch(t.Origin), (0, 0, 0)) > TOL:
            return u"at {} the hinge point moved to {}".format(deg, show(inch(t.Origin)))
    return None


def draw_hinge(doc, sym, attach, passed):
    """The nested part, attached one way. passed: the parameters handed down to it."""
    inst = attach(doc, plan_view(doc), sym)
    doc.Regenerate()
    pass_down(doc, inst, passed)
    return inst


def hinge_family(template, name, child, child_name, attach, prepare, passed):
    """New family with the child attached one way. Returns (doc, instance id)."""
    doc = new_family(template, name, True)
    try:
        sym = load_into(child, doc, child_name)
        with Change(doc, "Hinge parameters"):
            prepare(doc)
            add_param(doc, "Hinge Angle", DB.SpecTypeId.Angle, DB.GroupTypeId.Constraints, True,
                      math.radians(pt.HINGE_START))
        with Change(doc, "Draw the hinge"):
            inst_id = draw_hinge(doc, sym, attach, passed).Id
        return doc, inst_id
    except Exception:
        log_lines()
        close(doc)
        raise


def build_hinge(template, name, child, child_name, prepare, passed):
    """A new family holding the child on a working hinge. Tries each way in a fresh document.
    prepare(doc) adds the parameters named in passed (Hinge Angle is always there)."""
    log(u"Hinge: {}".format(name))
    for way, attach in HINGE_WAYS:
        log(u"  trying: {}".format(way))
        doc = None
        try:
            doc, inst_id = hinge_family(template, name, child, child_name, attach, prepare, passed)
            bad = hinge_error(doc, inst_id)
        except Exception as ex:
            bad = reason(ex)
        if bad is None:
            check(True, u"{} turns 15 to 165 degrees and back".format(name), way)
            return doc
        log(u"    didn't work: {}".format(bad))
        if doc is not None:
            close(doc)
    check(False, u"{} turns".format(name), u"none of the {} ways worked".format(len(HINGE_WAYS)))
    blocked.append(name)
    log(u"  going on with a hinge that stands still, to test the rest")
    return hinge_family(template, name, child, child_name, stand_still, prepare, passed)[0]


def label_distance(doc, view, a, b, line, name):
    """Labels the distance between two parallel references with a family parameter."""
    refs = DB.ReferenceArray()
    refs.Append(a)
    refs.Append(b)
    doc.FamilyCreate.NewLinearDimension(view, line, refs).FamilyLabel = fam_param(doc, name)
    doc.Regenerate()


def slide_by_dimension(doc, view, inst, wall, at, name):
    label_distance(doc, view, wall.GetReference(), center_ref(inst, "CenterLeftRight"),
                   DB.Line.CreateBound(P(at, 4, 0), P(0, 4, 0)), name)


def slide_by_plane(doc, view, inst, wall, at, name):
    plane = new_plane(doc, view, P(at, -6, 0), P(at, 6, 0))
    set_reference(plane, NOT_A_REFERENCE)
    label_distance(doc, view, wall.GetReference(), plane.GetReference(),
                   DB.Line.CreateBound(P(at, 4, 0), P(0, 4, 0)), name)
    if not lock(doc, view, plane.GetReference(), center_ref(inst, "CenterLeftRight"), u"part to its plane"):
        raise BuildError(u"the part can't be aligned to its plane")


SLIDE_WAYS = [("dimension to the part", slide_by_dimension), ("plane, part aligned to it", slide_by_plane)]


def planes_of(doc):
    return dict((p.UniqueId, p.Id) for p in DB.FilteredElementCollector(doc).OfClass(DB.ReferencePlane))


def remove(doc, ids):
    """Deletes what a failed way left behind, one by one: deleting a plane can take others with it."""
    with Change(doc, "Remove a failed try"):
        for i in ids:
            if i is not None and doc.GetElement(i) is not None:
                doc.Delete(i)


NOT_A_REFERENCE, WEAK = u"Not a Reference", u"Weak Reference"


def set_reference(element, want):
    """Sets a plane's Is Reference (a line's Reference) by its text: the numbers behind the choices aren't
    documented. True or False when Revit shows the result, None when it can't be read."""
    p = element.get_Parameter(DB.BuiltInParameter.ELEM_REFERENCE_NAME)
    if p is None:
        p = element.get_Parameter(DB.BuiltInParameter.ELEM_IS_REFERENCE)
    if p is None:
        log(u"    no reference setting on this {}".format(type(element).__name__))
        return None
    first, text = p.AsInteger(), p.AsValueString()
    log(u"    {} is '{}' ({})".format(type(element).__name__, text, first))
    if text == want:
        return True
    if not text or text.strip().isdigit():
        return None
    # never 3 to 8 on a plane: those are names like Front, which only one plane can have
    likely = {WEAK: (14, 10, 2), NOT_A_REFERENCE: (12, 11, 0)}[want]
    for n in list(likely) + [n for n in range(9, 16) if n not in likely]:
        try:
            p.Set(n)
            if p.AsValueString() == want:
                log(u"    now '{}' ({})".format(want, n))
                return True
        except Exception:
            pass                     # not a number Revit knows
    p.Set(first)
    log(u"    can't be set to '{}'".format(want))
    return False


def new_plane(doc, view, a, b, cut=None):
    """A plane through two points and along cut (default: upright). Revit takes no dimension to it before the document regenerates (run 4, 1.3)."""
    plane = doc.FamilyCreate.NewReferencePlane(a, b, cut or DB.XYZ.BasisZ, view)
    doc.Regenerate()
    return plane


def hide_plane(plane):
    """Without this the plane gets a handle of its own, which drags the whole trap (Chris, 1.2)."""
    if not set_reference(plane, NOT_A_REFERENCE):
        raise BuildError(u"a helper plane stays a reference")


def fixed_plane(doc, view, base, axis, at, param, what, made):
    """A plane set off to the side, held in place by a distance that never changes (param), or else pinned.
    Distances that could reach 0 are measured from it, because Revit can't label those."""
    ends = (P(at, -1, 0), P(at, 1, 0)) if axis == "X" else (P(-1, at, 0), P(1, at, 0))
    across = (P(0, 9, 0), P(at, 9, 0)) if axis == "X" else (P(9, 0, 0), P(9, at, 0))

    def dimension(plane):
        label_distance(doc, view, base.GetReference(), plane.GetReference(), DB.Line.CreateBound(*across), param)

    def pin(plane):
        plane.Pinned = True

    for hold in (dimension, pin) if param else (pin,):       # each in its own transaction: Revit may refuse only at the end of it
        try:
            with Change(doc, FIXED + what):
                plane = new_plane(doc, view, *ends)
                hold(plane)
                hide_plane(plane)
            made.append(plane.Id)
            return plane
        except Exception as ex:
            log(u"    {} ({}): {}".format(what, hold.__name__, reason(ex)))
    raise BuildError(u"no {}".format(what))


def middle(face):
    """Center of a round face (from its edges: a face's own Origin can be any point of its plane)."""
    for edges in face.EdgeLoops:
        for edge in edges:
            curve = edge.AsCurve()
            if isinstance(curve, DB.Arc):
                return curve.Center
    return face.Origin


def planar_faces(geo, transform, use_symbol):
    """(center, normal, face) in family coordinates, through every nested level."""
    out = []
    for g in geo:
        if isinstance(g, DB.GeometryInstance):
            if use_symbol:
                out += planar_faces(g.GetSymbolGeometry(), transform.Multiply(g.Transform), True)
            else:
                out += planar_faces(g.GetInstanceGeometry(), transform, False)
        elif isinstance(g, DB.Solid):
            for f in g.Faces:
                if isinstance(f, DB.PlanarFace):
                    out.append((transform.OfPoint(middle(f)), transform.OfVector(f.FaceNormal), f))
    return out


def is_seat(face, seat):
    """The ring's flat face, whole or split in two halves."""
    return min(abs(face.Area * 144.0 * n - pt.ring_area(seat)) for n in (1, 2)) < 0.01


def geometry(element):
    opts = DB.Options()
    opts.ComputeReferences = True
    return element.get_Geometry(opts) or []


def set_connector_size(doc, conn):
    p = conn.get_Parameter(DB.BuiltInParameter.CONNECTOR_DIAMETER)
    try:
        drive(doc, p, "Tube Size")
        return
    except Exception as ex:
        log(u"    connector diameter: {}. Using the radius".format(reason(ex)))
    if doc.FamilyManager.get_Parameter("Tube Radius") is None:
        add_param(doc, "Tube Radius", DB.SpecTypeId.Length, DB.GroupTypeId.Constraints, False)
        doc.FamilyManager.SetFormula(fam_param(doc, "Tube Radius"), "Tube Size / 2")
    drive(doc, conn.get_Parameter(DB.BuiltInParameter.CONNECTOR_RADIUS), "Tube Radius")


def try_connector(doc, find_faces, name, want, axis):
    """Puts a pipe connector on the first face Revit accepts: by each round edge, then by the face alone."""
    tries = []
    for i, face in enumerate(find_faces()):
        log(u"    {} face {}: {}".format(name, i + 1, ref_text(doc, face.Reference)))
        tries += [(i, j, k) for j, edges in enumerate(list(face.EdgeLoops)) for k in range(len(list(edges)))]
        tries.append((i, None, None))
    for i, j, k in tries:
        label = u"{} connector, face {}, {}".format(
            name, i + 1, u"no edge" if j is None else u"edge {}.{}".format(j + 1, k + 1))
        try:
            face = find_faces()[i]       # read again each time: a rolled back try can make old faces invalid
            args = [doc, DB.Plumbing.PipeSystemType.Sanitary, face.Reference]
            if j is not None:
                args.append(list(list(face.EdgeLoops)[j])[k])
            with Change(doc, "Connector: " + name):
                conn = DB.ConnectorElement.CreatePipeConnector(*args)
                set_connector_size(doc, conn)
                cid = conn.Id
            conn = doc.GetElement(cid)
            got, z = inch(conn.Origin), conn.CoordinateSystem.BasisZ
            if gap(got, want) <= TOL and z.DotProduct(axis) > 0.999:
                log(u"  {}: placed".format(label))
                return cid
            log(u"    {} landed at {}, expected {}".format(label, show(got), show(want)))
            with Change(doc, "Remove connector"):
                doc.Delete(cid)
        except Exception as ex:
            log(u"    {}: {}".format(label, reason(ex)))
            log_lines()
    return None


def connectors_of(inst):
    """(connectors, what was missing)"""
    model = inst.MEPModel
    if model is None:
        return [], u"no MEPModel"
    if model.ConnectorManager is None:
        return [], u"no ConnectorManager"
    return list(model.ConnectorManager.Connectors), u""


def log_default_type(project, fam):
    """The type a new project places first, for the report only."""
    try:
        tid = project.GetDefaultFamilyTypeId(fam.FamilyCategory.Id)
        sym = project.GetElement(tid)
        log(u"    places first: {}".format(
            sym.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() if sym is not None else u"not set"))
    except Exception as ex:
        log(u"    places first: can't tell ({})".format(reason(ex)))


def see_handles(inst, label, count, ignore=None):
    """Whether the project sees one reference for each handle, and no other that would get a handle too."""
    name = u"{}: the project sees {}".format(label, u"both handles" if count == 2 else u"the handle")
    try:
        kinds, seen = DB.FamilyInstanceReferenceType, []
        for kind in (kinds.WeakReference, kinds.StrongReference):
            for ref in list(inst.GetReferences(kind) or []):
                seen.append(inst.GetReferenceName(ref) or u"")
        log(u"    references: {}".format(u", ".join(n or u"(no name)" for n in seen) or u"none"))
        extra(len([n for n in seen if n != ignore]) == count, name)
    except Exception as ex:
        extra(False, name, reason(ex))


def stage(name, work, *args):
    """Runs one test stage. A crash in it is a failed check, not the end of the run."""
    try:
        return work(*args)
    except Exception as ex:
        check(False, u"{} ran to the end".format(name), reason(ex))
        log_lines()
        return None


def save_as(doc, path):
    opts = DB.SaveAsOptions()
    opts.OverwriteExistingFile = True
    doc.SaveAs(path, opts)


def save_family(doc, family_name):
    """Saves for Chris. Uses a new name when the last one can't be replaced (open in Revit)."""
    name = family_name if all(r[0] for r in results) else family_name + u" (failed)"
    path = os.path.join(place_of["folder"], name + ".rfa")
    try:
        save_as(doc, path)
    except Exception as ex:
        log(u"  can't replace {}: {}".format(path, reason(ex)))
        path = os.path.join(place_of["folder"], u"{} {}.rfa".format(name, datetime.datetime.now().strftime("%H%M%S")))
        save_as(doc, path)
    log(u"Saved: {}".format(path))
    return path


def rename_failed(path):
    """Passed the flex test but not the projects: don't leave it under the good name. Returns its path."""
    if not path or u"(failed)" in path or all(r[0] for r in results):
        return path
    try:
        bad = path.replace(u".rfa", u" (failed) {}.rfa".format(datetime.datetime.now().strftime("%H%M%S")))
        os.rename(path, bad)
        return bad
    except Exception as ex:
        log(u"  can't rename the failed family: {}".format(reason(ex)))
        return path


# ---- the button ---------------------------------------------------------------------------------
def write_report(what, build, error):
    passed = len([r for r in results if r[0]])
    app = place_of["app"]
    head = [u"{} BUILDER {}  {}".format(what.upper(), build, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")),
            u"Revit {} ({})".format(app.VersionNumber, app.VersionBuild),
            u"{} of {} checks passed".format(passed, len(results))]
    if extras:
        head.append(u"{} of {} extras work".format(len([e for e in extras if e[0]]), len(extras)))
    if error:
        head.append(u"STOPPED: " + error)
    tail = [u"", u"Revit messages ({}):".format(len(warnings))]
    counts = {}
    for w in warnings:
        counts[w] = counts.get(w, 0) + 1
    tail += [u"  {} x [{}] {}".format(n, s, t) for (s, t), n in sorted(counts.items())]
    path = os.path.join(place_of["folder"], "{} report {}.txt".format(
        what, datetime.datetime.now().strftime("%Y%m%d %H%M%S")))
    with open(path, "wb") as f:
        f.write(u"\r\n".join(head + [u""] + lines + tail).encode("utf-8"))
    return path


def press(ui, app, what, build, run, next_step):
    """The whole button: asks, runs run() (which returns the saved family's path or None), always writes a report, and
    says how it went. what: "P-Trap", also the folder's name. next_step: what Chris does with a good family, or a
    function that returns it."""
    for left in (lines, warnings, results, blocked, extras, bars, purged, kept_back, open_docs):
        del left[:]
    folder = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots", what)
    running = os.path.join(folder, what + " running log.txt")
    place_of.update(app=app, folder=folder, running=running)
    word = what[0] + what[1:].lower()
    if ui.message(u"Build and test the {} family?".format(word),
                  u"Revit will be busy for a few minutes. Your open model is not touched.\n"
                  u"The family and a report go to {}".format(folder), buttons=[u"Build", u"Cancel"]) != u"Build":
        ui.stop(u"Nothing was built")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    if os.path.exists(running):         # left by a run that Revit didn't survive: keep it
        try:
            os.rename(running, running.replace("running log", "crashed log {}".format(
                datetime.datetime.now().strftime("%Y%m%d %H%M%S"))))
        except Exception as ex:
            log(u"note: the old running log stays ({})".format(reason(ex)))
    place_of["temp"] = tempfile.mkdtemp(prefix="ci-family-")
    error, saved = None, None
    bars.append(ui.work_bar(u"Starting"))
    try:
        saved = run()
    except BuildError as ex:
        error = unicode(ex)
    except Exception as ex:
        error = reason(ex)
        log(traceback.format_exc())
    for bar in bars:
        bar.close()
    report = write_report(what, build, error)        # before the cleanup, so nothing there can cost us the report
    for d in list(reversed(open_docs)):
        close(d)
    shutil.rmtree(place_of["temp"], ignore_errors=True)
    if os.path.exists(running):         # the report has all of it
        try:
            os.remove(running)
        except Exception:
            pass

    passed = len([r for r in results if r[0]])
    good = saved is not None and error is None and passed == len(results)
    if good:
        head, body = u"The {} family is built and passed all {} checks".format(word, passed), saved
        missing = [n for ok, n, _ in extras if not ok]
        if missing:
            body += u"\nStill missing: {}. Send Claude the report.".format(u", ".join(missing))
        else:
            body += u"\n" + (next_step() if callable(next_step) else next_step)
    elif error:
        head, body = u"The {} build stopped".format(word), u"{}\nSend Claude the report.".format(error)
    else:
        head = u"{} of {} checks passed".format(passed, len(results))
        body = u"Don't use the family yet. Send Claude the report."
    version = place_of["app"].VersionNumber
    if int(version) > 2024 and saved:
        body += u"\nBuilt in Revit {}: it won't open in 2024.".format(version)
    if ui.message(head, body, kind="ok" if good else "warn", buttons=[u"Open Report", u"OK"]) == u"Open Report":
        ui.open_path(report)
