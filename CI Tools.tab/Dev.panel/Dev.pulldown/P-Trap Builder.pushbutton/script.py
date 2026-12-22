# -*- coding: utf-8 -*-
__title__ = "P-Trap Builder"
__doc__ = ("Builds the rotating chrome P-trap family, flexes it through its whole range and saves the family "
           "and a report. Works in new documents only: the open model is not touched.")

# Structure (every level is a plain Generic Model family):
#   P-trap         wall flange, straight arm, both pipe connectors, all parameters and formulas
#     Elbow        elbow and outlet nut; slides with the arm; holds hinge 2
#       Hinge      hinge 1, nothing visible
#         U        J-bend and inlet nut
# Revit's API has no one documented way to hang a nested family on a reference line, so each hinge is tried
# several ways, flexed, and the first one that really turns is kept. The report lists every attempt.

import datetime
import math
import os
import shutil
import tempfile
import traceback

from pyrevit import DB, HOST_APP
import ci_ptrap as pt
import ci_ui

TITLE = "P-Trap Builder"
BUILD = "1.0"
FAMILY_NAME = u"Chrome P-Trap"
TOL = 0.01              # inches
ANGLE_TOL = 0.05        # degrees
FOLDER = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots", "P-Trap")
FLAGS = ("Small Size", "Large Size")

ui = ci_ui.UI(TITLE, build=BUILD, dev=True)
app = HOST_APP.app
lines = []              # the report
warnings = []           # (step, text) of every Revit warning or error
results = []            # (ok, name, detail)


class BuildError(Exception):
    pass


def log(text):
    lines.append(text)


def check(ok, name, detail=u""):
    results.append((bool(ok), name, detail))
    log(u"  {} {}{}".format(u"PASS" if ok else u"FAIL", name, u": " + detail if detail else u""))
    return ok


def reason(ex):
    return u"{}: {}".format(type(ex).__name__, unicode(ex).strip().split(u"\n")[0])


def P(x, y, z):
    """Point from inches."""
    return DB.XYZ(x / 12.0, y / 12.0, z / 12.0)


def inch(p):
    return (p.X * 12.0, p.Y * 12.0, p.Z * 12.0)


def gap(a, b):
    return math.sqrt(sum((i - j) ** 2 for i, j in zip(a, b)))


def show(p):
    return u"({})".format(u", ".join(u"{:.3f}".format(v) for v in p))


# ---- transactions -------------------------------------------------------------------------------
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
            raise BuildError(u"Revit rolled back '{}'".format(self.step))
        return False


# ---- family documents ---------------------------------------------------------------------------
def find_template():
    names = ("generic model.rft", "metric generic model.rft")
    found = {}
    base = app.FamilyTemplatePath
    if base and os.path.isdir(base):
        for folder, _, files in os.walk(base):
            for f in files:
                if f.lower() in names:
                    found.setdefault(f.lower(), os.path.join(folder, f))
    for n in names:
        if n in found:
            return found[n]
    return None


open_docs = []


def new_family(template, name, nested):
    doc = app.NewFamilyDocument(template)
    open_docs.append(doc)
    with Change(doc, "Set up " + name):
        fam = doc.OwnerFamily
        if nested:
            fam.get_Parameter(DB.BuiltInParameter.FAMILY_WORK_PLANE_BASED).Set(1)
            try:
                fam.get_Parameter(DB.BuiltInParameter.FAMILY_ALWAYS_VERTICAL).Set(0)
            except Exception as ex:
                log(u"  note: Always Vertical stays as the template has it ({})".format(reason(ex)))
        if doc.FamilyManager.CurrentType is None:
            doc.FamilyManager.NewType(name)
    return doc


def close(doc):
    try:
        doc.Close(False)
    except Exception as ex:
        log(u"  note: a temporary document didn't close ({})".format(reason(ex)))
    if doc in open_docs:
        open_docs.remove(doc)


def load_into(child, parent, name):
    """Saves the child under its name (that names the nested family) and loads it. Returns its symbol."""
    path = os.path.join(temp, name + ".rfa")
    if not child.PathName:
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


