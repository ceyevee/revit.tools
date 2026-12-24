# -*- coding: utf-8 -*-
"""More for the Dev buttons that build families, on top of ci_famkit: solids in any direction, diameters and sides that
follow a parameter, and nested parts placed by labeled distances along all three axes. First used by the Shower Builder.

Not proven in Revit yet (2026-12-24): labeled diameters, solids aligned to planes, parts on labeled level planes. So each
is tried in several ways and tested on the spot, and sizes have a last way that always works: one solid for every step."""
import math

from pyrevit import DB
from ci_famkit import (
    add_param, attempt, BuildError, Change, circle, drive, fam_param, front_view, gap, geometry, inch, label_distance, lock,
    log, log_lines, loop, loops, new_plane, NOT_A_REFERENCE, P, place, place_flat, plan_view, planar_faces, plane_of, planes_of,
    reason, remove, set_reference, show, sketch, TOL, warnings)

LENGTH, YESNO = DB.SpecTypeId.Length, DB.SpecTypeId.Boolean.YesNo
X, Y, Z = DB.XYZ.BasisX, DB.XYZ.BasisY, DB.XYZ.BasisZ
OUT, DOWN = DB.XYZ(0, -1, 0), DB.XYZ(0, 0, -1)
DATUM = 60.0             # a plane this far below a part, so distances up and down never reach 0


# ---- solids -------------------------------------------------------------------------------------
def rod(doc, start, way, u, v, length, radius):
    """Round bar from start along way (inches)."""
    return doc.FamilyCreate.NewExtrusion(True, loops(circle(start, radius, u, v)), sketch(doc, way, start), length / 12.0)


def block(doc, start, way, points, length):
    """Straight sided bar along way through points."""
    return doc.FamilyCreate.NewExtrusion(True, loops(loop(points)), sketch(doc, way, start), length / 12.0)


def spun(doc, outline, start, way, side):
    """Revolves a (radius, along) outline around the line from start along way. side: any direction square to way."""
    points = [start + side * (r / 12.0) + way * (a / 12.0) for r, a in outline]
    axis = DB.Line.CreateBound(start - way, start + way)
    return doc.FamilyCreate.NewRevolution(True, loops(loop(points)), sketch(doc, side.CrossProduct(way), start), axis,
                                          0.0, 2 * math.pi)


def path(pieces, to_point):
    """Revit curves of [(a, b)] and [(a, b, middle)] pieces."""
    return [DB.Line.CreateBound(to_point(p[0]), to_point(p[1])) if len(p) == 2 else
            DB.Arc.Create(to_point(p[0]), to_point(p[1]), to_point(p[2])) for p in pieces]


def pipe(doc, curves, normal, radius):
    """Solid round bar along curves in the plane with that normal."""
    along = DB.CurveArray()
    for c in curves:
        along.Append(c)
    profile = doc.Application.Create.NewCurveLoopsProfile(loops(circle(DB.XYZ.Zero, radius, X, Y)))
    return doc.FamilyCreate.NewSweep(True, along, sketch(doc, normal, curves[0].GetEndPoint(0)), profile, 0,
                                     DB.ProfilePlaneLocation.Start)


# ---- faces --------------------------------------------------------------------------------------
def flat_faces(element, use_symbol=True, at=None):
    """[(center in inches, direction, area in square inches)]"""
    at = at or DB.XYZ.Zero
    return [(inch(o - at), (n.X, n.Y, n.Z), f.Area * 144.0)
            for o, n, f in planar_faces(geometry(element), DB.Transform.Identity, use_symbol)]


def has_face(found, point, way, area, is_round):
    """Whether one of the faces is there. A round one is known by its center, any other by its plane and area."""
    for o, n, a in found:
        if sum(i * j for i, j in zip(n, way)) < 0.999 or area is not None and abs(a - area) > 0.005 * area + 0.001:
            continue
        off = gap(o, point) if is_round else abs(sum((i - j) * k for i, j, k in zip(o, point, way)))
        if off <= TOL:
            return True
    return False


