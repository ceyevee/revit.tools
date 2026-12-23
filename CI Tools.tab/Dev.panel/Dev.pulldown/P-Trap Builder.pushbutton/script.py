# -*- coding: utf-8 -*-
__title__ = "P-Trap Builder"
__doc__ = ("Builds the rotating chrome P-trap family, flexes it through its whole range and saves the family "
           "and a report. Works in new documents only: the open model is not touched.")

# Structure (every level is a plain Generic Model family):
#   P-trap         straight arm, both pipe connectors, drag handles, all parameters and formulas
#     Escutcheon   deep escutcheon; dragged to the wall or finish face
#     Elbow        elbow and outlet nut; slides with the arm; holds hinge 2
#       Hinge      hinge 1, nothing visible
#         U        J-bend and inlet nut
# Revit's API has no one documented way to hang a nested family on a reference line, so each hinge is tried
# several ways, flexed, and the first one that really turns is kept. The report lists every attempt.

import math
import os

from pyrevit import DB, HOST_APP
import ci_famkit as kit
import ci_ptrap as pt
import ci_ui
from ci_famkit import (
    add_param, add_tips, base_level, blocked, build_hinge, BuildError, center_ref, Change, check, circle, close,
    connectors_of, drive, extra, fam_param, find_template, FIXED, fixed_plane, flat_ring, gap, geometry, hide_plane,
    inch, is_seat, kept_back, label_distance, load_into, lock, log, log_default_type, log_lines, loop, loops,
    new_family, new_plane, NOT_A_REFERENCE, nut, open_docs, P, pass_down, place_flat, plan_view, planar_faces,
    plane_of, planes_of, progress, purge, purged, reason, remove, rename_failed, save_as, save_family, see_handles,
    set_reference, show, sketch, SLIDE_WAYS, stage, TOL, try_connector, tube, turned, warnings, WEAK)

TITLE = "P-Trap Builder"
BUILD = "1.8"
FAMILY_NAME = u"Chrome P-Trap"
FLAGS = ("Small Size", "Large Size")
CHAIN = ("U Centers", "Inlet Level")    # what differs by size in the U, passed down through both hinges

ui = ci_ui.UI(TITLE, build=BUILD, dev=True)
LENGTH = "Adapter to Trap Center"
ESCUTCHEON = "Escutcheon Handle"
START = {"arm": 6.0, "back": 0.0, "swing": 0.0}     # the pose everything is drawn in
FACE = u"Adapter Face"
chrome = []             # the id of the material, never purged


# ---- family documents ---------------------------------------------------------------------------
def add_common(doc):
    """Size switches and finish, passed down from the P-trap to every nested family."""
    vis, mat = DB.GroupTypeId.Visibility, DB.GroupTypeId.Materials
    for n in FLAGS:
        add_param(doc, n, DB.SpecTypeId.Boolean.YesNo, vis, True, 1)
    add_param(doc, "Finish", DB.SpecTypeId.Reference.Material, mat, True)


# ---- geometry -----------------------------------------------------------------------------------
def finish_form(doc, form, size=None):
    """Finish, and visible only in its own size (no size: always visible)."""
    if size:
        drive(doc, form.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM),
              "Small Size" if size == "small" else "Large Size")
    drive(doc, form.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM), "Finish")
    return form


def add_chain(doc):
    """The U's own lengths, starting at the size every family is drawn in."""
    size = pt.TYPES[0][1]
    for n, v in zip(CHAIN, (pt.centers(size), pt.ring_top(size))):
        add_param(doc, n, DB.SpecTypeId.Length, DB.GroupTypeId.Constraints, True, v / 12.0)


SHARED = FLAGS + CHAIN + ("Finish",)


def add_shared(doc):
    add_common(doc)
    add_chain(doc)


def build_ring(template):
    """The ring that carries the drain connector. One ring for both sizes, or the connector would sit on something that
    is hidden in the other size. So it moves: its height is a parameter here, its distance from the arm where it's used."""
    doc = new_family(template, "CI P-Trap Drain", True)
    with Change(doc, "Model the ring"):
        spec, group = DB.SpecTypeId.Length, DB.GroupTypeId.Constraints
        add_param(doc, "Finish", DB.SpecTypeId.Reference.Material, DB.GroupTypeId.Materials, True)
        add_param(doc, "Inlet Level", spec, group, True, pt.ring_top(pt.TYPES[0][1]) / 12.0)
        add_param(doc, "Ring Thickness", spec, group, False, pt.SEAT_T / 12.0)
        add_param(doc, "Ring Bottom", spec, group, True)
        doc.FamilyManager.SetFormula(fam_param(doc, "Ring Bottom"), "Inlet Level - Ring Thickness")
        at, up = P(0, 0, pt.RING_BASE), DB.XYZ.BasisZ
        ring = doc.FamilyCreate.NewExtrusion(
            True, loops(circle(at, pt.SEAT_IN[1], DB.XYZ.BasisX, DB.XYZ.BasisY),
                        circle(at, pt.SEAT_IN[0], DB.XYZ.BasisX, DB.XYZ.BasisY)),
            sketch(doc, up, at), pt.ring_top(pt.TYPES[0][1]) / 12.0)
        drive(doc, ring.get_Parameter(DB.BuiltInParameter.EXTRUSION_START_PARAM), "Ring Bottom")
        drive(doc, ring.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Inlet Level")
        finish_form(doc, ring)
    return doc


def set_chain(doc, size):
    with Change(doc, "Lengths of the {} size".format(size)):
        for n, v in zip(CHAIN, (pt.centers(size), pt.ring_top(size))):
            doc.FamilyManager.Set(fam_param(doc, n), v / 12.0)


def ring_error(doc, inst_id):
    """Moves the ring to the other size's inlet and back. Returns None, or what went wrong."""
    first = pt.TYPES[0][1]
    for size in [s for s in sorted(pt.SIZES) if s != first] + [first]:
        set_chain(doc, size)
        want = (pt.centers(size), 0.0, pt.inlet_z(size))
        got = [inch(o) for o, f in seat_faces(doc.GetElement(inst_id), False, need_ref=False)]
        if not got or gap(got[0], want) > TOL:
            return u"{} size: the ring is at {}, expected {}".format(size, show(got[0]) if got else u"no place", show(want))
    return None


def add_ring(doc, ring):
    """Puts the ring in the U, at the inlet of either size. Without it the drain connector gets a carrier."""
    log(u"Connector ring in the U")
    c = pt.centers(pt.TYPES[0][1])
    sym = load_into(ring, doc, "CI P-Trap Drain")
    for way, attach in SLIDE_WAYS:
        inst_id, before = None, planes_of(doc)
        try:
            with Change(doc, "Place the ring"):
                inst = place_flat(doc, sym, P(c, 0, 0), DB.XYZ.BasisX)
                view = plan_view(doc)
                attach(doc, view, inst, plane_of(doc, "X"), c, "U Centers")
                pass_down(doc, inst, ("Finish", "Inlet Level"))
                lock(doc, view, plane_of(doc, "Y").GetReference(), center_ref(inst, "CenterFrontBack"),
                     u"ring to the centerline")
                inst_id = inst.Id
            bad = ring_error(doc, inst_id)
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            log(u"  {}: follows both sizes".format(way))
            return
        log(u"  {}: didn't work: {}".format(way, bad))
        remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in before])
        set_chain(doc, pt.TYPES[0][1])