def add_common(doc):
    """Size switches and finish, passed down from the P-trap to every nested family."""
    vis, mat = DB.GroupTypeId.Visibility, DB.GroupTypeId.Materials
    for n in FLAGS:
        add_param(doc, n, DB.SpecTypeId.Boolean.YesNo, vis, True, 1)
    add_param(doc, "Finish", DB.SpecTypeId.Reference.Material, mat, True)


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


# ---- geometry -----------------------------------------------------------------------------------
def finish_form(doc, form, size=None):
    """Finish, and visible only in its own size (no size: always visible)."""
    if size:
        drive(doc, form.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM),
              "Small Size" if size == "small" else "Large Size")
    drive(doc, form.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM), "Finish")
    return form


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


def nut(doc, size, x, foot):
    pts, hole, z, height = pt.nut_band(size, foot)
    band = doc.FamilyCreate.NewExtrusion(
        True, loops(loop([P(x + px, py, z) for px, py in pts]),
                    circle(P(x, 0, z), hole, DB.XYZ.BasisX, DB.XYZ.BasisY)),
        sketch(doc, DB.XYZ.BasisZ, P(0, 0, z)), height / 12.0)
    return [band, turned(doc, pt.nut_cap(size, foot), x)]


def build_u(template):
    doc = new_family(template, "CI P-Trap U", True)
    with Change(doc, "Model the U"):
        add_common(doc)
        for size in sorted(pt.SIZES):
            c, b = pt.CENTERS, pt.bend_z(size)
            arc = DB.Arc.Create(P(0, 0, b), P(c, 0, b), P(c / 2, 0, b - c / 2))
            forms = [tube(doc, [arc], size), turned(doc, pt.outlet_leg(size), 0),
                     turned(doc, pt.inlet_leg(size), c)]
            forms += nut(doc, size, c, pt.INLET_Z - pt.NUT_H)
            for f in forms:
                finish_form(doc, f, size)
        finish_form(doc, turned(doc, pt.inlet_seat(), pt.CENTERS))
    return doc


def add_elbow(doc):
    with Change(doc, "Model the elbow"):
        for size in sorted(pt.SIZES):
            r, down = pt.BEND_R, pt.elbow_down()
            k = r * (1 - math.sqrt(0.5))
            curves = [DB.Line.CreateBound(P(0, 0, -down), P(0, 0, -r)),
                      DB.Arc.Create(P(0, 0, -r), P(r, 0, 0), P(k, 0, -k))]
            for f in [tube(doc, curves, size)] + nut(doc, size, 0, pt.OUTLET_FOOT):
                finish_form(doc, f, size)


# ---- hinge --------------------------------------------------------------------------------------
def solids_of(element):
    opts = DB.Options()
    opts.ComputeReferences = True
    opts.IncludeNonVisibleObjects = True
    geo = element.get_Geometry(opts)
    return [g for g in geo if isinstance(g, DB.Solid)] if geo else []


def line_faces(doc, ref_line):
    """References to the two horizontal faces of a reference line's own work planes, best guess first."""
    out = []
    for solid in solids_of(ref_line):
        for face in solid.Faces:
            if not isinstance(face, DB.PlanarFace) or abs(abs(face.FaceNormal.Z) - 1.0) > 1e-6:
                continue
            up = 0 if face.FaceNormal.Z > 0 else 1
            if face.Reference is not None:
                out.append((up, 0, u"face reference", face.Reference))
            try:
                text = u"{}:{}:SURFACE".format(ref_line.UniqueId, face.Id)
                out.append((up, 1, u"built reference", DB.Reference.ParseFromStableRepresentation(doc, text)))
            except Exception as ex:
                log(u"    built reference: {}".format(reason(ex)))
    out.sort(key=lambda o: o[:2])
    return [(o[2] + (u" (up)" if o[0] == 0 else u" (down)"), o[3]) for o in out]


def place(doc, ref, sym, direction):
    return doc.FamilyCreate.NewFamilyInstance(ref, DB.XYZ.Zero, direction, sym)


def host_on_line(index):
    def attach(doc, view, ref_line, sym, direction):
        faces = line_faces(doc, ref_line)
        if index >= len(faces):
            raise BuildError(u"the reference line offers {} usable faces".format(len(faces)))
        log(u"    {}".format(faces[index][0]))
        return place(doc, faces[index][1], sym, direction)
    return attach


