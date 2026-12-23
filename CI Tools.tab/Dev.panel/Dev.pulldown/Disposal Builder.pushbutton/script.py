# -*- coding: utf-8 -*-
__title__ = "Disposal Builder"
__doc__ = ("Builds the Badger 5 garbage disposal family with its P-trap, tests every state of its check boxes and saves "
           "the family and a report. Works in new documents only: the open model is not touched.")

# Structure (every level is a plain Generic Model family):
#   Disposal       sink flange, the waste connector, drag handle, all parameters and formulas
#     Body         everything that hangs from the sink; its plane drops 1/2" with Stainless Sink
#     Trap         U and inlet nut, hinge 2; its plane follows Trap Drop
#       Hinge      hinge 1, nothing visible
#         Arm      elbow, outlet nut and straight arm; the ring's hinge slides along it
#           Turn   turns the ring from the end of the arm to the bottom of the tube
#             Ring the small ring that carries the waste connector, visible in every state
# The ring that jumps is new in Revit, so it is built and tested first. When it doesn't work, the family is built without
# the trap and with the connector on the tube, for the separate P-trap family.

import math
import os

from pyrevit import DB, HOST_APP
import ci_disposal as dp
import ci_famkit as kit
import ci_ptrap as pt
import ci_ui
from ci_famkit import (
    add_param, add_tips, attempt, blocked, build_hinge, BuildError, Change, check, circle, close,
    connectors_of, drive, extra, fam_param, find_template, FIXED, fixed_plane, flat_ring, front_view, gap, geometry,
    hide_plane, inch, is_seat, kept_back, label_distance, load_into, lock, log, log_default_type, log_lines, loops,
    new_family, new_plane, nut, open_docs, P, pass_down, place, place_flat, plan_view, planar_faces, plane_of,
    planes_of, progress, purge, purged, reason, remove, rename_failed, results, save_as, save_family, see_handles,
    set_reference, show, sketch, SLIDE_WAYS, stage, TOL, try_connector, tube, turned, warnings, WEAK)

BUILD = "1.0"
ui = ci_ui.UI("Disposal Builder", build=BUILD, dev=True)

LENGTH, ANGLE, YESNO = DB.SpecTypeId.Length, DB.SpecTypeId.Angle, DB.SpecTypeId.Boolean.YesNo
MATERIAL = DB.SpecTypeId.Reference.Material
BOX = "P Trap"
ARM_PARAMS = (BOX, "Arm Straight", "Ring Along", "Ring Pitch", "Finish")
BODY_PARAMS = ("Tube Straight", "Body Finish", "Motor Finish", "Mount Finish")
HANDLE = u"Trap Drop handle"
materials = []          # ids of the materials, never purged


def finish(doc, form, param="Finish", box=None):
    """Material, and visible only while box is on."""
    if box:
        drive(doc, form.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM), box)
    drive(doc, form.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM), param)
    return form


def rod(doc, start, way, u, v, length, radius, hole=None):
    """Round bar or pipe from start along way (inches)."""
    rings = [circle(start, r, u, v) for r in (radius, hole) if r]
    return doc.FamilyCreate.NewExtrusion(True, loops(*rings), sketch(doc, way, start), length / 12.0)


# ---- the moving ring ----------------------------------------------------------------------------
def build_ring_part(template):
    """The connector's ring, turned so that its hinge works between 45 and 135 degrees."""
    doc = new_family(template, "CI Disposal Ring", True)
    a = math.radians(-dp.RING_ON)
    way, side = DB.XYZ(math.cos(a), math.sin(a), 0), DB.XYZ(-math.sin(a), math.cos(a), 0)
    with Change(doc, "Model the ring"):
        add_param(doc, "Finish", MATERIAL, DB.GroupTypeId.Materials, True)
        finish(doc, flat_ring(doc, way * (dp.NUT_TO_ARM / 12.0), pt.SEAT_OUT, side, DB.XYZ.BasisZ))
    return doc


def add_finish(doc):
    add_param(doc, "Finish", MATERIAL, DB.GroupTypeId.Materials, True)


def add_arm_params(doc):
    along, pitch = dp.ring_place(1, dp.ARM_START)[:2]
    group = DB.GroupTypeId.Constraints
    add_param(doc, BOX, YESNO, DB.GroupTypeId.Visibility, True, 1)
    add_param(doc, "Arm Straight", LENGTH, group, True, (dp.ARM_START - pt.BEND_R) / 12.0)
    add_param(doc, "Ring Along", LENGTH, group, True, along / 12.0)
    add_param(doc, "Ring Pitch", ANGLE, group, True, math.radians(pitch))
    add_finish(doc)


def ring_faces(inst, use_symbol, way, need_ref=True):
    """[(center in inches, face)] of the ring's front inside a nested part, looking along way."""
    way = DB.XYZ(*way)
    return [(inch(o), f) for o, n, f in planar_faces(geometry(inst), DB.Transform.Identity, use_symbol)
            if n.DotProduct(way) > 0.999 and is_seat(f, pt.SEAT_OUT) and (f.Reference is not None or not need_ref)]