def build_u(template, ring):
    doc = new_family(template, "CI P-Trap U", True)
    with Change(doc, "Model the U"):
        add_common(doc)
        add_chain(doc)
        for size in sorted(pt.SIZES):
            c, b = pt.centers(size), pt.bend_z(size)
            arc = DB.Arc.Create(P(0, 0, b), P(c, 0, b), P(c / 2, 0, b - c / 2))
            forms = [tube(doc, [arc], size), turned(doc, pt.outlet_leg(size), 0),
                     turned(doc, pt.inlet_leg(size), c)]
            forms += nut(doc, size, c, pt.inlet_z(size) - pt.NUT_H)
            for f in forms:
                finish_form(doc, f, size)
    add_ring(doc, ring)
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


# ---- the P-trap ---------------------------------------------------------------------------------
def add_parameters(doc):
    S, G = DB.SpecTypeId, DB.GroupTypeId
    yes = S.Boolean.YesNo
    size, tube_length = pt.TYPES[0][1:]
    add_param(doc, LENGTH, S.Length, G.Geometry, True, 6.0 / 12)
    for n in ("Longest Reach", "Shortest Reach"):
        add_param(doc, n, S.Length, G.Geometry, True)
    add_param(doc, "Trap Swing", S.Angle, G.Geometry, True, 0.0)
    add_param(doc, ESCUTCHEON, S.Length, G.Geometry, True, pt.handle_value(0.0) / 12.0)
    for n in ("Arm Out of Range", "Swing Out of Range", "Escutcheon Hits Bend"):
        add_param(doc, n, yes, G.Geometry, True)
    for n, v in (("Tube Size", pt.SIZES[size]["od"]), ("Tube Length", tube_length),
                 ("Shortest Straight", pt.MIN_STRAIGHT), ("Bend Radius", pt.BEND_R), ("Escutcheon Depth", pt.FLANGE_T),
                 ("Escutcheon Setback", pt.SETBACK), ("Least Setback", pt.handle_value(pt.BACK_MAX)),
                 ("Handle Setback", pt.HANDLE_SETBACK), ("U Centers", pt.centers(size)),
                 ("Inlet Level", pt.ring_top(size))):
        add_param(doc, n, S.Length, G.Constraints, False, v / 12.0)
    for n, v in (("Swing Limit", pt.SIZES[size]["limit"]), ("Square Angle", 90.0)):
        add_param(doc, n, S.Angle, G.Constraints, False, math.radians(v))
    add_param(doc, "Large Size", yes, G.Visibility, False, 1 if size == "large" else 0)
    add_param(doc, "Small Size", yes, G.Visibility, False)
    add_param(doc, "Finish", S.Reference.Material, G.Materials, False)
    for n, spec in (("Arm Used", S.Length), ("Arm Straight", S.Length), ("Escutcheon Distance", S.Length),
                    ("Handle Along", S.Length), ("Handle Near", S.Length), ("Handle Far", S.Length),
                    ("Rim Near", S.Length), ("Rim Far", S.Length),
                    ("Swing Used", S.Angle), ("Hinge Angle", S.Angle)):
        add_param(doc, n, spec, G.Data, True)
    for n, f in pt.FORMULAS:
        try:
            doc.FamilyManager.SetFormula(fam_param(doc, n), f)
        except Exception as ex:
            if not n.startswith("Handle "):         # without those there is still the handle on the down leg
                raise BuildError(u"Formula for '{}' refused: {}".format(n, reason(ex)))
            log(u"  note: formula for '{}' refused: {}".format(n, reason(ex)))
    add_tips(doc, pt.TIPS, pt.CALCULATED)


def add_chrome(doc):
    mat_id = DB.Material.Create(doc, "Chrome, Polished")
    chrome.append(mat_id)
    mat = doc.GetElement(mat_id)
    mat.Color = DB.Color(200, 205, 210)
    mat.Shininess, mat.Smoothness = 128, 100
    doc.FamilyManager.Set(fam_param(doc, "Finish"), mat_id)


def wall_ring(doc, outline):
    """Revolves a (radius, x) outline around the arm centerline."""
    return doc.FamilyCreate.NewRevolution(
        True, loops(loop([P(x, 0, rad) for rad, x in outline])), sketch(doc, DB.XYZ.BasisY, DB.XYZ.Zero),
        DB.Line.CreateBound(P(-10, 0, 0), P(10, 0, 0)), 0.0, 2 * math.pi)


def build_escutcheon(template):
    """The deep escutcheon as its own part. Its back is Setback in front of its origin."""
    doc = new_family(template, "CI P-Trap Escutcheon", True)
    with Change(doc, "Model the escutcheon"):
        add_common(doc)
        for size in sorted(pt.SIZES):
            finish_form(doc, wall_ring(doc, [(r, x + pt.SETBACK) for r, x in pt.flange(size)]), size)
    return doc