def align_to_line(pin):
    def attach(doc, view, ref_line, sym, direction):
        inst = place(doc, base_level(doc).GetPlaneReference(), sym, direction)
        doc.Regenerate()
        kinds = DB.FamilyInstanceReferenceType
        curve = ref_line.GeometryCurve
        doc.FamilyCreate.NewAlignment(view, curve.Reference, list(inst.GetReferences(kinds.CenterFrontBack))[0])
        if pin:
            doc.FamilyCreate.NewAlignment(view, curve.GetEndPointReference(0),
                                          list(inst.GetReferences(kinds.CenterLeftRight))[0])
        return inst
    return attach


HINGE_WAYS = [("hosted on the line, plane 1", host_on_line(0)), ("hosted on the line, plane 2", host_on_line(1)),
              ("hosted on the line, plane 3", host_on_line(2)), ("hosted on the line, plane 4", host_on_line(3)),
              ("aligned to the line, end pinned", align_to_line(True)),
              ("aligned to the line", align_to_line(False))]


def draw_hinge(doc, sym, attach):
    """Reference line from the origin at the labeled angle, with the nested part on it."""
    a = math.radians(pt.HINGE_START)
    direction = DB.XYZ(math.cos(a), math.sin(a), 0)
    view = plan_view(doc)
    line = doc.FamilyCreate.NewModelCurve(DB.Line.CreateBound(DB.XYZ.Zero, direction * (4.0 / 12)),
                                          sketch(doc, DB.XYZ.BasisZ, DB.XYZ.Zero))
    line.ChangeToReferenceLine()
    doc.Regenerate()
    front, side = plane_of(doc, "Y"), plane_of(doc, "X")
    for rp in (front, side):         # keep the hinge point on the axis
        try:
            doc.FamilyCreate.NewAlignment(view, line.GeometryCurve.GetEndPointReference(0), rp.GetReference())
        except Exception as ex:
            log(u"    hinge point not locked to a center plane ({})".format(reason(ex)))
    r = 2.0 / 12
    arc = DB.Arc.Create(DB.XYZ(r, 0, 0), direction * r, DB.XYZ(r * math.cos(a / 2), r * math.sin(a / 2), 0))
    dim = doc.FamilyCreate.NewAngularDimension(view, arc, front.GetReference(), line.GeometryCurve.Reference)
    dim.FamilyLabel = fam_param(doc, "Hinge Angle")
    doc.Regenerate()
    inst = attach(doc, view, line, sym, direction)
    doc.Regenerate()
    names = FLAGS + ("Finish",)
    if inst.LookupParameter("Hinge Angle") is not None:      # the nested hinge turns by the same angle
        names += ("Hinge Angle",)
    pass_down(doc, inst, names)
    return inst


def hinge_error(doc, inst_id):
    """Turns the hinge there and back. Returns None, or what went wrong."""
    steps = [60, 15, 30, 45, 75, 90, 105, 120, 135, 150, 165, 90, 15, 60]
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


def build_hinge(template, name, child, child_name):
    """A new family holding the child on a working hinge. Tries each way in a fresh document."""
    log(u"Hinge: {}".format(name))
    for way, attach in HINGE_WAYS:
        log(u"  trying: {}".format(way))
        doc = new_family(template, name, True)
        try:
            sym = load_into(child, doc, child_name)
            with Change(doc, "Hinge parameters"):
                add_common(doc)
                add_param(doc, "Hinge Angle", DB.SpecTypeId.Angle, DB.GroupTypeId.Constraints, True,
                          math.radians(pt.HINGE_START))
            with Change(doc, "Draw the hinge"):
                inst_id = draw_hinge(doc, sym, attach).Id
            bad = hinge_error(doc, inst_id)
        except Exception as ex:
            bad = reason(ex)
        if bad is None:
            check(True, u"{} turns 15 to 165 degrees and back".format(name), way)
            return doc
        log(u"    didn't work: {}".format(bad))
        close(doc)
    check(False, u"{} turns".format(name), u"none of the {} ways worked".format(len(HINGE_WAYS)))
    raise BuildError(u"No hinge method worked in this Revit")