def ring_error(inst, at, way):
    """None when the ring is there and faces that way, or what's wrong."""
    got = [o for o, f in ring_faces(inst, True, way, need_ref=False)]
    if [o for o in got if gap(o, at) <= TOL]:
        return None
    return u"the ring is {}, expected {} facing {}".format(
        u"at " + u", ".join(show(o) for o in got) if got else u"not facing that way", show(at), show(way))


def standing_plane(first, second):
    """Our own upright plane on the centerline. Which side it faces depends on the order of its ends."""
    def ref(doc):
        plane = new_plane(doc, plan_view(doc), P(first, 0, 0), P(second, 0, 0))
        plane.Pinned = True
        hide_plane(plane)
        return plane.GetReference()
    return ref


# The plane the ring's hinge stands on. The hinge works in the plan of its own family, so it has to stand upright here.
STANDS = [(u"on the center plane", lambda doc: plane_of(doc, "Y").GetReference()),
          (u"on its own plane", standing_plane(-3, 3)), (u"on its own plane, other side", standing_plane(3, -3)),
          (u"on a sketch plane", lambda doc: DB.SketchPlane.Create(doc, plane_of(doc, "Y").Id).GetPlaneReference())]


def stand_up(doc, ref, sym, at):
    """Places a part upright: its X along the arm (-X), its Y up."""
    inst = doc.FamilyCreate.NewFamilyInstance(ref, at, DB.XYZ(-1, 0, 0), sym)
    doc.Regenerate()
    if inst.GetTransform().BasisY.Z < 0 and inst.CanFlipWorkPlane:
        inst.IsWorkPlaneFlipped = not inst.IsWorkPlaneFlipped
        doc.Regenerate()
        log(u"    turned to face the other way")
    t = inst.GetTransform()
    if t.BasisX.X > -0.999 or t.BasisY.Z < 0.999:
        raise BuildError(u"the part stands with X {} and Y {}".format(show(inch(t.BasisX * (1 / 12.0))),
                                                                      show(inch(t.BasisY * (1 / 12.0)))))
    return inst


def slide_ring(doc, inst_id):
    """Jumps the ring between the arm's end and the tube, and back. None or what went wrong."""
    fm, before = doc.FamilyManager, len(warnings)
    for trap, arm in dp.RING_STEPS:
        along, pitch, at, way = dp.ring_place(trap, arm)
        with Change(doc, "Move the ring: trap {}, arm {}".format(trap, arm)):
            fm.Set(fam_param(doc, BOX), trap)
            fm.Set(fam_param(doc, "Arm Straight"), (arm - pt.BEND_R) / 12.0)
            fm.Set(fam_param(doc, "Ring Along"), along / 12.0)
            fm.Set(fam_param(doc, "Ring Pitch"), math.radians(pitch))
        bad = ring_error(doc.GetElement(inst_id), at, way)
        if bad:
            return u"trap {}, arm {}: {}".format(trap, arm, bad)
    return warnings[before][1] if len(warnings) > before else None


def ring_start(doc):
    along, pitch = dp.ring_place(1, dp.ARM_START)[:2]
    with Change(doc, "Back to the start"):
        doc.FamilyManager.Set(fam_param(doc, BOX), 1)
        for n, v in (("Arm Straight", (dp.ARM_START - pt.BEND_R) / 12.0), ("Ring Along", along / 12.0),
                     ("Ring Pitch", math.radians(pitch))):
            doc.FamilyManager.Set(fam_param(doc, n), v)


def build_arm(template, turn):
    """Elbow and arm, pointing to -X from the outlet leg of the U, with the ring's hinge sliding along them."""
    doc = new_family(template, "CI Disposal Arm", True)
    r, down = pt.BEND_R, pt.elbow_down()
    k, (big, small) = r * (1 - math.sqrt(0.5)), pt.circle_radii(dp.SIZE)
    away, y, z = DB.XYZ(-1, 0, 0), DB.XYZ.BasisY, DB.XYZ.BasisZ
    with Change(doc, "Model the arm"):
        add_arm_params(doc)
        elbow = tube(doc, [DB.Line.CreateBound(P(0, 0, -down), P(0, 0, -r)),
                           DB.Arc.Create(P(0, 0, -r), P(-r, 0, 0), P(-k, 0, -k))], dp.SIZE)
        arm = rod(doc, P(-r, 0, 0), away, y, z, dp.ARM_START - r, big, small)
        drive(doc, arm.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Arm Straight")
        for f in [elbow, arm] + nut(doc, dp.SIZE, 0, pt.OUTLET_FOOT):
            finish(doc, f, box=BOX)
    sym = load_into(turn, doc, "CI Disposal Turn")
    made = []
    base = fixed_plane(doc, plan_view(doc), plane_of(doc, "X"), "X", dp.RING_SETBACK, None, u"plane behind the arm", made)
    along, _, at, _ = dp.ring_place(1, dp.ARM_START)
    x = at[0] + dp.NUT_TO_ARM
    why = u""
    for stand, ref in STANDS:
        for way, attach in SLIDE_WAYS:
            inst_id, before = None, planes_of(doc)
            try:
                ring_start(doc)
                with Change(doc, "Place the ring's hinge"):
                    inst = stand_up(doc, ref(doc), sym, P(x, 0, 0))
                    attach(doc, plan_view(doc), inst, base, x, "Ring Along")
                    drive(doc, inst.LookupParameter("Hinge Angle"), "Ring Pitch")
                    pass_down(doc, inst, ("Finish",))
                    inst_id = inst.Id
                why = slide_ring(doc, inst_id)
            except Exception as ex:
                why = reason(ex)
                log_lines()
            if why is None:
                check(True, u"Connector ring moves between the arm and the tube", u"{}, {}".format(stand, way))
                return doc
            log(u"  {}, {}: didn't work: {}".format(stand, way, why))
            remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in before])
    raise BuildError(u"the connector's ring can't be moved, last: {}".format(why))