def add_arm(doc):
    """Straight arm. Returns the ring that carries the outlet connector."""
    away = DB.XYZ(-1, 0, 0)
    for size in ("small", "large"):
        r, ri = pt.circle_radii(size)
        arm = doc.FamilyCreate.NewExtrusion(
            True, loops(circle(DB.XYZ.Zero, r, DB.XYZ.BasisY, DB.XYZ.BasisZ),
                        circle(DB.XYZ.Zero, ri, DB.XYZ.BasisY, DB.XYZ.BasisZ)),
            sketch(doc, away, DB.XYZ.Zero), (6.0 - pt.BEND_R) / 12)
        drive(doc, arm.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Arm Straight")
        finish_form(doc, arm, size)
    return finish_form(doc, flat_ring(doc, DB.XYZ.Zero, pt.SEAT_OUT, DB.XYZ.BasisY, DB.XYZ.BasisZ))


def set_values(doc, step, **values):
    """Sets family values: arm and the escutcheon's back (inches), swing (degrees)."""
    fm = doc.FamilyManager
    with Change(doc, step):
        if "arm" in values:
            fm.Set(fam_param(doc, LENGTH), values["arm"] / 12.0)
        if "back" in values:
            fm.Set(fam_param(doc, ESCUTCHEON), pt.handle_value(values["back"]) / 12.0)
        if "swing" in values:
            fm.Set(fam_param(doc, "Trap Swing"), math.radians(values["swing"]))


def slide_error(doc, inst_id, key):
    """Moves a sliding part through its range and back. Returns None, or what went wrong."""
    name, size, tube_length = pt.TYPES[0]
    steps = pt.arm_steps(tube_length) + [6.0] if key == "arm" else pt.BACKS + [0.0]
    for v in steps:
        set_values(doc, "Slide {} to {}".format(key, v), **{key: v})
        x = inch(doc.GetElement(inst_id).GetTransform().Origin)
        if key == "arm":
            want = (-pt.arm_used(v, tube_length), 0, 0)
        else:
            want = pt.expected(size, tube_length, 6.0, 0.0, v)["escutcheon"]
        if gap(x, want) > TOL:
            return u"{} {}: the part is at {}, expected {}".format(key, v, show(x), show(want))
    return None


def add_slider(doc, sym, title, at, label, key, passed):
    """Places a nested part on the arm's centerline at x = at, held by a labeled distance. Returns its id."""
    wall, view = plane_of(doc, "X"), plan_view(doc)
    log(title)
    for way, attach in SLIDE_WAYS:
        inst_id, before = None, planes_of(doc)
        try:
            set_values(doc, "Back to the start", **START)         # each way is drawn in this pose
            with Change(doc, "Place " + title):
                inst = place_flat(doc, sym, P(at, 0, 0), DB.XYZ.BasisX)
                attach(doc, view, inst, wall, at, label)
                pass_down(doc, inst, passed)
                # keep it on the arm centerline
                lock(doc, view, plane_of(doc, "Y").GetReference(), center_ref(inst, "CenterFrontBack"),
                     u"part to the centerline")
                inst_id = inst.Id
            bad = slide_error(doc, inst_id, key)
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            check(True, u"{} slides and stops at both limits".format(title), way)
            return inst_id
        log(u"  {}: didn't work: {}".format(way, bad))
        remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in before])
    check(False, u"{} slides".format(title), u"no way worked")
    blocked.append(title)
    log(u"  going on with a part that stands still, to test the rest")
    with Change(doc, "Place a fixed part"):
        inst = place_flat(doc, sym, P(at, 0, 0), DB.XYZ.BasisX)
        pass_down(doc, inst, passed)
        return inst.Id


# ---- drag handle --------------------------------------------------------------------------------


def end_plane(doc, view, wall, made):
    """The down leg is measured from the adapter end's own plane."""
    return wall


def far_plane(doc, view, wall, made):
    """The escutcheon goes to both sides of the adapter end, so it is measured from further into the wall."""
    return fixed_plane(doc, view, wall, "X", pt.SETBACK, "Escutcheon Setback", u"plane behind the escutcheon", made)


def inlet_plane(doc, view, wall, made):
    """The drain inlet is measured from a plane that moves with the swing, as far from the adapter end as the inlet is
    from the down leg. So the distance to the handle is still Adapter to Trap Center, typed or dragged."""
    far = fixed_plane(doc, view, wall, "X", pt.HANDLE_SETBACK, "Handle Setback", u"plane behind the adapter", made)
    with Change(doc, "Plane that follows the swing"):
        c = pt.centers(pt.TYPES[0][1])
        plane = new_plane(doc, view, P(-c, -1, 0), P(-c, 1, 0))
        label_distance(doc, view, far.GetReference(), plane.GetReference(),
                       DB.Line.CreateBound(P(pt.HANDLE_SETBACK, 11, 0), P(-c, 11, 0)), "Handle Along")
        hide_plane(plane)
    made.append(plane.Id)
    return plane


def side_planes(doc, view, x, made):
    """Two planes that keep the ends of the drain handle's line beside the inlet as it swings sideways."""
    side = fixed_plane(doc, view, plane_of(doc, "Y"), "Y", pt.HANDLE_SETBACK, "Handle Setback",
                       u"plane beside the trap", made)
    out = []
    for y, param, at in zip(pt.HANDLE_YS, ("Handle Near", "Handle Far"), (3, 5)):
        with Change(doc, "Plane beside the inlet"):
            plane = new_plane(doc, view, P(x - 1, y, 0), P(x + 1, y, 0))
            label_distance(doc, view, side.GetReference(), plane.GetReference(),
                           DB.Line.CreateBound(P(x + at, pt.HANDLE_SETBACK, 0), P(x + at, y, 0)), param)
            hide_plane(plane)
        made.append(plane.Id)
        out.append(plane)
    return out