# ---- sizes that follow a parameter --------------------------------------------------------------
def add_formula(doc, name, formula, spec=None):
    """A calculated parameter, once."""
    if doc.FamilyManager.get_Parameter(name) is None:
        add_param(doc, name, spec or LENGTH, DB.GroupTypeId.Data, True)
        doc.FamilyManager.SetFormula(fam_param(doc, name), formula)
    return name


def current(doc, name):
    """The value of a length now, in inches."""
    return doc.FamilyManager.CurrentType.AsDouble(fam_param(doc, name)) * 12.0


def sketch_arc(form):
    return list(list(form.Sketch.Profile)[0])[0].Reference


def solid_edge(form):
    for _, _, face in planar_faces(geometry(form), DB.Transform.Identity, True):
        for edges in face.EdgeLoops:
            for edge in edges:
                if isinstance(edge.AsCurve(), DB.Arc):
                    return edge.Reference
    raise BuildError(u"the solid has no round edge")


def labeled_round(arc_of, by_radius):
    """A full circle, sized by a labeled radius or diameter."""
    def make(doc, view, name, start, way, u, v, length):
        size = current(doc, name)
        ring = DB.CurveArray()
        ring.Append(DB.Arc.Create(start, size / 24.0, 0.0, 2 * math.pi, u, v))
        form = doc.FamilyCreate.NewExtrusion(True, loops(ring), sketch(doc, way, start), length / 12.0)
        doc.Regenerate()
        spot = start + (u + v) * (size / 24.0 * math.sqrt(0.5))
        if by_radius:
            add_formula(doc, name + " Radius", name + " / 2")
            doc.FamilyCreate.NewRadialDimension(view, arc_of(form), spot).FamilyLabel = fam_param(doc, name + " Radius")
        else:
            doc.FamilyCreate.NewDiameterDimension(view, arc_of(form), spot).FamilyLabel = fam_param(doc, name)
        doc.Regenerate()
        return form
    return make


ROUND_WAYS = [(u"labeled diameter", labeled_round(sketch_arc, False)), (u"labeled radius", labeled_round(sketch_arc, True)),
              (u"labeled diameter on its edge", labeled_round(solid_edge, False)),
              (u"labeled radius on its edge", labeled_round(solid_edge, True))]


def aligned_box(doc, thick, left, right, bottom, top):
    """A plate on the wall (y 0 to -thick). Each side is (where, parameter): left and right follow it as the ends of the
    solid, bottom and top by locking their face to a labeled plane. No parameter: that side stays."""
    view = front_view(doc)
    x, points = left[0], [(0, bottom[0]), (-thick, bottom[0]), (-thick, top[0]), (0, top[0])]
    form = doc.FamilyCreate.NewExtrusion(True, loops(loop([P(0, y, z) for y, z in points])), sketch(doc, X, DB.XYZ.Zero),
                                         right[0] / 12.0)
    if x:
        form.get_Parameter(DB.BuiltInParameter.EXTRUSION_START_PARAM).Set(x / 12.0)
    for (_, name), which in ((right, DB.BuiltInParameter.EXTRUSION_END_PARAM), (left, DB.BuiltInParameter.EXTRUSION_START_PARAM)):
        if name:
            drive(doc, form.get_Parameter(which), name)
    doc.Regenerate()
    moving = [(z, name, way) for (z, name), way in ((bottom, -1), (top, 1)) if name]
    if moving:
        if doc.FamilyManager.get_Parameter("Datum") is None:
            add_param(doc, "Datum", LENGTH, DB.GroupTypeId.Data, True, DATUM / 12.0)
        base = new_plane(doc, view, P(-1, 0, -DATUM), P(1, 0, -DATUM), Y)
        base.Pinned = True
        set_reference(base, NOT_A_REFERENCE)
    for n, (z, name, way) in enumerate(moving):
        plane = new_plane(doc, view, P(-1, 0, z), P(1, 0, z), Y)
        set_reference(plane, NOT_A_REFERENCE)
        label_distance(doc, view, base.GetReference(), plane.GetReference(),
                       DB.Line.CreateBound(P(-9 - n, 0, -DATUM), P(-9 - n, 0, z)),
                       add_formula(doc, name + (" Over Datum" if way > 0 else " Bottom Over Datum"),
                                   "Datum {} {}".format("+" if way > 0 else "-", name)))
        face = [f.Reference for o, d, f in planar_faces(geometry(form), DB.Transform.Identity, True)
                if d.Z * way > 0.999 and abs(o.Z * 12 - z) < TOL]
        if not face or not lock(doc, view, plane.GetReference(), face[0], u"side of the plate"):
            raise BuildError(u"the side of the plate can't be locked to its plane")
    doc.Regenerate()
    return form