def build_trap(template):
    """The whole trap chain. Raises BuildError at the first part that doesn't move."""
    def good(doc):
        if blocked:
            raise BuildError(u"no way worked for {}".format(blocked[-1]))
        return doc

    turn = good(build_hinge(template, "CI Disposal Turn", build_ring_part(template), "CI Disposal Ring",
                            add_finish, ("Finish",)))
    progress(12, u"Moving the connector's ring")
    arm = build_arm(template, turn)
    progress(20, u"Building the arm's hinges")
    hinge = good(build_hinge(template, "CI Disposal Hinge", arm, "CI Disposal Arm", add_arm_params, ARM_PARAMS))
    trap = good(build_hinge(template, "CI Disposal Trap", hinge, "CI Disposal Hinge", add_arm_params,
                            ARM_PARAMS + ("Hinge Angle",)))
    size, c, b = dp.SIZE, dp.CENTERS, pt.bend_z(dp.SIZE)
    with Change(trap, "Model the U"):
        bend = DB.Arc.Create(P(0, 0, b), P(-c, 0, b), P(-c / 2, 0, b - c / 2))
        for f in [tube(trap, [bend], size), turned(trap, pt.outlet_leg(size), 0),
                  turned(trap, pt.inlet_leg(size), -c)] + nut(trap, size, -c, pt.inlet_z(size) - pt.NUT_H):
            finish(trap, f, box=BOX)
    return trap