def rim_planes(doc, view, x, made):
    """Two planes that never move, for the ends of the escutcheon handle's line. Revit ties a loose end to the nearest
    plane by itself: those were the drain handle's, so the line went along with the swing (run 6, 1.4)."""
    return [fixed_plane(doc, view, plane_of(doc, "Y"), "Y", y, param, u"plane at the escutcheon's rim", made)
            for y, param in zip(pt.RIM_YS, ("Rim Near", "Rim Far"))]


# A handle shows at the middle of its reference line. The escutcheon's is on the rim and the drain's beside the nut,
# clear of the connectors' grips.
# name: (value it sets, parameter, the two values it can be drawn at, line from y to y, plane it's measured from,
#        test poses, one after the other, what holds the line's ends or None). The first drawing value is past the part's limit, where nothing else is.
DRAIN, LEG, SHELL = u"Drain handle", u"Down leg handle", u"Escutcheon handle"
ARM_POSES = [{"arm": v} for v in (2.0, 4.0, 14.0, 99.0, 6.0)]
HANDLES = {DRAIN: ("arm", LENGTH, (12.0, 6.0), pt.HANDLE_YS, inlet_plane, ARM_POSES + [{"swing": v} for v in (
               45.0, 90.0, 145.0, 170.0, -90.0, -145.0)] + [
               {"arm": 1.0}, {"swing": 145.0}, {"arm": 2.9, "swing": 30.0}, {"arm": 1.0, "swing": -145.0},
               {"arm": 14.0}, {"swing": 0.0}, {"arm": 6.0}], side_planes),
           LEG: ("arm", LENGTH, (12.0, 6.0), (-1.0, 1.0), end_plane, ARM_POSES, None),
           SHELL: ("back", ESCUTCHEON, (2.25, -4.0), pt.RIM_YS, far_plane, [
               {"back": v} for v in (-4.0, 1.0, 2.25, -0.5, 0.0)] + [{"swing": v} for v in (90.0, -90.0, 145.0, 0.0)],
               rim_planes)}

# Revit quietly ties a new line to whatever it is drawn on. Drawn on the elbow it can't leave the elbow, which stops
# at its limits (run 4, 1.3). On a labeled plane it goes along with that plane (worked in 1.2).
# (way, on a plane of its own, which drawing value)
HANDLE_WAYS = [(u"on its own plane, drawn clear of the trap", True, 0),
               (u"line alone, drawn clear of the trap", False, 0),
               (u"on its own plane, drawn on the trap", True, 1)]


def handle_ends(name, held, size, arm, back, swing):
    """Where both ends of a handle's line belong. held: its ends are locked to planes, so the drain's goes sideways
    with the inlet."""
    ys = HANDLES[name][3]
    if name == SHELL:
        return [(back, y, 0.0) for y in ys]
    if name == LEG:
        return [(-arm, y, 0.0) for y in ys]
    turn = math.radians(180.0 + pt.swing_used(swing, size))
    aside = pt.centers(size) * math.sin(turn) if held else 0.0
    return [(pt.centers(size) * math.cos(turn) - arm, y + aside, 0.0) for y in ys]


def handle_error(doc, handle, size=pt.TYPES[0][1], **pose):
    """None when the handle is where the values put it and moved straight, or what's wrong."""
    line_id, name, _, held = handle
    full = dict(START, **pose)
    curve = doc.GetElement(line_id).GeometryCurve
    for i, want in enumerate(handle_ends(name, held, size, **full)):
        got = inch(curve.GetEndPoint(i))
        if gap(got, want) > TOL:
            return u"arm {arm}, swing {swing}, back {back}: the {0} is at {1}, expected {2}".format(
                name.lower(), show(got), show(want), **full)
    return None


def move_handle(doc, handle):
    """Moves the handle through its range and back. Raises BuildError when it isn't where it should be."""
    before, pose = len(warnings), {}
    for change in HANDLES[handle[1]][5]:
        pose.update(change)
        set_values(doc, "Move the handle to {}".format(", ".join("{} {}".format(*c) for c in sorted(change.items()))), **change)
        bad = handle_error(doc, handle, **pose)
        if bad:
            raise BuildError(bad)
    if len(warnings) > before:
        raise BuildError(warnings[before][1])


def draw_handle(doc, name, held, own_plane, spot, wall_id, made):
    """One way to build a handle. Puts the id of everything it draws in made, the line's first.
    Returns whether the line's reference setting is confirmed."""
    key, label, spots, ys, datum = HANDLES[name][:5]
    view, before, helpers = plan_view(doc), len(warnings), []
    x = handle_ends(name, held, pt.TYPES[0][1], **dict(START, **{key: spots[spot]}))[0][0]

    def measure(ref, at):
        label_distance(doc, view, base.GetReference(), ref,
                       DB.Line.CreateBound(P(x, at, 0), P(12.0 * base.GetPlane().Origin.X, at, 0)), label)

    try:
        set_values(doc, "Back to the start", **START)
        set_values(doc, "Pose to draw the handle in", **{key: spots[spot]})
        base = datum(doc, view, doc.GetElement(wall_id), helpers)
        sides = HANDLES[name][6](doc, view, x, helpers) if held else []
        plane = None
        if own_plane:
            with Change(doc, "Add the handle's plane"):
                plane = new_plane(doc, view, P(x, ys[0], 0), P(x, ys[1], 0))
                helpers.append(plane.Id)
                measure(plane.GetReference(), 5)
        with Change(doc, "Add the handle"):
            line = doc.FamilyCreate.NewModelCurve(DB.Line.CreateBound(P(x, ys[0], 0), P(x, ys[1], 0)),
                                                  DB.SketchPlane.Create(doc, base_level(doc).Id))
            line.ChangeToReferenceLine()
            made.append(line.Id)
            doc.Regenerate()
            measure(line.GeometryCurve.Reference, 7)
            for i, side in enumerate(sides):
                if not lock(doc, view, line.GeometryCurve.GetEndPointReference(i), side.GetReference(),
                            u"end {} of the handle".format(i + 1)):
                    raise BuildError(u"the handle's end can't be locked to its plane")
            took = set_reference(line, WEAK)
        handle = (made[0], name, helpers, held)
        move_handle(doc, handle)
        if plane is not None:            # last: Revit is known to tie the line to a plane that is still a reference
            with Change(doc, "Hide the handle's plane"):
                hide_plane(plane)
            move_handle(doc, handle)
        for step, text in warnings[before:]:
            if not step.startswith(FIXED):                   # those have a second way
                raise BuildError(text)
        return took
    finally:
        made += helpers