# ---- the P-trap ---------------------------------------------------------------------------------
def add_parameters(doc):
    S, G = DB.SpecTypeId, DB.GroupTypeId
    yes = S.Boolean.YesNo
    size, tube_length = pt.TYPES[0][1:]
    add_param(doc, "Trap Swing", S.Angle, G.Geometry, True, 0.0)
    add_param(doc, "Arm Length", S.Length, G.Geometry, True, 6.0 / 12)
    add_param(doc, "Arm Out of Range", yes, G.Geometry, True)
    add_param(doc, "Swing Out of Range", yes, G.Geometry, True)
    for n, v in (("Tube Size", pt.SIZES[size]["od"]), ("Tube Length", tube_length),
                 ("Min Insertion", pt.MIN_INSERTION), ("Arm Min", pt.ARM_MIN), ("Bend Radius", pt.BEND_R)):
        add_param(doc, n, S.Length, G.Constraints, False, v / 12.0)
    add_param(doc, "Arm Max", S.Length, G.Constraints, False)
    for n, v in (("Swing Limit", pt.SIZES[size]["limit"]), ("Square Angle", 90.0)):
        add_param(doc, n, S.Angle, G.Constraints, False, math.radians(v))
    add_param(doc, "Large Size", yes, G.Visibility, False, 0)
    add_param(doc, "Small Size", yes, G.Visibility, False)
    add_param(doc, "Finish", S.Reference.Material, G.Materials, False)
    for n, spec in (("Arm Used", S.Length), ("Arm Straight", S.Length), ("Swing Used", S.Angle),
                    ("Hinge Angle", S.Angle)):
        add_param(doc, n, spec, G.Data, True)
    for n, f in pt.FORMULAS:
        try:
            doc.FamilyManager.SetFormula(fam_param(doc, n), f)
        except Exception as ex:
            raise BuildError(u"Formula for '{}' refused: {}".format(n, reason(ex)))


def add_chrome(doc):
    mat_id = DB.Material.Create(doc, "Chrome, Polished")
    mat = doc.GetElement(mat_id)
    mat.Color = DB.Color(200, 205, 210)
    mat.Shininess, mat.Smoothness = 128, 100
    doc.FamilyManager.Set(fam_param(doc, "Finish"), mat_id)


def wall_ring(doc, outline):
    """Revolves a (radius, x) outline around the arm centerline."""
    return doc.FamilyCreate.NewRevolution(
        True, loops(loop([P(x, 0, rad) for rad, x in outline])), sketch(doc, DB.XYZ.BasisY, DB.XYZ.Zero),
        DB.Line.CreateBound(P(-10, 0, 0), P(10, 0, 0)), 0.0, 2 * math.pi)