# ---- the disposal -------------------------------------------------------------------------------
def build_body(template):
    """Everything that hangs from the sink. The origin is the drain at the underside of a cast iron sink."""
    doc = new_family(template, "CI Disposal Body", True)
    x, y, z, down = DB.XYZ.BasisX, DB.XYZ.BasisY, DB.XYZ.BasisZ, DB.XYZ(0, 0, -1)
    big, small = pt.circle_radii(dp.SIZE)
    r, k = dp.TUBE_BEND, dp.TUBE_BEND * math.sqrt(0.5)
    with Change(doc, "Model the body"):
        add_param(doc, "Tube Straight", LENGTH, DB.GroupTypeId.Constraints, True, (dp.DROP_START - r) / 12.0)
        for n in BODY_PARAMS[1:]:
            add_param(doc, n, MATERIAL, DB.GroupTypeId.Materials, True)
        outer, inner, low, thick = dp.UPPER_RING
        for f in (turned(doc, dp.COLLAR, 0), rod(doc, P(0, 0, low), z, x, y, thick, outer, inner),
                  rod(doc, P(dp.CLAMP[1], 0, -dp.OUTLET), x, y, z, dp.CLAMP[2], dp.CLAMP[0], big)):
            finish(doc, f, "Mount Finish")
        finish(doc, turned(doc, dp.MOTOR, 0), "Motor Finish")
        bent = tube(doc, [DB.Arc.Create(P(dp.REACH, 0, -dp.OUTLET - r), P(dp.REACH - r, 0, -dp.OUTLET),
                                        P(dp.REACH - r + k, 0, -dp.OUTLET - r + k)),
                          DB.Line.CreateBound(P(dp.REACH - r, 0, -dp.OUTLET), P(dp.PAD[1] + 0.5, 0, -dp.OUTLET))], dp.SIZE)
        tail = rod(doc, P(dp.REACH, 0, -dp.OUTLET - r), down, x, y, dp.DROP_START - r, big, small)
        drive(doc, tail.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Tube Straight")
        half = dp.INLET_D / 2.0
        for f in (turned(doc, dp.CHAMBER, 0), bent, tail,
                  rod(doc, P(dp.PAD[1], 0, -dp.OUTLET), x, y, z, dp.PAD[2], dp.PAD[0], big),
                  rod(doc, P(1.55, 0, dp.INLET_Z), x, y, z, dp.INLET_REACH - 1.55, half, half - 0.1)):
            finish(doc, f, "Body Finish")
    return doc


def build_tube_ring(template):
    """Without the trap: the connector's ring at the bottom of the tube, which only goes up and down."""
    doc = new_family(template, "CI Disposal Drain", True)
    with Change(doc, "Model the ring"):
        add_finish(doc)
        finish(doc, flat_ring(doc, P(0, 0, -dp.NUT_TO_ARM), pt.SEAT_OUT, DB.XYZ.BasisY, DB.XYZ.BasisX))
    return doc


def add_parameters(doc, with_trap):
    G, start = DB.GroupTypeId, dp.pose()
    add_param(doc, "Stainless Sink", YESNO, G.Geometry, True, 1)
    if with_trap:
        add_param(doc, BOX, YESNO, G.Geometry, True, 1)
    add_param(doc, "Trap Drop", LENGTH, G.Geometry, True, start["drop"] / 12.0)
    if with_trap:
        add_param(doc, "Trap Swing", ANGLE, G.Geometry, True, 0.0)
        add_param(doc, "Arm Length", LENGTH, G.Geometry, True, start["arm"] / 12.0)
    for n in dp.FLAGS if with_trap else dp.FLAGS[:1]:
        add_param(doc, n, YESNO, G.Geometry, True)
    fixed = [("Tube Size", pt.SIZES[dp.SIZE]["od"]), ("Datum", dp.DATUM), ("Stainless Offset", dp.STAINLESS),
             ("Outlet Level", dp.OUTLET), ("Longest Drop", dp.DROP_MAX), ("Shortest Drop", dp.DROP_MIN),
             ("Nut to Arm", dp.NUT_TO_ARM), ("Tube Bend", dp.TUBE_BEND)]
    if with_trap:
        fixed += [("Longest Arm", dp.ARM_MAX), ("Shortest Arm", dp.ARM_MIN), ("Bend Radius", pt.BEND_R),
                  ("Ring Setback", dp.RING_SETBACK), ("U Centers", dp.CENTERS)]
        for n, v in (("Swing Limit", dp.SWING_MAX), ("Square Angle", 90.0)):
            add_param(doc, n, ANGLE, G.Constraints, False, math.radians(v))
    for n, v in fixed:
        add_param(doc, n, LENGTH, G.Constraints, False, v / 12.0)
    for n in ("Body Level", "Outlet Distance", "Drop Used", "Trap Level", "Tube Straight") + (
            ("Arm Used", "Arm Straight", "Ring Along") if with_trap else ()):
        add_param(doc, n, LENGTH, G.Data, True)
    for n in ("Swing Used", "Hinge Angle", "Ring Pitch") if with_trap else ():
        add_param(doc, n, ANGLE, G.Data, True)
    for n, f in dp.CORE + (dp.TRAP if with_trap else []):
        try:
            doc.FamilyManager.SetFormula(fam_param(doc, n), f)
        except Exception as ex:
            raise BuildError(u"Formula for '{}' refused: {}".format(n, reason(ex)))
    add_tips(doc, dp.TIPS, pt.CALCULATED)
    del materials[:]
    for param, name, color in (("Finish", "Chrome, Polished", (200, 205, 210)), ("Body Finish", "Disposal Black", (45, 47, 50)),
                               ("Motor Finish", "Disposal Gray", (80, 83, 87)), ("Mount Finish", "Disposal Steel", (185, 190, 195))):
        add_param(doc, param, MATERIAL, G.Materials, False)
        mid = DB.Material.Create(doc, name)
        doc.GetElement(mid).Color = DB.Color(*color)
        doc.FamilyManager.Set(fam_param(doc, param), mid)
        materials.append(mid)
    doc.FamilyManager.RenameCurrentType(dp.TYPE)


def set_pose(doc, step, pose, with_trap=True):
    fm = doc.FamilyManager
    with Change(doc, step):
        fm.Set(fam_param(doc, "Stainless Sink"), pose["stainless"])
        fm.Set(fam_param(doc, "Trap Drop"), pose["drop"] / 12.0)
        if with_trap:
            fm.Set(fam_param(doc, BOX), pose["trap"])
            fm.Set(fam_param(doc, "Trap Swing"), math.radians(pose["swing"]))
            fm.Set(fam_param(doc, "Arm Length"), pose["arm"] / 12.0)


def say(pose):
    return u"stainless {stainless}, trap {trap}, drop {drop}, swing {swing}, arm {arm}".format(**pose)


def add_datum(doc):
    """The plane above the sink everything is measured down from."""
    try:
        view = front_view(doc)
    except BuildError as ex:         # the parts can still go up and down by their offset
        log(u"  {}".format(reason(ex)))
        view = plan_view(doc)
    with Change(doc, "Datum plane"):
        plane = new_plane(doc, view, P(-1, 0, dp.DATUM), P(1, 0, dp.DATUM), DB.XYZ.BasisY)
        plane.Pinned = True
        hide_plane(plane)
    return plane


def level_plane(doc, datum, z, x, name, end=1):
    """A level plane at z, held by a labeled distance below the datum. end: 1 or -1, the order of its ends sets which
    side it faces."""
    view = front_view(doc)
    plane = new_plane(doc, view, P(-end, 0, z), P(end, 0, z), DB.XYZ.BasisY)
    label_distance(doc, view, datum.GetReference(), plane.GetReference(),
                   DB.Line.CreateBound(P(x, 0, dp.DATUM), P(x, 0, z)), name)
    hide_plane(plane)
    return plane


def hang_on_plane(end):
    def attach(doc, datum, sym, x, z, name):
        plane = level_plane(doc, datum, z, -8 if x else -10, name, end)
        return place(doc, plane.GetReference(), sym, DB.XYZ.BasisX, P(x, 0, z))
    return attach


def hang_on_sketch(doc, datum, sym, x, z, name):
    plane = level_plane(doc, datum, z, -8 if x else -10, name)
    return place(doc, DB.SketchPlane.Create(doc, plane.Id).GetPlaneReference(), sym, DB.XYZ.BasisX, P(x, 0, z))


def hang_by_offset(doc, datum, sym, x, z, name):
    """No plane at all: the part's own Offset from Host."""
    height = name + " Height"
    if doc.FamilyManager.get_Parameter(height) is None:
        add_param(doc, height, LENGTH, DB.GroupTypeId.Data, True)
        doc.FamilyManager.SetFormula(fam_param(doc, height), "Datum - {}".format(name))
    inst = place_flat(doc, sym, P(x, 0, 0), DB.XYZ.BasisX)
    drive(doc, inst.get_Parameter(DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM), height)
    return inst


HANG_WAYS = [(u"on its own level plane", hang_on_plane(1)), (u"on its own level plane, other side", hang_on_plane(-1)),
             (u"on a sketch plane on its level plane", hang_on_sketch),
             (u"by its offset", hang_by_offset)]
HANG_POSES = [dp.pose(), dp.pose(stainless=0), dp.pose(drop=4), dp.pose(stainless=0, drop=2), dp.pose(drop=9), dp.pose()]


def hang_error(doc, inst_id, x, key, with_trap):
    for p in HANG_POSES:
        set_pose(doc, "Raise and lower", p, with_trap)
        t = doc.GetElement(inst_id).GetTransform()
        want = (x, 0, dp.expected(p)[key])
        if gap(inch(t.Origin), want) > TOL:
            return u"{}: the part is at {}, expected {}".format(say(p), show(inch(t.Origin)), show(want))
        if t.BasisX.X < 0.999 or t.BasisZ.Z < 0.999:
            return u"{}: the part is turned".format(say(p))
    return None


def hang(doc, datum_id, sym, title, x, key, name, passed, with_trap):
    """Places a nested part that goes up and down with a formula. Returns its id."""
    log(title)
    for way, attach in HANG_WAYS:
        inst_id, before = None, planes_of(doc)
        try:
            set_pose(doc, "Back to the start", dp.pose(), with_trap)
            with Change(doc, "Place " + title):
                inst = attach(doc, doc.GetElement(datum_id), sym, x, dp.expected(dp.pose())[key], name)
                pass_down(doc, inst, passed)
                inst_id = inst.Id
            bad = hang_error(doc, inst_id, x, key, with_trap)
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            check(True, u"{} goes up and down with its boxes and lengths".format(title), way)
            return inst_id
        log(u"  {}: didn't work: {}".format(way, bad))
        remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in before])
    raise BuildError(u"{} can't be moved up and down, last: {}".format(title, bad))