def one_foot(doc):
    """A formula can't start from a bare number of inches without knowing the family's units: a length to multiply."""
    if doc.FamilyManager.get_Parameter("One Foot") is None:
        add_param(doc, "One Foot", LENGTH, DB.GroupTypeId.Data, True, 1.0)
    return "One Foot"


def size_error(doc, name, form_id, face_at, sizes):
    """Changes the size there and back. None, or what went wrong."""
    first, before = current(doc, name), len(warnings)
    for size in list(sizes) + [first]:
        with Change(doc, u"Size {} {}".format(name, size)):
            doc.FamilyManager.Set(fam_param(doc, name), size / 12.0)
        if not has_face(flat_faces(doc.GetElement(form_id)), *face_at(size)):
            return u"at {} the solid isn't that size, or moved".format(size)
    return warnings[before][1] if len(warnings) > before else None


def adjustable(doc, name, box, ways, face_at, sizes, steps, one):
    """A solid whose size follows the parameter name and that shows while box is on. Tries each way, then one solid for
    every step. ways: [(title, function that draws it)]. face_at(size): the arguments of has_face. one(size): draws the
    solid at one fixed size. Returns (the solids, True when any size works)."""
    first = doc.FamilyManager.CurrentType.AsDouble(fam_param(doc, name))
    for title, make in ways:
        form_id, had, bad = None, planes_of(doc), None
        try:
            with Change(doc, u"Draw {}: {}".format(name, title)):
                form = make()
                drive(doc, form.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM), box)
                form_id = form.Id
            bad = size_error(doc, name, form_id, face_at, sizes)
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            log(u"  {}: {}".format(name, title))
            return [doc.GetElement(form_id)], True
        log(u"    {}, {}: didn't work: {}".format(name, title, bad))
        remove(doc, [form_id] + [i for u, i in planes_of(doc).items() if u not in had])
        with Change(doc, u"Back to the first size"):
            doc.FamilyManager.Set(fam_param(doc, name), first)
    low, high, step = steps
    count = int(round((high - low) / step)) + 1
    log(u"  {}: one solid for each {}\" from {} to {}".format(name, step, low, high))
    out = []
    with Change(doc, u"Draw {} in steps".format(name)):
        foot = one_foot(doc)
        for n in range(count):
            size = low + n * step
            tests = [box]
            if n:
                tests.append("not({} < {:.6f} * {})".format(name, (size - step / 2) / 12.0, foot))
            if n < count - 1:
                tests.append("{} < {:.6f} * {}".format(name, (size + step / 2) / 12.0, foot))
            form = one(size)
            drive(doc, form.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM),
                  add_formula(doc, u"{} {} Step {}".format(box, name, n + 1), "and({})".format(", ".join(tests)), YESNO))
            out.append(form)
    return out, False


def round_solid(doc, name, box, start, way, u, v, length, sizes, steps):
    """Round bar whose diameter follows name."""
    view = front_view if abs(way.Y) > 0.5 else plan_view
    back = way * -1.0
    return adjustable(
        doc, name, box, [(t, lambda m=m: m(doc, view(doc), name, start, way, u, v, length)) for t, m in ROUND_WAYS],
        lambda size: (inch(start), (back.X, back.Y, back.Z), math.pi * size * size / 4.0, True), sizes, steps,
        lambda size: rod(doc, start, way, u, v, length, size / 2.0))