def add_handle(doc, name, wall_id):
    """A reference line on the value, which Revit turns into a stretch handle in a project. Not a plane: that handle
    sits in the middle of the whole trap and drags all of it (Chris, 1.2). The part doesn't hang on the line: it
    follows the limited value, so a handle dragged too far leaves the part at its limit.
    Returns (line id, name, ids of its helper planes, whether its ends are locked to planes), or None."""
    log(u"  {}".format(name))
    why = u""
    for held in ((True, False) if HANDLES[name][6] else (False,)):
        for way, own_plane, spot in HANDLE_WAYS:
            made = []
            try:
                took = draw_handle(doc, name, held, own_plane, spot, wall_id, made)
                set_values(doc, "Back to the start", **START)
                extra(True, u"{} moves with its value".format(name),
                      way + (u"" if took else u", reference setting not confirmed"))
                if name == DRAIN:
                    extra(held, u"{} follows the swing".format(name))
                return made[0], name, made[1:], held
            except Exception as ex:
                why = reason(ex)
                log(u"    {}{}: didn't work: {}".format(way, u", ends locked" if held else u"", why))
                log_lines()
                drop_handles(doc, [(None, name, made, held)])
    extra(False, name, u"no way worked, last: {}".format(why))
    return None


def drop_handles(doc, handles):
    """Takes handles out. A plane that can't be deleted is at least hidden, so it gets no handle in a project."""
    for line_id, _, helpers, _ in handles:
        for i in [line_id] + list(helpers):
            try:
                remove(doc, [i])
            except Exception as ex:
                log(u"    can't remove part of a handle: {}".format(reason(ex)))
                try:
                    with Change(doc, "Hide a leftover"):
                        if not set_reference(doc.GetElement(i), NOT_A_REFERENCE):
                            raise BuildError(u"it stays a reference")
                except Exception as ex2:
                    extra(False, u"Clean up after a handle", reason(ex2))
    try:
        set_values(doc, "Back to the start", **START)
    except Exception as ex:
        log(u"    can't go back to the start: {}".format(reason(ex)))


def add_handles(doc, wall_id):
    log(u"Drag handles")
    # without one at the drain, the one on the down leg that worked in 1.3.1
    arm = add_handle(doc, DRAIN, wall_id) or add_handle(doc, LEG, wall_id)
    return [h for h in (arm, add_handle(doc, SHELL, wall_id)) if h is not None]


def fix_adapter_end(doc, wall_id, elbow_id, shell_id, outlet_id, handles):
    """Takes the handle off the adapter end, so only the trap end can be dragged. The plane there carries every
    distance, so it stops being a reference and a loose one in the same spot takes over for dimensioning.
    Returns what puts it back, or None when it was left alone."""
    log(u"Adapter end")
    name, before = u"Adapter end set to Not a Reference", len(warnings)
    wall, made = doc.GetElement(wall_id), []

    def put_back():
        try:
            with Change(doc, "Put the adapter end back"):
                for i in made:
                    if doc.GetElement(i) is not None:
                        doc.Delete(i)
                doc.GetElement(wall_id).get_Parameter(DB.BuiltInParameter.ELEM_REFERENCE_NAME).Set(old)
            set_values(doc, "Back to the start", **START)
        except Exception as ex:
            log(u"    can't put it back: {}".format(reason(ex)))

    changed = False
    try:
        old = wall.get_Parameter(DB.BuiltInParameter.ELEM_REFERENCE_NAME).AsInteger()
        set_values(doc, "Escutcheon out of the way", back=-1.0)     # its handle would be right on the new plane
        with Change(doc, "Fix the adapter end"):
            if not set_reference(wall, NOT_A_REFERENCE):
                raise BuildError(u"its plane stays a reference")
            face = doc.FamilyCreate.NewReferencePlane(P(0, -1, 0), P(0, 1, 0), DB.XYZ.BasisZ, plan_view(doc))
            face.Name = FACE
            face.Pinned = True
            set_reference(face, WEAK)
            made.append(face.Id)
        changed = True
        set_values(doc, "Back to the start", **START)
        bad = slide_error(doc, elbow_id, "arm") or slide_error(doc, shell_id, "back")
        for h in handles:
            bad = bad or handle_error(doc, h)
        if not bad and outlet_id is not None and gap(inch(doc.GetElement(outlet_id).Origin), (0, 0, 0)) > TOL:
            bad = u"the outlet connector moved"
        if not bad and len(warnings) > before:
            bad = warnings[before][1]
        if bad:
            raise BuildError(bad)
        extra(True, name)
        return put_back
    except Exception as ex:
        extra(False, name, reason(ex))
        if changed:
            put_back()
        return None


def seat_faces(inst, use_symbol, say=False, need_ref=True):
    """[(center, face)] of the drain connector's ring inside a nested part. Its place can be read without a reference."""
    flat = planar_faces(geometry(inst), DB.Transform.Identity, use_symbol)
    up = [(o, f) for o, n, f in flat if n.Z > 0.999]
    seats = [(o, f) for o, f in up if is_seat(f, pt.SEAT_IN)]
    out = [(o, f) for o, f in seats if not need_ref or f.Reference is not None]
    if say:
        log(u"  {} geometry: {} flat faces, {} facing up, {} ring faces, {} with a reference".format(
            u"symbol" if use_symbol else u"instance", len(flat), len(up), len(seats), len(out)))
    return out


def on_nested(doc, inst, want):
    """Drain connector on the ring inside a nested part. Returns its id or None."""
    for use_symbol in (True, False):
        seat_faces(inst, use_symbol, True)
        cid = try_connector(doc, lambda: [f for o, f in seat_faces(inst, use_symbol)], "drain", want, DB.XYZ.BasisZ)
        if cid is not None:
            return cid
    return None