def add_arm(doc):
    """Straight arm and flange. Returns the ring that carries the outlet connector."""
    away = DB.XYZ(-1, 0, 0)
    for size in ("small", "large"):
        r, ri = pt.circle_radii(size)
        arm = doc.FamilyCreate.NewExtrusion(
            True, loops(circle(DB.XYZ.Zero, r, DB.XYZ.BasisY, DB.XYZ.BasisZ),
                        circle(DB.XYZ.Zero, ri, DB.XYZ.BasisY, DB.XYZ.BasisZ)),
            sketch(doc, away, DB.XYZ.Zero), (6.0 - pt.BEND_R) / 12)
        drive(doc, arm.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Arm Straight")
        finish_form(doc, arm, size)
        finish_form(doc, wall_ring(doc, pt.flange(size)), size)
    return finish_form(doc, wall_ring(doc, pt.outlet_seat()))


def slide_by_dimension(doc, view, inst, wall):
    refs = DB.ReferenceArray()
    refs.Append(wall.GetReference())
    refs.Append(list(inst.GetReferences(DB.FamilyInstanceReferenceType.CenterLeftRight))[0])
    line = DB.Line.CreateBound(P(-6, 4, 0), P(0, 4, 0))
    doc.FamilyCreate.NewLinearDimension(view, line, refs).FamilyLabel = fam_param(doc, "Arm Used")


def slide_by_plane(doc, view, inst, wall):
    plane = doc.FamilyCreate.NewReferencePlane(P(-6, -6, 0), P(-6, 6, 0), DB.XYZ.BasisZ, view)
    refs = DB.ReferenceArray()
    refs.Append(wall.GetReference())
    refs.Append(plane.GetReference())
    line = DB.Line.CreateBound(P(-6, 4, 0), P(0, 4, 0))
    doc.FamilyCreate.NewLinearDimension(view, line, refs).FamilyLabel = fam_param(doc, "Arm Used")
    doc.Regenerate()
    doc.FamilyCreate.NewAlignment(view, plane.GetReference(),
                                  list(inst.GetReferences(DB.FamilyInstanceReferenceType.CenterLeftRight))[0])


SLIDE_WAYS = [("dimension to the elbow", slide_by_dimension), ("plane, elbow aligned to it", slide_by_plane)]


def set_values(doc, step, **values):
    """Sets family values: arm (inches), swing (degrees)."""
    fm = doc.FamilyManager
    with Change(doc, step):
        if "arm" in values:
            fm.Set(fam_param(doc, "Arm Length"), values["arm"] / 12.0)
        if "swing" in values:
            fm.Set(fam_param(doc, "Trap Swing"), math.radians(values["swing"]))


def slide_error(doc, inst_id, tube_length):
    for arm in pt.arm_steps(tube_length) + [6.0]:
        set_values(doc, "Slide arm to {}".format(arm), arm=arm)
        x = inch(doc.GetElement(inst_id).GetTransform().Origin)
        want = (-pt.arm_used(arm, tube_length), 0, 0)
        if gap(x, want) > TOL:
            return u"arm {}: elbow at {}, expected {}".format(arm, show(x), show(want))
    return None


def add_elbow_instance(doc, sym):
    wall, view = plane_of(doc, "X"), plan_view(doc)
    log(u"Arm slide")
    for way, attach in SLIDE_WAYS:
        inst_id = None
        try:
            with Change(doc, "Place the elbow"):
                inst = doc.FamilyCreate.NewFamilyInstance(base_level(doc).GetPlaneReference(), P(-6, 0, 0),
                                                          DB.XYZ.BasisX, sym)
                doc.Regenerate()
                attach(doc, view, inst, wall)
                pass_down(doc, inst, FLAGS + ("Finish", "Hinge Angle"))
                try:                 # keep it on the arm centerline
                    front = list(inst.GetReferences(DB.FamilyInstanceReferenceType.CenterFrontBack))[0]
                    doc.FamilyCreate.NewAlignment(view, plane_of(doc, "Y").GetReference(), front)
                except Exception as ex:
                    log(u"    elbow not locked to the centerline ({})".format(reason(ex)))
                inst_id = inst.Id
            bad = slide_error(doc, inst_id, pt.TYPES[0][2])
        except Exception as ex:
            bad = reason(ex)
        if bad is None:
            check(True, u"Arm slides and stops at both limits", way)
            return inst_id
        log(u"  {}: didn't work: {}".format(way, bad))
        if inst_id is not None and doc.GetElement(inst_id) is not None:
            with Change(doc, "Remove the elbow"):
                doc.Delete(inst_id)
    check(False, u"Arm slides", u"no way worked")
    raise BuildError(u"The arm length can't drive the elbow in this Revit")


def planar_faces(geo, transform, use_symbol):
    """(origin, normal, face) in family coordinates, through every nested level."""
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
                    out.append((transform.OfPoint(f.Origin), transform.OfVector(f.FaceNormal), f))
    return out


def is_seat(face, seat):
    return abs(face.Area * 144.0 - pt.ring_area(seat)) < 0.01


def geometry(element):
    opts = DB.Options()
    opts.ComputeReferences = True
    return element.get_Geometry(opts) or []


def set_connector_size(doc, conn):
    p = conn.get_Parameter(DB.BuiltInParameter.CONNECTOR_DIAMETER)
    try:
        drive(doc, p, "Tube Size")
        return
    except Exception:
        pass
    if doc.FamilyManager.get_Parameter("Tube Radius") is None:
        add_param(doc, "Tube Radius", DB.SpecTypeId.Length, DB.GroupTypeId.Constraints, False)
        doc.FamilyManager.SetFormula(fam_param(doc, "Tube Radius"), "Tube Size / 2")
    drive(doc, conn.get_Parameter(DB.BuiltInParameter.CONNECTOR_RADIUS), "Tube Radius")


def try_connector(doc, faces, name, want, axis):
    """Puts a pipe connector on the first face Revit accepts, centered on its round edge."""
    for i, face in enumerate(faces):
        for loop_ in face.EdgeLoops:
            edge = list(loop_)[0]
            try:
                with Change(doc, "Connector: " + name):
                    conn = DB.ConnectorElement.CreatePipeConnector(doc, DB.Plumbing.PipeSystemType.Sanitary,
                                                                   face.Reference, edge)
                    set_connector_size(doc, conn)
                    cid = conn.Id
                conn = doc.GetElement(cid)
                got, z = inch(conn.Origin), conn.CoordinateSystem.BasisZ
                if gap(got, want) <= TOL and z.DotProduct(axis) > 0.999:
                    log(u"  {} connector: face {}".format(name, i + 1))
                    return cid
                log(u"    {} connector landed at {}, expected {}".format(name, show(got), show(want)))
                with Change(doc, "Remove connector"):
                    doc.Delete(cid)
            except Exception as ex:
                log(u"    {} connector, face {}: {}".format(name, i + 1, reason(ex)))
    return None


def add_connectors(doc, seat, elbow_id):
    log(u"Connectors")
    set_values(doc, "Start pose", arm=6.0, swing=0.0)
    into_wall = [f for o, n, f in planar_faces(geometry(seat), DB.Transform.Identity, False)
                 if n.X > 0.999 and is_seat(f, pt.SEAT_OUT)]
    outlet = try_connector(doc, into_wall, "outlet", (0, 0, 0), DB.XYZ.BasisX)
    if not check(outlet is not None, u"Outlet connector placed"):
        raise BuildError(u"The outlet connector can't be placed")
    want = pt.expected("small", pt.TYPES[0][2], 6.0, 0.0)["inlet"]
    elbow = doc.GetElement(elbow_id)
    for use_symbol in (True, False):
        tops = [f for o, n, f in planar_faces(geometry(elbow), DB.Transform.Identity, use_symbol)
                if n.Z > 0.999 and is_seat(f, pt.SEAT_IN) and f.Reference is not None]
        log(u"  {} faces: {}".format(u"symbol" if use_symbol else u"instance", len(tops)))
        inlet = try_connector(doc, tops, "inlet", want, DB.XYZ.BasisZ)
        if inlet is not None:
            check(True, u"Drain connector placed on the inlet nut")
            return outlet, inlet
    check(False, u"Drain connector placed on the inlet nut")
    raise BuildError(u"The drain connector can't be placed on the swinging part")


def add_types(doc):
    fm = doc.FamilyManager
    with Change(doc, "Add sizes"):
        for i, (name, size, tube_length) in enumerate(pt.TYPES):
            if i == 0:
                fm.RenameCurrentType(name)
            else:
                fm.NewType(name)
            fm.Set(fam_param(doc, "Large Size"), 1 if size == "large" else 0)
            fm.Set(fam_param(doc, "Tube Size"), pt.SIZES[size]["od"] / 12.0)
            fm.Set(fam_param(doc, "Tube Length"), tube_length / 12.0)
            fm.Set(fam_param(doc, "Swing Limit"), math.radians(pt.SIZES[size]["limit"]))


# ---- self-test ----------------------------------------------------------------------------------
def pose_error(got, normal, want, name):
    if gap(got, want) > TOL:
        return u"{}: drain at {}, expected {}".format(name, show(got), show(want))
    if normal.Z < 0.999:
        return u"{}: drain connector isn't pointing up".format(name)
    return None


def flex_family(doc, ids):
    """Every type through its whole swing at each arm length, then back to the start."""
    fm = doc.FamilyManager
    outlet, inlet = ids
    by_name = dict((t.Name, t) for t in fm.Types)
    log(u"Flex test in the family")
    full = set()
    for name, size, tube_length in pt.TYPES:
        # every swing once per size; the longer tubes only differ in reach, so they get the ends and the middle
        swings = pt.swing_steps(size) if size not in full else [0.0, pt.SIZES[size]["limit"], -pt.SIZES[size]["limit"]]
        full.add(size)
        with Change(doc, "Switch type"):
            fm.CurrentType = by_name[name]
        before, bad, count = len(warnings), [], 0
        poses = [(a, s) for a in pt.arm_steps(tube_length) for s in swings] + [(6.0, 0.0)]
        for arm, swing in poses:
            count += 1
            label = u"arm {}, swing {}".format(arm, swing)
            try:
                set_values(doc, "Flex", arm=arm, swing=swing)
                want = pt.expected(size, tube_length, arm, swing)
                c = doc.GetElement(inlet)
                err = pose_error(inch(c.Origin), c.CoordinateSystem.BasisZ, want["inlet"], label)
                o = doc.GetElement(outlet)
                if err is None and gap(inch(o.Origin), (0, 0, 0)) > TOL:
                    err = u"{}: the outlet connector moved".format(label)
                if err is None and abs(c.Radius * 24 - pt.SIZES[size]["od"]) > TOL:
                    err = u"{}: drain connector size is {:.3f}".format(label, c.Radius * 24)
                t = fm.CurrentType
                flags = [bool(t.AsInteger(fam_param(doc, n))) for n in ("Arm Out of Range", "Swing Out of Range")]
                if err is None and flags != [want["arm_flag"], want["swing_flag"]]:
                    err = u"{}: out-of-range boxes are {}".format(label, flags)
            except Exception as ex:
                err = u"{}: {}".format(label, reason(ex))
            if err:
                bad.append(err)
        check(not bad, u"{}: {} poses".format(name, count),
              u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u"")
        check(len(warnings) == before, u"{}: no Revit warnings".format(name),
              u"" if len(warnings) == before else warnings[before][1])
    with Change(doc, "Back to the first type"):
        fm.CurrentType = by_name[pt.TYPES[0][0]]


def connectors_of(inst):
    try:
        return list(inst.MEPModel.ConnectorManager.Connectors)
    except Exception:
        return []


def test_in_project(doc, label):
    """Loads the family into a new empty project and places every type in three poses side by side."""
    log(u"Project test: {}".format(label))
    project = app.NewProjectDocument(DB.UnitSystem.Imperial)
    open_docs.append(project)
    before = len(warnings)
    fam = doc.LoadFamily(project)
    check(fam.FamilyPlacementType == DB.FamilyPlacementType.OneLevelBased, u"{}: not hosted".format(label),
          unicode(fam.FamilyPlacementType))
    symbols = dict((project.GetElement(i).get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString(),
                    project.GetElement(i)) for i in fam.GetFamilySymbolIds())
    levels = sorted(DB.FilteredElementCollector(project).OfClass(DB.Level), key=lambda v: abs(v.Elevation))
    placed = []
    with Change(project, "Place traps"):
        level = levels[0] if levels else DB.Level.Create(project, 0.0)
        for row, (name, size, tube_length) in enumerate(pt.TYPES):
            sym = symbols[name]
            sym.Activate()
            for col, (arm, swing) in enumerate([(6.0, 0.0), (99.0, 65.0), (3.0, -999.0)]):
                swing = max(swing, -pt.SIZES[size]["limit"])
                at = DB.XYZ(col * 3.0, row * 3.0, level.Elevation)
                inst = project.Create.NewFamilyInstance(at, sym, level, DB.Structure.StructuralType.NonStructural)
                inst.LookupParameter("Arm Length").Set(arm / 12.0)
                inst.LookupParameter("Trap Swing").Set(math.radians(swing))
                placed.append((inst.Id, at, size, tube_length, arm, swing, name))
    bad = []
    for iid, at, size, tube_length, arm, swing, name in placed:
        want = pt.expected(size, tube_length, arm, swing)
        tag = u"{}, arm {}, swing {}".format(name, arm, swing)
        spots = [(tuple(12 * v for v in ((c.Origin - at).X, (c.Origin - at).Y, (c.Origin - at).Z)),
                  c.CoordinateSystem.BasisZ) for c in connectors_of(project.GetElement(iid))]
        if len(spots) != 2:
            bad.append(u"{}: {} connectors".format(tag, len(spots)))
            continue
        spots.sort(key=lambda s: gap(s[0], (0, 0, 0)))
        err = pose_error(spots[1][0], spots[1][1], want["inlet"], tag)
        if gap(spots[0][0], (0, 0, 0)) > TOL or spots[0][1].X < 0.999:
            err = err or u"{}: outlet connector at {}".format(tag, show(spots[0][0]))
        if err:
            bad.append(err)
    check(not bad, u"{}: {} placed traps, each with its own pose".format(label, len(placed)),
          u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u"")
    check(len(warnings) == before, u"{}: no Revit warnings".format(label),
          u"" if len(warnings) == before else warnings[before][1])
    close(project)


def save_as(doc, path):
    opts = DB.SaveAsOptions()
    opts.OverwriteExistingFile = True
    doc.SaveAs(path, opts)


def run():
    """Builds, tests and saves. Returns the family's path, or None when nothing was saved."""
    template = find_template()
    if template is None:
        raise BuildError(u"Can't find 'Generic Model.rft' under {}".format(app.FamilyTemplatePath))
    log(u"Template: {}".format(template))
    u = build_u(template)
    hinge = build_hinge(template, "CI P-Trap Hinge", u, "CI P-Trap U")
    elbow = build_hinge_elbow(template, hinge)
    doc = new_family(template, "P-Trap", False)
    sym = load_into(elbow, doc, "CI P-Trap Elbow")
    with Change(doc, "Parameters"):
        add_parameters(doc)
        add_chrome(doc)
    with Change(doc, "Arm and flange"):
        seat_id = add_arm(doc).Id
    elbow_id = add_elbow_instance(doc, sym)
    ids = add_connectors(doc, doc.GetElement(seat_id), elbow_id)
    add_types(doc)
    flex_family(doc, ids)
    path = os.path.join(FOLDER, FAMILY_NAME + ".rfa")
    save_as(doc, path)
    log(u"Saved: {}".format(path))
    test_in_project(doc, u"Generic Model")
    # what Chris does next by hand, on a throwaway copy
    save_as(doc, os.path.join(temp, "Category test.rfa"))
    with Change(doc, "Switch category"):
        doc.OwnerFamily.FamilyCategory = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_PlumbingFixtures)
    test_in_project(doc, u"Saved as Plumbing Fixture")
    return path