def connector_error(doc, conn_id, p):
    conn = doc.GetElement(conn_id)
    if conn is None:
        return u"Revit deleted the connector"
    want, z = dp.expected(p), conn.CoordinateSystem.BasisZ
    if gap(inch(conn.Origin), want["at"]) > TOL:
        return u"connector at {}, expected {}".format(show(inch(conn.Origin)), show(want["at"]))
    if z.DotProduct(DB.XYZ(*want["way"])) < 0.999:
        return u"connector faces {}, expected {}".format(show((z.X, z.Y, z.Z)), show(want["way"]))
    if abs(conn.Radius * 24 - pt.SIZES[dp.SIZE]["od"]) > TOL:
        return u"connector size is {:.3f}".format(conn.Radius * 24)
    return None


def add_connector(doc, ring_id, with_trap):
    """The waste connector, on the ring wherever that sits. Returns its id."""
    log(u"Waste connector")
    start = dp.pose(trap=1 if with_trap else 0)
    set_pose(doc, "Back to the start", start, with_trap)
    want = dp.expected(start)
    for use_symbol in (True, False):
        cid = try_connector(doc, lambda: [f for o, f in ring_faces(doc.GetElement(ring_id), use_symbol, want["way"])],
                            "waste", want["at"], DB.XYZ(*want["way"]))
        if cid is None:
            continue
        before, bad = len(warnings), None
        try:
            for p in dp.switch_poses() if with_trap else HANG_POSES:
                p = dict(p, trap=p["trap"] if with_trap else 0)
                set_pose(doc, "Switch the boxes", p, with_trap)
                bad = connector_error(doc, cid, p)
                if bad:
                    bad = u"{}: {}".format(say(p), bad)
                    break
            if bad is None and len(warnings) > before:
                bad = warnings[before][1]
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            check(True, u"Waste connector placed", u"it moves and turns with the P Trap box" if with_trap else u"on the tube")
            set_pose(doc, "Back to the start", start, with_trap)
            return cid
        log(u"  it doesn't follow: {}".format(bad))
        with Change(doc, "Remove connector"):
            if doc.GetElement(cid) is not None:
                doc.Delete(cid)
    raise BuildError(u"the waste connector can't be placed or doesn't follow the ring")