def add_carrier(doc, ring, want):
    """Backup: a ring of its own, one level deep, that follows the inlet nut by formula instead of by the hinges."""
    sym = load_into(ring, doc, "CI P-Trap Drain")
    view, away = plan_view(doc), pt.CARRIER_OFFSET
    with Change(doc, "Drain carrier"):
        size = (DB.SpecTypeId.Length, DB.GroupTypeId.Constraints)
        add_param(doc, "Carrier Offset", size[0], size[1], False, away / 12.0)
        for n, f in pt.CARRIER_FORMULAS:
            add_param(doc, n, size[0], size[1], True)
            doc.FamilyManager.SetFormula(fam_param(doc, n), f)
        inst = place_flat(doc, sym, P(want[0], want[1], 0), DB.XYZ.BasisX)
        # measured from planes set off to the side, so the distances never reach zero
        far_x = doc.FamilyCreate.NewReferencePlane(P(away, -6, 0), P(away, 6, 0), DB.XYZ.BasisZ, view)
        far_y = doc.FamilyCreate.NewReferencePlane(P(-6, away, 0), P(6, away, 0), DB.XYZ.BasisZ, view)
        doc.Regenerate()
        along_x = DB.Line.CreateBound(P(want[0], 5, 0), P(away, 5, 0))
        along_y = DB.Line.CreateBound(P(5, want[1], 0), P(5, away, 0))
        label_distance(doc, view, plane_of(doc, "X").GetReference(), far_x.GetReference(), along_x, "Carrier Offset")
        label_distance(doc, view, plane_of(doc, "Y").GetReference(), far_y.GetReference(), along_y, "Carrier Offset")
        label_distance(doc, view, far_x.GetReference(), center_ref(inst, "CenterLeftRight"), along_x, "Drain X")
        label_distance(doc, view, far_y.GetReference(), center_ref(inst, "CenterFrontBack"), along_y, "Drain Y")
        pass_down(doc, inst, ("Finish", "Inlet Level"))
        return inst.Id


def inlet_error(doc, inlet):
    """Switches between the sizes and back. Returns None when the drain connector goes along, or what went wrong."""
    first = pt.TYPES[0][1]
    try:
        for size in [s for s in sorted(pt.SIZES) if s != first] + [first]:
            with Change(doc, "Switch size"):
                set_size(doc, size)
            conn = doc.GetElement(inlet)
            if conn is None:
                return u"Revit deleted the connector"
            want = pt.expected(size, pt.TYPES[0][2], 6.0, 0.0)["inlet"]
            if gap(inch(conn.Origin), want) > TOL:
                return u"{} size: the connector is at {}, expected {}".format(size, show(inch(conn.Origin)), show(want))
    except Exception as ex:
        return reason(ex)
    return None


def drain_connector(doc, ring, elbow_id):
    """On the ring in the U, or else on a ring of its own. Either has to go along when the size changes.
    Returns (id, way), or (None, "")."""
    want = pt.expected(pt.TYPES[0][1], pt.TYPES[0][2], 6.0, 0.0)["inlet"]
    for way, part in ((u"on the inlet nut", lambda: elbow_id), (u"on its own carrier", lambda: add_carrier(doc, ring, want))):
        inlet = None
        try:
            inlet = on_nested(doc, doc.GetElement(part()), want)
            bad = u"no face takes it" if inlet is None else inlet_error(doc, inlet)
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            return inlet, way
        log(u"  drain connector {}: {}".format(way, bad))
        with Change(doc, "Back to the first size"):
            set_size(doc, pt.TYPES[0][1])
            if inlet is not None and doc.GetElement(inlet) is not None:
                doc.Delete(inlet)
    return None, u""


def add_connectors(doc, ring, seat, elbow_id):
    log(u"Connectors")
    set_values(doc, "Start pose", arm=6.0, swing=0.0)

    def into_wall():
        return [f for o, n, f in planar_faces(geometry(seat), DB.Transform.Identity, False)
                if n.X > 0.999 and is_seat(f, pt.SEAT_OUT)]

    outlet = try_connector(doc, into_wall, "outlet", (0, 0, 0), DB.XYZ.BasisX)
    if not check(outlet is not None, u"Outlet connector placed"):
        blocked.append(u"outlet connector")
    inlet, way = drain_connector(doc, ring, elbow_id)
    if not check(inlet is not None, u"Drain connector placed", way):
        blocked.append(u"drain connector")
    return outlet, inlet


def set_size(doc, size):
    """Everything that makes the current type a 1-1/4 or a 1-1/2, except its tube length."""
    fm = doc.FamilyManager
    fm.Set(fam_param(doc, "Large Size"), 1 if size == "large" else 0)
    fm.Set(fam_param(doc, "Tube Size"), pt.SIZES[size]["od"] / 12.0)
    fm.Set(fam_param(doc, "Swing Limit"), math.radians(pt.SIZES[size]["limit"]))
    for n, v in zip(CHAIN, (pt.centers(size), pt.ring_top(size))):
        fm.Set(fam_param(doc, n), v / 12.0)


def add_types(doc):
    fm = doc.FamilyManager
    with Change(doc, "Add sizes"):
        for i, (name, size, tube_length) in enumerate(pt.TYPES):
            if i == 0:
                fm.RenameCurrentType(name)
            else:
                fm.NewType(name)
            set_size(doc, size)
            fm.Set(fam_param(doc, "Tube Length"), tube_length / 12.0)


# ---- self-test ----------------------------------------------------------------------------------
def pose_error(got, normal, want, name):
    if gap(got, want) > TOL:
        return u"{}: drain at {}, expected {}".format(name, show(got), show(want))
    if normal.Z < 0.999:
        return u"{}: drain connector isn't pointing up".format(name)
    return None