def square_solid(doc, name, box, thick, sizes, steps):
    """Square plate on the wall whose side follows name, centered on the origin."""
    def make():
        half = add_formula(doc, name + " Half", name + " / 2")
        minus = add_formula(doc, name + " Minus Half", "-1 * {} / 2".format(name))
        h = current(doc, name) / 2.0
        return aligned_box(doc, thick, (-h, minus), (h, half), (-h, half), (h, half))

    def one(size):
        h = size / 2.0
        return block(doc, DB.XYZ.Zero, OUT, [P(-h, 0, -h), P(h, 0, -h), P(h, 0, h), P(-h, 0, h)], thick)
    return adjustable(doc, name, box, [(u"sides locked to planes", make)],
                      lambda size: ((0, -thick, 0), (0, -1, 0), size * size, False), sizes, steps, one)


# ---- nested parts, placed by labeled distances --------------------------------------------------
def pinned_level(doc, z):
    """A level plane that never moves."""
    try:
        view = front_view(doc)
    except BuildError as ex:         # the parts can still go up and down by their offset
        log(u"  {}".format(reason(ex)))
        view = plan_view(doc)
    plane = new_plane(doc, view, P(-1, 0, z), P(1, 0, z), Y)
    plane.Pinned = True
    if not set_reference(plane, NOT_A_REFERENCE):
        raise BuildError(u"a helper plane stays a reference")
    return plane


def moving_plane(doc, base, axis, at, name, end=1, side=0):
    """A plane held by a labeled distance from a parallel one. axis: X (upright) or Z (level). end: 1 or -1, the order of
    its ends sets which side it faces. side: where the dimension goes, so they don't pile up."""
    o = inch(base.GetPlane().Origin)
    if axis == "X":
        view, ends, cut = plan_view(doc), (P(at, -end, 0), P(at, end, 0)), None
        line = DB.Line.CreateBound(P(o[0], 9 + side, 0), P(at, 9 + side, 0))
    else:
        view, ends, cut = front_view(doc), (P(-end, 0, at), P(end, 0, at)), Y
        line = DB.Line.CreateBound(P(-9 - side, 0, o[2]), P(-9 - side, 0, at))
    plane = new_plane(doc, view, ends[0], ends[1], cut)
    label_distance(doc, view, base.GetReference(), plane.GetReference(), line, name)
    if not set_reference(plane, NOT_A_REFERENCE):
        raise BuildError(u"a helper plane stays a reference")
    return plane


def on_level(end):
    def put(doc, base, sym, spot, name, direction):
        plane = moving_plane(doc, base, "Z", spot[2], name, end)
        return place(doc, plane.GetReference(), sym, direction, P(*spot))
    return put


def on_sketch(doc, base, sym, spot, name, direction):
    plane = moving_plane(doc, base, "Z", spot[2], name)
    return place(doc, DB.SketchPlane.Create(doc, plane.Id).GetPlaneReference(), sym, direction, P(*spot))


def by_offset(doc, base, sym, spot, name, direction):
    """No plane at all: the part's own Offset from Host."""
    height = add_formula(doc, name + " Offset", name + " - Below")
    inst = place_flat(doc, sym, P(spot[0], spot[1], 0), direction)
    drive(doc, inst.get_Parameter(DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM), height)
    return inst


LEVEL_WAYS = [(u"on its own level plane", on_level(1)), (u"on its own level plane, other side", on_level(-1)),
              (u"on a sketch plane on its level plane", on_sketch), (u"by its offset", by_offset)]


def hold(doc, inst, base, axis, at, name, by_plane):
    """Keeps the part's center at a labeled distance from a plane, along X or Y."""
    view, o = plan_view(doc), inch(base.GetPlane().Origin)
    if axis == "X":
        ref, line = "CenterLeftRight", (P(o[0], 4, 0), P(at, 4, 0))
        ends = (P(at, -6, 0), P(at, 6, 0))
    else:
        ref, line = "CenterFrontBack", (P(4, o[1], 0), P(4, at, 0))
        ends = (P(-6, at, 0), P(6, at, 0))
    line, center = DB.Line.CreateBound(*line), list(inst.GetReferences(getattr(DB.FamilyInstanceReferenceType, ref)))[0]
    if not by_plane:
        label_distance(doc, view, base.GetReference(), center, line, name)
        return
    plane = new_plane(doc, view, *ends)
    set_reference(plane, NOT_A_REFERENCE)
    label_distance(doc, view, base.GetReference(), plane.GetReference(), line, name)
    if not lock(doc, view, plane.GetReference(), center, u"part to its plane"):
        raise BuildError(u"the part can't be aligned to its plane")