def build_hinge_elbow(template, hinge):
    doc = build_hinge(template, "CI P-Trap Elbow", hinge, "CI P-Trap Hinge")
    add_elbow(doc)
    return doc


def write_report(error):
    passed = len([r for r in results if r[0]])
    head = [u"P-TRAP BUILDER {}  {}".format(BUILD, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")),
            u"Revit {} ({})".format(app.VersionNumber, app.VersionBuild),
            u"{} of {} checks passed".format(passed, len(results))]
    if error:
        head.append(u"STOPPED: " + error)
    tail = [u"", u"Revit messages ({}):".format(len(warnings))]
    tail += [u"  [{}] {}".format(s, t) for s, t in warnings[:60]]
    path = os.path.join(FOLDER, "P-Trap report {}.txt".format(datetime.datetime.now().strftime("%Y%m%d %H%M%S")))
    with open(path, "wb") as f:
        f.write(u"\r\n".join(head + [u""] + lines + tail).encode("utf-8"))
    return path


if ui.message(u"Build and test the P-trap family?",
              u"Revit will be busy for a few minutes. Your open model is not touched.\n"
              u"The family and a report go to {}".format(FOLDER), buttons=[u"Build", u"Cancel"]) != u"Build":
    ui.stop(u"Nothing was built")
if not os.path.isdir(FOLDER):
    os.makedirs(FOLDER)
temp = tempfile.mkdtemp(prefix="ci-ptrap-")
error, saved = None, None
try:
    saved = run()
except BuildError as ex:
    error = unicode(ex)
except Exception as ex:
    error = reason(ex)
    log(traceback.format_exc())
finally:
    for d in list(reversed(open_docs)):
        close(d)
    shutil.rmtree(temp, ignore_errors=True)
report = write_report(error)

passed = len([r for r in results if r[0]])
good = saved is not None and error is None and passed == len(results)
if good:
    head, body = u"The P-trap family is built and passed all {} checks".format(passed), saved
elif error:
    head, body = u"The P-trap build stopped", u"{}\nSend Claude the report.".format(error)
else:
    head = u"{} of {} checks passed".format(passed, len(results))
    body = u"Don't use the family yet. Send Claude the report."
if int(app.VersionNumber) > 2024 and saved:
    body += u"\nBuilt in Revit {}: it won't open in 2024.".format(app.VersionNumber)
if ui.message(head, body, kind="ok" if good else "warn", buttons=[u"Open Report", u"OK"]) == u"Open Report":
    ui.open_path(report)