def add_flange(doc):
    """What stays at the sink."""
    far, radius, low, length = dp.SCREWS
    with Change(doc, "Sink flange"):
        finish(doc, turned(doc, dp.FLANGE, 0), "Mount Finish")
        for deg in (90, 210, 330):
            a = math.radians(deg)
            finish(doc, rod(doc, P(far * math.cos(a), far * math.sin(a), low), DB.XYZ.BasisZ, DB.XYZ.BasisX, DB.XYZ.BasisY,
                            length, radius), "Mount Finish")


# ---- drag handle --------------------------------------------------------------------------------
def handle_error(doc, line_id, p):
    curve = doc.GetElement(line_id).GeometryCurve
    for i, x in enumerate(dp.HANDLE_XS):
        got, want = inch(curve.GetEndPoint(i)), (x, 0.0, dp.expected(p)["handle"])
        if gap(got, want) > TOL:
            return u"the drag handle is at {}, expected {}".format(show(got), show(want))
    return None


def draw_handle(doc, datum_id, with_trap, own_plane, drop, made):
    """A reference line across the trap, measured from the outlet with Trap Drop. Puts the id of everything it draws in
    made, the line's last."""
    view, datum, before = front_view(doc), doc.GetElement(datum_id), len(warnings)
    p = dp.pose(drop=drop, trap=1 if with_trap else 0)
    set_pose(doc, "Pose to draw the handle in", p, with_trap)
    z, zero = dp.expected(p)["handle"], dp.expected(p)["handle"] + drop
    a, b = dp.HANDLE_XS
    sides = [fixed_plane(doc, plan_view(doc), plane_of(doc, "X"), "X", x, None, u"plane at the handle's end", made)
             for x in (a, b)]
    with Change(doc, "Plane at the outlet"):
        base = level_plane(doc, datum, zero, -12, "Outlet Distance")
        made.append(base.Id)

    def measure(ref, x):
        label_distance(doc, view, base.GetReference(), ref, DB.Line.CreateBound(P(x, 0, zero), P(x, 0, z)), "Trap Drop")

    plane = None
    if own_plane:
        with Change(doc, "Add the handle's plane"):
            plane = new_plane(doc, view, P(a, 0, z), P(b, 0, z), DB.XYZ.BasisY)
            made.append(plane.Id)
            measure(plane.GetReference(), 10)
    with Change(doc, "Add the handle"):
        try:
            on = attempt(doc, lambda: DB.SketchPlane.Create(doc, plane_of(doc, "Y").Id))
        except Exception as ex:
            log(u"    line drawn on a loose plane: {}".format(reason(ex)))
            on = sketch(doc, DB.XYZ.BasisY, DB.XYZ.Zero)
        line = doc.FamilyCreate.NewModelCurve(DB.Line.CreateBound(P(a, 0, z), P(b, 0, z)), on)
        line.ChangeToReferenceLine()
        made.append(line.Id)
        doc.Regenerate()
        measure(line.GeometryCurve.Reference, 12)
        for i, side in enumerate(sides):
            if not lock(doc, view, line.GeometryCurve.GetEndPointReference(i), side.GetReference(),
                        u"end {} of the handle".format(i + 1)):
                raise BuildError(u"the handle's end can't be locked to its plane")
        set_reference(line, WEAK)
        if plane is not None:
            hide_plane(plane)
    for q in HANG_POSES + [dp.pose(drop=1), dp.pose(stainless=0, drop=6), dp.pose()]:
        q = dict(q, trap=1 if with_trap else 0)
        set_pose(doc, "Move the handle", q, with_trap)
        bad = handle_error(doc, made[-1], q)
        if bad:
            raise BuildError(u"{}: {}".format(say(q), bad))
    for step, text in warnings[before:]:
        if not step.startswith(FIXED):              # those have a second way
            raise BuildError(text)


def add_handle(doc, datum_id, with_trap):
    """Returns the ids of what it is made of, the line's last. Empty when no way worked: the length can still be typed."""
    log(u"Drag handle")
    why = u""
    for own_plane in (True, False):
        for drop in dp.HANDLE_DRAW:
            made = []
            try:
                draw_handle(doc, datum_id, with_trap, own_plane, drop, made)
                extra(True, u"{} moves with its value".format(HANDLE),
                      u"{}, drawn at {}".format(u"on its own plane" if own_plane else u"line alone", drop))
                return made
            except Exception as ex:
                why = reason(ex)
                log(u"    didn't work: {}".format(why))
                log_lines()
                drop_handle(doc, made, with_trap)
    extra(False, HANDLE, u"no way worked, last: {}".format(why))
    return []