def mount(doc, title, sym, spot, names, bases, direction, passed, start, error):
    """Places a nested part that follows labeled distances. spot: where it is now. names: the lengths for X, Y and Z (Y None:
    it stays). bases: the ids of the planes they are measured from. passed: {its parameter: ours}. start(): puts the
    family back at its start. error(id): moves it around, None or what's wrong. Returns (id, way)."""
    bad = u""
    for level, put in LEVEL_WAYS:
        for how, by_plane in ((u"dimension to the part", False), (u"planes, part aligned to them", True)):
            inst_id, had = None, planes_of(doc)
            way = u"{}, {}".format(level, how)
            try:
                start()
                with Change(doc, "Place " + title):
                    inst = put(doc, doc.GetElement(bases[2]), sym, spot, names[2], direction)
                    for n, axis in enumerate("XY"):
                        if names[n]:
                            hold(doc, inst, doc.GetElement(bases[n]), axis, spot[n], names[n], by_plane)
                    for theirs, ours in sorted(passed.items()):
                        drive(doc, inst.LookupParameter(theirs), ours)
                    inst_id = inst.Id
                bad = error(inst_id)
            except Exception as ex:
                bad = reason(ex)
                log_lines()
            if bad is None:
                return inst_id, way
            log(u"  {}, {}: didn't work: {}".format(title, way, bad))
            remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in had])
    raise BuildError(u"{} can't be placed so that it moves, last: {}".format(title, bad))


def origin_error(inst, spot, direction=None):
    """None when the part is at spot (inches), upright and facing the right way."""
    t = inst.GetTransform()
    if gap(inch(t.Origin), spot) > TOL:
        return u"it is at {}, expected {}".format(show(inch(t.Origin)), show(spot))
    if t.BasisZ.Z < 0.999 or t.BasisX.DotProduct(direction or X) < 0.999:
        return u"it is turned"
    return None


# ---- drag handle that goes up and down ----------------------------------------------------------
def height_line(doc, floor, ends, z, name, own_plane, made):
    """A reference line at z, held by the labeled height name above the plane floor, between two upright planes. Its own
    plane, when it has one, is measured the same way. Puts the ids of what it draws in made, the line's last."""
    view = front_view(doc)
    a, b = [inch(p.GetPlane().Origin)[0] for p in ends]
    if own_plane:
        with Change(doc, "Add the handle's plane"):
            made.append(moving_plane(doc, floor, "Z", z, name, side=3).Id)
    with Change(doc, "Add the handle"):
        try:
            on = attempt(doc, lambda: DB.SketchPlane.Create(doc, plane_of(doc, "Y").Id))
        except Exception as ex:
            log(u"    line drawn on a loose plane: {}".format(reason(ex)))
            on = sketch(doc, Y, DB.XYZ.Zero)
        line = doc.FamilyCreate.NewModelCurve(DB.Line.CreateBound(P(a, 0, z), P(b, 0, z)), on)
        line.ChangeToReferenceLine()
        made.append(line.Id)
        doc.Regenerate()
        o = inch(floor.GetPlane().Origin)[2]
        label_distance(doc, view, floor.GetReference(), line.GeometryCurve.Reference,
                       DB.Line.CreateBound(P(b + 3, 0, o), P(b + 3, 0, z)), name)
        for i, side in enumerate(ends):
            if not lock(doc, view, line.GeometryCurve.GetEndPointReference(i), side.GetReference(),
                        u"end {} of the handle".format(i + 1)):
                raise BuildError(u"the handle's end can't be locked to its plane")
        set_reference(line, u"Weak Reference")