def flex_family(doc, ids, elbow_id, shell_id, handles):
    """Every type through its whole swing at each arm length, then back to the start. Returns [(ok, name, detail)]."""
    out = []
    fm = doc.FamilyManager
    outlet, inlet = ids
    by_name = dict((t.Name, t) for t in fm.Types)
    log(u"Flex test in the family")
    full = set()
    for nth, (name, size, tube_length) in enumerate(pt.TYPES):
        poses = pt.flex_poses(size, tube_length, size not in full)
        full.add(size)
        before, bad, count = len(warnings), [], 0
        try:
            with Change(doc, "Switch type"):
                fm.CurrentType = by_name[name]
        except Exception as ex:
            out.append((False, u"{}: switching to this type".format(name), reason(ex)))
            continue
        for arm, swing, back in poses:
            if count % 10 == 0:
                progress(40 + (nth + float(count) / len(poses)) * 40 / len(pt.TYPES), u"Testing {}".format(name))
            count += 1
            label = u"arm {}, swing {}, back {}".format(arm, swing, back)
            try:
                set_values(doc, "Flex", arm=arm, swing=swing, back=back)
                want = pt.expected(size, tube_length, arm, swing, back)
                err = None
                c, o = (doc.GetElement(i) if i is not None else None for i in (inlet, outlet))
                if inlet is not None and c is None or outlet is not None and o is None:
                    err = u"{}: Revit deleted a connector".format(label)
                if err is None and c is not None:
                    err = pose_error(inch(c.Origin), c.CoordinateSystem.BasisZ, want["inlet"], label)
                if err is None:          # the U itself, not only the connector (they part ways on a carrier)
                    nuts = seat_faces(doc.GetElement(elbow_id), True, need_ref=False)
                    if not nuts:
                        err = u"{}: can't find the inlet nut".format(label)
                    elif gap(inch(nuts[0][0]), want["inlet"]) > TOL:
                        err = u"{}: the inlet nut is at {}, expected {}".format(
                            label, show(inch(nuts[0][0])), show(want["inlet"]))
                if err is None:
                    spot = inch(doc.GetElement(shell_id).GetTransform().Origin)
                    if gap(spot, want["escutcheon"]) > TOL:
                        err = u"{}: the escutcheon is at {}, expected {}".format(
                            label, show(spot), show(want["escutcheon"]))
                    elif swing == 30.0:
                        off = shell_error(doc.GetElement(shell_id), pt.back_used(back))
                        err = u"{}: {}".format(label, off) if off else None
                for h in handles:        # the handle goes where it's dragged, also past the limits
                    off = handle_error(doc, h, size, arm=arm, back=back, swing=swing)
                    if err is None and off:
                        err = u"{}: {}".format(label, off)
                if err is None and o is not None and gap(inch(o.Origin), (0, 0, 0)) > TOL:
                    err = u"{}: the outlet connector moved".format(label)
                for conn in (c, o):
                    if err is None and conn is not None and abs(conn.Radius * 24 - pt.SIZES[size]["od"]) > TOL:
                        err = u"{}: connector size is {:.3f}".format(label, conn.Radius * 24)
                t = fm.CurrentType
                flags = [bool(t.AsInteger(fam_param(doc, n))) for n in (
                    "Arm Out of Range", "Swing Out of Range", "Escutcheon Hits Bend")]
                if err is None and flags != [want["arm_flag"], want["swing_flag"], want["hit_flag"]]:
                    err = u"{}: warning boxes are {}".format(label, flags)
            except Exception as ex:
                err = u"{}: {}".format(label, reason(ex))
            if err:
                bad.append(err)
                log(u"    " + err)
            if len(bad) == 5:        # enough to see the pattern
                break
        out.append((not bad, u"{}: {} poses".format(name, count),
                    u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u""))
        out.append((len(warnings) == before, u"{}: no Revit warnings".format(name),
                    u"" if len(warnings) == before else warnings[before][1]))
    with Change(doc, "Back to the first type"):
        fm.CurrentType = by_name[pt.TYPES[0][0]]
    return out


def shell_error(inst, back):
    """The escutcheon as Revit draws it: its flat back on the wall and its flat front the right way round."""
    flat = planar_faces(geometry(inst), DB.Transform.Identity, True)
    ends = [(o.X * 12.0, n.X, f.Area * 144.0) for o, n, f in flat if abs(n.X) > 0.999]
    # the wide rim, whole or in two halves, is on the wall
    rim = [x for x, n, area in ends if n > 0 and abs(x - back) < TOL
           and min(abs(area * k - pt.ring_area((pt.SHELL_IN[-1][0], pt.FLANGE_D / 2.0))) for k in (1, 2)) < 0.01]
    front = [x for x, n, area in ends if n < 0 and abs(x - back + pt.FLANGE_T) < TOL]
    if rim and front:
        return None
    return u"the escutcheon's flat faces are at x = {}, expected {:.3f} and {:.3f}".format(
        u", ".join(u"{:.3f}".format(e[0]) for e in ends) or u"none", back, back - pt.FLANGE_T)


def flex_test(doc, wall_id, ids, elbow_id, shell_id, handles, put_back):
    """The flex test. When it fails with drag handles, once more with the drain's swapped for the one on the down leg,
    then without any. Returns the handles kept."""
    purge(doc, FAMILY_NAME, chrome)              # before the test, so what is tested is what is saved
    got = flex_family(doc, ids, elbow_id, shell_id, handles)
    while handles and not all(ok for ok, _, _ in got):
        for ok, name, detail in got:
            if not ok:
                log(u"  with the drag handles: {}: {}".format(name, detail))
        if put_back is not None:
            put_back()
        drop_handles(doc, handles)
        if DRAIN in [h[1] for h in handles]:
            extra(False, DRAIN, u"the flex test failed with it, so the one on the down leg takes over")
            handles = [h for h in (add_handle(doc, LEG, wall_id), add_handle(doc, SHELL, wall_id)) if h is not None]
            put_back = fix_adapter_end(doc, wall_id, elbow_id, shell_id, ids[0], handles) if handles else None
        else:
            extra(False, u"Drag handles", u"the flex test failed with them, so they were taken out")
            handles = []
        purge(doc, FAMILY_NAME, chrome)
        got = flex_family(doc, ids, elbow_id, shell_id, handles)
    extra(not purged, u"Purge unused", u"; ".join(sorted(set(purged))) or (
        u"Revit refused {} items, named above".format(sum(kept_back)) if sum(kept_back) else u"nothing left"))
    for ok, name, detail in got:
        check(ok, name, detail)
    return handles