def drop_handle(doc, made, with_trap):
    remove(doc, list(reversed(made)))
    set_pose(doc, "Back to the start", dp.pose(trap=1 if with_trap else 0), with_trap)


# ---- self-test ----------------------------------------------------------------------------------
def flex(doc, parts, line_id, with_trap):
    """Every state of the boxes through every length and swing. Returns [(ok, name, detail)]."""
    conn_id, body_id, trap_id = parts
    poses, bad, before = dp.flex_poses(with_trap), [], len(warnings)
    log(u"Flex test in the family")
    for n, p in enumerate(poses):
        if n % 5 == 0:
            progress(55 + 25.0 * n / len(poses), u"Testing the family, {} of {}".format(n + 1, len(poses)))
        try:
            set_pose(doc, "Flex", p, with_trap)
            want = dp.expected(p)
            err = connector_error(doc, conn_id, p)
            for iid, name, spot in ((body_id, u"body", (0, 0, want["body"])),
                                    (trap_id, u"trap", (dp.REACH + (dp.CENTERS if with_trap else 0), 0, want["trap"]))):
                got = inch(doc.GetElement(iid).GetTransform().Origin)
                if err is None and gap(got, spot) > TOL:
                    err = u"the {} is at {}, expected {}".format(name, show(got), show(spot))
            if err is None and line_id is not None:
                err = handle_error(doc, line_id, p)
            names = dp.FLAGS if with_trap else dp.FLAGS[:1]
            flags = [bool(doc.FamilyManager.CurrentType.AsInteger(fam_param(doc, f))) for f in names]
            if err is None and flags != want["flags"][:len(names)]:
                err = u"warning boxes are {}".format(flags)
        except Exception as ex:
            err = reason(ex)
        if err:
            bad.append(u"{}: {}".format(say(p), err))
            log(u"    " + bad[-1])
            if len(bad) == 5:        # enough to see the pattern
                break
    try:
        set_pose(doc, "Back to the start", poses[-1], with_trap)
    except Exception as ex:
        bad.append(reason(ex))
    return [(not bad, u"Flex test, {} poses".format(len(poses)), u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u""),
            (len(warnings) == before, u"Flex test: no Revit warnings",
             u"" if len(warnings) == before else warnings[before][1])]


def flex_test(doc, parts, made, with_trap):
    """Purge, then the flex test. When it fails with the drag handle, once more without. Returns whether it is kept."""
    purge(doc, dp.FAMILY, materials)             # before the test, so what is tested is what is saved
    got = flex(doc, parts, made[-1] if made else None, with_trap)
    if made and not all(ok for ok, _, _ in got):
        for ok, name, detail in got:
            if not ok:
                log(u"  with the drag handle: {}: {}".format(name, detail))
        drop_handle(doc, made, with_trap)
        extra(False, HANDLE, u"the flex test failed with it, so it was taken out")
        made = []
        purge(doc, dp.FAMILY, materials)
        got = flex(doc, parts, None, with_trap)
    extra(not purged, u"Purge unused", u"; ".join(sorted(set(purged))) or (
        u"Revit refused {} items, named above".format(sum(kept_back)) if sum(kept_back) else u"nothing left"))
    for ok, name, detail in got:
        check(ok, name, detail)
    return bool(made)


def trap_shows(inst, at):
    """Whether a placed family shows the trap: the round top of its outlet nut is there or not."""
    x = dp.REACH + dp.CENTERS
    return any(n.Z > 0.999 and gap(inch(o - at)[:2], (x, 0)) < 0.05
               for o, n, f in planar_faces(geometry(inst), DB.Transform.Identity, False))


def test_in_project(doc, label, with_handle, with_trap):
    """Loads the family into a new empty project and places it in every state, side by side."""
    log(u"Project test: {}".format(label))
    project = HOST_APP.app.NewProjectDocument(DB.UnitSystem.Imperial)
    open_docs.append(project)
    before = len(warnings)
    fam = doc.LoadFamily(project)
    check(fam.FamilyPlacementType == DB.FamilyPlacementType.OneLevelBased, u"{}: not hosted".format(label),
          unicode(fam.FamilyPlacementType))
    ids = list(fam.GetFamilySymbolIds())
    check(len(ids) == 1, u"{}: one type".format(label), u"{} types".format(len(ids)))
    log_default_type(project, fam)
    levels = sorted(DB.FilteredElementCollector(project).OfClass(DB.Level), key=lambda v: abs(v.Elevation))
    placed = []
    with Change(project, "Place disposals"):
        level = levels[0] if levels else DB.Level.Create(project, 0.0)
        sym = project.GetElement(ids[0])
        sym.Activate()
        project.Regenerate()
        for n, p in enumerate(dp.project_poses(with_trap)):
            at = DB.XYZ((n % 3) * 4.0, (n // 3) * 4.0, level.Elevation)
            inst = project.Create.NewFamilyInstance(at, sym, level, DB.Structure.StructuralType.NonStructural)
            inst.LookupParameter("Stainless Sink").Set(p["stainless"])
            inst.LookupParameter("Trap Drop").Set(p["drop"] / 12.0)
            if with_trap:
                inst.LookupParameter(BOX).Set(p["trap"])
                inst.LookupParameter("Trap Swing").Set(math.radians(p["swing"]))
                inst.LookupParameter("Arm Length").Set(p["arm"] / 12.0)
            placed.append((inst.Id, at, p))
    bad, seen = [], []
    for iid, at, p in placed:
        want, inst = dp.expected(p), project.GetElement(iid)
        found, missing = connectors_of(inst)
        if len(found) != 1:
            bad.append(u"{}: {} connectors {}".format(say(p), len(found), missing).strip())
            continue
        got, z = inch(found[0].Origin - at), found[0].CoordinateSystem.BasisZ
        if gap(got, want["at"]) > TOL or z.DotProduct(DB.XYZ(*want["way"])) < 0.999:
            bad.append(u"{}: connector at {} facing {}, expected {} facing {}".format(
                say(p), show(got), show((z.X, z.Y, z.Z)), show(want["at"]), show(want["way"])))
        if with_trap and trap_shows(inst, at) != bool(p["trap"]):
            seen.append(say(p))
    check(not bad, u"{}: {} placed disposals, one connector each, in the right place".format(label, len(placed)),
          u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u"")
    check(len(warnings) == before, u"{}: no Revit warnings".format(label),
          u"" if len(warnings) == before else warnings[before][1])
    if with_trap:
        extra(not seen, u"{}: the P Trap box shows and hides the trap".format(label), u"; ".join(seen))
    if with_handle:
        see_handles(project.GetElement(placed[0][0]), label, 1)
    close(project)


def test_as_fixture(doc, with_handle, with_trap):
    """What Chris does next by hand, on a throwaway copy."""
    save_as(doc, os.path.join(kit.place_of["temp"], "Category test.rfa"))
    with Change(doc, "Switch category"):
        doc.OwnerFamily.FamilyCategory = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_PlumbingFixtures)
    test_in_project(doc, u"Saved as Plumbing Fixture", with_handle, with_trap)


# ---- the run ------------------------------------------------------------------------------------
def start_family(template, with_trap):
    """The disposal's own document with what moves the connector, and the connector tested. Raises BuildError."""
    part = build_trap(template) if with_trap else build_tube_ring(template)
    name = "CI Disposal Trap" if with_trap else "CI Disposal Drain"
    progress(35, u"Testing the moving connector")
    doc = new_family(template, "Disposal", False)
    try:
        sym = load_into(part, doc, name)
        with Change(doc, "Parameters"):
            add_parameters(doc, with_trap)
        datum_id = add_datum(doc).Id
        passed = ARM_PARAMS + ("Hinge Angle",) if with_trap else ("Finish",)
        x = dp.REACH + (dp.CENTERS if with_trap else 0)
        trap_id = hang(doc, datum_id, sym, u"P-trap" if with_trap else u"Tube end", x, "trap", "Trap Level", passed, with_trap)
        return doc, datum_id, trap_id, add_connector(doc, trap_id, with_trap)
    except Exception:
        log_lines()
        close(doc)
        raise


def run():
    """Builds, tests and saves. Returns the family's path, or None when nothing was saved."""
    template = find_template()
    if template is None:
        raise BuildError(u"Can't find 'Generic Model.rft' under {}".format(HOST_APP.app.FamilyTemplatePath))
    log(u"Template: {}".format(template))
    progress(2, u"Building the connector's ring")
    with_trap = True
    try:
        doc, datum_id, trap_id, conn_id = start_family(template, True)
    except Exception as ex:
        with_trap = False
        extra(False, u"P-trap built in", u"{}. Built without it: connect the separate P-trap family to the tube".format(reason(ex)))
        results[:] = [r for r in results if r[0]]            # they are in the log; this family doesn't have those parts
        del blocked[:]
        doc, datum_id, trap_id, conn_id = start_family(template, False)
    if with_trap:
        extra(True, u"P-trap built in")
    progress(42, u"Modeling the disposal")
    sym = load_into(build_body(template), doc, "CI Disposal Body")
    add_flange(doc)
    body_id = hang(doc, datum_id, sym, u"Disposal body", 0, "body", "Body Level", BODY_PARAMS, with_trap)
    progress(50, u"Adding the drag handle")
    made = add_handle(doc, datum_id, with_trap)
    kept = bool(stage(u"Flex test", flex_test, doc, (conn_id, body_id, trap_id), made, with_trap))
    path = save_family(doc, dp.FAMILY + (u"" if with_trap else u" without P-Trap"))
    progress(82, u"Placing it in a test project")
    stage(u"Project test", test_in_project, doc, u"Generic Model", kept, with_trap)
    progress(91, u"Testing it as a Plumbing Fixture")
    stage(u"Plumbing Fixture test", test_as_fixture, doc, kept, with_trap)
    return rename_failed(path)


kit.press(ui, HOST_APP.app, "Disposal", BUILD, run,
          u"Place one, switch both boxes, drag the handle between the trap's legs, then connect it to a trap adapter.")