def test_in_project(doc, label, handles):
    """Loads the family into a new empty project and places every type in three poses side by side."""
    log(u"Project test: {}".format(label))
    project = HOST_APP.app.NewProjectDocument(DB.UnitSystem.Imperial)
    open_docs.append(project)
    before = len(warnings)
    fam = doc.LoadFamily(project)
    check(fam.FamilyPlacementType == DB.FamilyPlacementType.OneLevelBased, u"{}: not hosted".format(label),
          unicode(fam.FamilyPlacementType))
    symbols = dict((project.GetElement(i).get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString(),
                    project.GetElement(i)) for i in fam.GetFamilySymbolIds())
    log_default_type(project, fam)
    levels = sorted(DB.FilteredElementCollector(project).OfClass(DB.Level), key=lambda v: abs(v.Elevation))
    placed = []
    with Change(project, "Place traps"):
        level = levels[0] if levels else DB.Level.Create(project, 0.0)
        for row, (name, size, tube_length) in enumerate(pt.TYPES):
            sym = symbols[name]
            sym.Activate()
            project.Regenerate()
            for col, (arm, swing, back) in enumerate(pt.PROJECT_POSES):
                swing = max(swing, -pt.SIZES[size]["limit"])
                at = DB.XYZ(col * 3.0, row * 3.0, level.Elevation)
                inst = project.Create.NewFamilyInstance(at, sym, level, DB.Structure.StructuralType.NonStructural)
                inst.LookupParameter(LENGTH).Set(arm / 12.0)
                inst.LookupParameter(ESCUTCHEON).Set(pt.handle_value(back) / 12.0)
                inst.LookupParameter("Trap Swing").Set(math.radians(swing))
                placed.append((inst.Id, at, size, tube_length, arm, swing, back, name))
    bad = []
    for iid, at, size, tube_length, arm, swing, back, name in placed:
        want = pt.expected(size, tube_length, arm, swing, back)
        tag = u"{}, arm {}, swing {}, back {}".format(name, arm, swing, back)
        found, missing = connectors_of(project.GetElement(iid))
        spots = [(tuple(12 * v for v in ((c.Origin - at).X, (c.Origin - at).Y, (c.Origin - at).Z)),
                  c.CoordinateSystem.BasisZ) for c in found]
        if len(spots) != 2:
            bad.append(u"{}: {} connectors {}".format(tag, len(spots), missing).strip())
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
    if handles:
        see_handles(project.GetElement(placed[0][0]), label, len(handles), FACE)
    close(project)


def test_as_fixture(doc, handles):
    """What Chris does next by hand, on a throwaway copy."""
    save_as(doc, os.path.join(kit.place_of["temp"], "Category test.rfa"))
    with Change(doc, "Switch category"):
        doc.OwnerFamily.FamilyCategory = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_PlumbingFixtures)
    test_in_project(doc, u"Saved as Plumbing Fixture", handles)


def run():
    """Builds, tests and saves. Returns the family's path, or None when nothing was saved."""
    template = find_template()
    if template is None:
        raise BuildError(u"Can't find 'Generic Model.rft' under {}".format(HOST_APP.app.FamilyTemplatePath))
    log(u"Template: {}".format(template))
    progress(2, u"Modeling the U")
    ring = build_ring(template)
    u = build_u(template, ring)
    progress(8, u"Building the first hinge")
    hinge = build_hinge(template, "CI P-Trap Hinge", u, "CI P-Trap U", add_shared, SHARED)
    progress(15, u"Building the second hinge")
    elbow = build_hinge_elbow(template, hinge)
    progress(22, u"Modeling the escutcheon and the arm")
    shell = build_escutcheon(template)
    doc = new_family(template, "P-Trap", False)
    sym = load_into(elbow, doc, "CI P-Trap Elbow")
    shell_sym = load_into(shell, doc, "CI P-Trap Escutcheon")
    with Change(doc, "Parameters"):
        add_parameters(doc)
        add_chrome(doc)
    wall_id = plane_of(doc, "X").Id      # now: later there are more planes in the same spot
    with Change(doc, "Straight arm"):
        seat_id = add_arm(doc).Id
    progress(26, u"Making the arm slide")
    common = FLAGS + ("Finish",)
    elbow_id = add_slider(doc, sym, u"Arm", -6, "Arm Used", "arm", common + CHAIN + ("Hinge Angle",))
    shell_id = add_slider(doc, shell_sym, u"Escutcheon", -pt.SETBACK, "Escutcheon Distance", "back", common)
    progress(32, u"Adding the connectors")
    ids = add_connectors(doc, ring, doc.GetElement(seat_id), elbow_id)
    progress(36, u"Adding the drag handles")
    handles = add_handles(doc, wall_id)
    put_back = fix_adapter_end(doc, wall_id, elbow_id, shell_id, ids[0], handles) if handles else None
    add_types(doc)
    handles = stage(u"Flex test", flex_test, doc, wall_id, ids, elbow_id, shell_id, handles, put_back) or []
    path = None
    if blocked:
        log(u"Not saved for use: {} didn't work".format(u", ".join(blocked)))
        save_as(doc, os.path.join(kit.place_of["temp"], FAMILY_NAME + ".rfa"))
    else:
        path = save_family(doc, FAMILY_NAME)
    progress(82, u"Placing it in a test project")
    stage(u"Project test", test_in_project, doc, u"Generic Model", handles)
    progress(91, u"Testing it as a Plumbing Fixture")
    stage(u"Plumbing Fixture test", test_as_fixture, doc, handles)
    return rename_failed(path)


def build_hinge_elbow(template, hinge):
    doc = build_hinge(template, "CI P-Trap Elbow", hinge, "CI P-Trap Hinge", add_shared, SHARED + ("Hinge Angle",))
    add_elbow(doc)
    return doc


kit.press(ui, HOST_APP.app, "P-Trap", BUILD, run,
          u"Select a placed trap and check that the drain end and the escutcheon can be dragged, in plan and in 3D.")
