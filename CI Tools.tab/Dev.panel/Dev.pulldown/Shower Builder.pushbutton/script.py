# -*- coding: utf-8 -*-
__title__ = "Shower Builder"
__doc__ = ("Builds the ADA shower trim family, tests its check boxes, sizes and positions and saves the family and a "
           "report. Works in new documents only: the open model is not touched.")

# Structure (every part is a plain Generic Model family; the main one only places them):
#   ADA Shower Trim     all parameters and formulas, the slider's drag handle
#     Trim (twice)      plate, hub and lever of the valve and the diverter
#     Mount (twice)     flange and post of the slide bar
#     Bar, Hand         the bar; the slider with its hook, the hand shower and the first piece of hose
#     Elbow, Head       drop ell with vacuum breaker; fixed showerhead
#     Window            the blue ADA window
#     Turn > Hose > Bend    the hose: a hinge that points it from the drop ell to the hook, the U, its far half
# The hose is the part most likely to fail in Revit. Then the family is built without it.

import math
import os

from pyrevit import DB, HOST_APP
import ci_famkit as kit
import ci_famparts as parts
import ci_shower as sh
import ci_ui
from ci_famkit import (
    add_param, add_tips, blocked, build_hinge, BuildError, Change, check, close, drive, extra, fam_param, find_template,
    fixed_plane, gap, inch, kept_back, load_into, log, log_default_type, log_lines, loops, new_family, open_docs,
    P, plan_view, plane_of, planes_of, progress, purge, purged, reason, remove, rename_failed, results, save_as,
    save_family, see_handles, show, sketch, stage, TOL, warnings)
from ci_famparts import (
    add_formula, adjustable, aligned_box, block, DOWN, flat_faces, has_face, hold, mount, origin_error, OUT, path, pipe, rod,
    round_solid, spun, square_solid, X, Y, Z)

BUILD = "1.0"
ui = ci_ui.UI("Shower Builder", build=BUILD, dev=True)

LENGTH, ANGLE, YESNO = DB.SpecTypeId.Length, DB.SpecTypeId.Angle, DB.SpecTypeId.Boolean.YesNo
MATERIAL = DB.SpecTypeId.Reference.Material
SIZES, SHOWS = DB.GroupTypeId.Constraints, DB.GroupTypeId.Visibility
HANDLE = u"Slider drag handle"
HOSE_PARAMS = ("Left Leg", "Right Leg", "Loop Straight", "Span", "Finish")
materials = []          # ids of the materials, never purged
rough = []              # sizes that only come in steps
limits = [sh.OUT]       # how far from the wall the bar can be


# ---- the nested parts ---------------------------------------------------------------------------
def new_part(template, name, sizes=(), boxes=("Shown",)):
    """A nested family with its lengths [(name, inches)], check boxes and material."""
    doc = new_family(template, name, True)
    with Change(doc, "Parameters"):
        for n, v in sizes:
            add_param(doc, n, LENGTH, SIZES, True, v / 12.0)
        for n in boxes:
            add_param(doc, n, YESNO, SHOWS, True, 0 if n == "Square" else 1)
        add_param(doc, "Finish", MATERIAL, DB.GroupTypeId.Materials, True)
    return doc


def finish(doc, forms, box="Shown"):
    """Material for every solid. box: they show while it is on (None: always, or already set)."""
    for f in forms:
        if box:
            drive(doc, f.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM), box)
        drive(doc, f.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM), "Finish")


def sized(doc, name, title, got):
    """Material for the result of an adjustable solid, and remembers the ones that only come in steps."""
    forms, any_size = got
    with Change(doc, "Finish " + name):
        finish(doc, forms, None)
    if not any_size and title not in rough:
        rough.append(title)
    return forms


def round_or_square(doc):
    """The boxes behind round and square plates."""
    add_formula(doc, "Round Shown", "and(Shown, not(Square))", YESNO)
    add_formula(doc, "Square Shown", "and(Shown, Square)", YESNO)


def add_plate(doc, sizes):
    with Change(doc, "Round or square"):
        round_or_square(doc)
    steps, t = sh.PLATE_STEPS, sh.PLATE_T
    sized(doc, "Plate", u"plate diameters", round_solid(doc, "Plate", "Round Shown", DB.XYZ.Zero, OUT, X, Z, t, sizes, steps))
    sized(doc, "Plate", u"square plates", square_solid(doc, "Plate", "Square Shown", t, sizes, steps))


def build_trim(template):
    """Plate, hub and lever. The lever hangs down from the center."""
    doc = new_part(template, "CI Shower Trim", [("Plate", 7.0), ("Handle", 1.75), ("Handle Length", 3.4375)],
                   ("Shown", "Square"))
    add_plate(doc, (4.0, 9.0))
    sized(doc, "Handle", u"handle diameters", round_solid(
        doc, "Handle", "Shown", P(0, -sh.PLATE_T, 0), OUT, X, Z, sh.HUB_OUT - sh.PLATE_T, (1.25, 2.5), sh.HANDLE_STEPS))
    w, t, back = sh.LEVER
    near, far = -sh.HUB_OUT + back, -sh.HUB_OUT + back + t
    with Change(doc, "Lever"):
        lever = block(doc, DB.XYZ.Zero, DOWN, [P(-w / 2, near, 0), P(w / 2, near, 0), P(w / 2, far, 0), P(-w / 2, far, 0)], 3.4375)
        drive(doc, lever.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Handle Length")
        finish(doc, [lever])
    return doc


def build_mount(template):
    doc = new_part(template, "CI Shower Mount", [("Bar Out", 2.25)])
    with Change(doc, "Flange and post"):
        post = rod(doc, DB.XYZ.Zero, OUT, X, Z, 2.25, sh.POST_R)
        drive(doc, post.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Bar Out")
        finish(doc, [rod(doc, DB.XYZ.Zero, OUT, X, Z, sh.FLANGE_T, sh.FLANGE_R), post])
    return doc


def build_bar(template):
    doc = new_part(template, "CI Shower Bar", [("Bar Length", 30.0), ("Bar Diameter", 1.0)])
    forms = sized(doc, "Bar Diameter", u"slide bar diameter", round_solid(
        doc, "Bar Diameter", "Shown", P(0, 0, -sh.MOUNT_INSET), Z, X, Y, 30.0, (0.75, 1.5), sh.BAR_STEPS))
    with Change(doc, "Length of the bar"):
        for f in forms:
            drive(doc, f.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Bar Length")
    return doc


def side_point(p):
    """(out of the wall, up) in the plane across the wall."""
    return P(0, -p[0], p[1])


def side_way(a, b):
    n = math.hypot(a, b)
    return DB.XYZ(0, -a / n, b / n)


def build_hand(template):
    """Slider knob, bent arm, open hook, and the hand shower standing in it. The origin is the bar's center."""
    doc = new_part(template, "CI Shower Hand")
    lean, away = side_way(*sh.LEAN), side_way(sh.LEAN[1], -sh.LEAN[0])
    foot, half = sh.foot(), sh.KNOB[0] / 2.0
    with Change(doc, "Slider and hook"):
        corner = half * math.tan(math.radians(22.5))
        ring = [(half, corner), (corner, half), (-corner, half), (-half, corner), (-half, -corner), (-corner, -half),
                (corner, -half), (half, -corner)]
        start, radius, length = sh.COLLAR
        forms = [block(doc, P(-sh.KNOB[1], 0, 0), X, [P(-sh.KNOB[1], y, z) for y, z in ring], 2 * sh.KNOB[1]),
                 rod(doc, P(0, -half, 0), OUT, X, Z, start - half + 0.1, sh.NECK_R),
                 rod(doc, P(0, -start, 0), OUT, X, Z, length, radius),
                 pipe(doc, path(sh.rounded(sh.ARM, sh.ARM_BEND), side_point), X, sh.ARM_R)]
        low = side_point(sh.HOOK) - lean * (sh.HOOK_H / 24.0)
        a, back, b, c, front, d = [low + X * (i / 12.0) + away * (j / 12.0) for i, j in sh.hook_slot()]
        slot = DB.CurveArray()
        for curve in (DB.Arc.Create(a, b, back), DB.Line.CreateBound(b, c), DB.Arc.Create(c, d, front),
                      DB.Line.CreateBound(d, a)):
            slot.Append(curve)
        forms.append(doc.FamilyCreate.NewExtrusion(True, loops(slot), sketch(doc, lean, low), sh.HOOK_H / 12.0))
        finish(doc, forms)
    with Change(doc, "Hand shower"):
        end, face = sh.on_hand([sh.WAND_END, sh.HEAD_AT])
        axis, side = side_way(*sh.HEAD_AXIS), side_way(sh.HEAD_AXIS[1], -sh.HEAD_AXIS[0])
        finish(doc, [spun(doc, sh.CONE, side_point(foot), lean, X),
                     pipe(doc, path([(foot, end, sh.arc_from(foot, sh.LEAN, end))], side_point), X, sh.WAND_R),
                     spun(doc, sh.HEAD, side_point(face), axis, side),
                     pipe(doc, path(sh.hose_top(), side_point), X, sh.HOSE_R)])
    return doc


def build_elbow(template):
    """The drop ell with its vacuum breaker and the nut of the hose."""
    doc = new_part(template, "CI Shower Elbow", boxes=("Shown", "Square"))
    with Change(doc, "Drop ell"):
        round_or_square(doc)
        finish(doc, [spun(doc, sh.ELL, DB.XYZ.Zero, OUT, X)], "Round Shown")
        finish(doc, [block(doc, P(0, -a, 0), OUT, [P(-h, -a, -h), P(h, -a, -h), P(h, -a, h), P(-h, -a, h)], b - a)
                     for h, a, b in sh.ELL_SQUARE], "Square Shown")
        finish(doc, [spun(doc, o, P(0, -sh.OUTLET_OUT, 0), Z, X) for o in (sh.THREAD, sh.BREAKER, sh.HOSE_NUT)])
    return doc


def build_head(template):
    doc = new_part(template, "CI Shower Head", [("Plate", 2.5)], ("Shown", "Square"))
    add_plate(doc, (4.0, 3.0))
    a, b = sh.SHOWER_ARM[-2:]
    way = side_way(b[0] - a[0], b[1] - a[1])
    with Change(doc, "Arm and showerhead"):
        finish(doc, [pipe(doc, path(sh.rounded(sh.SHOWER_ARM, sh.SHOWER_BEND), side_point), X, sh.SHOWER_ARM_R),
                     spun(doc, sh.SHOWER_HEAD, side_point(b), way, X)])
    return doc


def build_window(template):
    doc = new_part(template, "CI Shower Window", [("Width", 15.0), ("Height", 10.0)])
    t = sh.WINDOW_T

    def one(height):
        form = block(doc, DB.XYZ.Zero, X, [P(0, 0, 0), P(0, -t, 0), P(0, -t, height), P(0, 0, height)], 15.0)
        drive(doc, form.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Width")
        return form
    sized(doc, "Height", u"ADA window height", adjustable(
        doc, "Height", "Shown",
        [(u"top locked to a plane", lambda: aligned_box(doc, t, (0, None), (15.0, "Width"), (0, None), (10.0, "Height")))],
        lambda h: ((0, -t, 0), (0, -1, 0), 15.0 * h, False), (20.0, 6.0), sh.WINDOW_STEPS, one))
    return doc


# ---- the hose -----------------------------------------------------------------------------------
def hose_sizes(p):
    e = sh.expected(p, limits[0])
    return {"Left Leg": e["legs"][0], "Right Leg": e["legs"][1], "Loop Straight": e["span"] - 2 * sh.LOOP_R, "Span": e["span"]}


def leg(doc, name, length):
    form = rod(doc, DB.XYZ.Zero, Z, X, Y, length, sh.HOSE_R)
    drive(doc, form.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), name)
    return form


def bend(doc, way):
    """A quarter turn from the leg at the origin to the bottom of the loop, toward way (1 or -1 along X)."""
    r, k = sh.LOOP_R, sh.LOOP_R * (1 - math.sqrt(0.5))
    return pipe(doc, [DB.Arc.Create(DB.XYZ.Zero, P(way * r, 0, -r), P(way * k, 0, -r * math.sqrt(0.5)))], Y, sh.HOSE_R)


def hose_ends(inst, sizes, turned=0.0):
    """None when both top ends of the hose are where these sizes put them."""
    found, c, s = flat_faces(inst), math.cos(turned), math.sin(turned)
    for name, x in (("Left Leg", 0.0), ("Right Leg", sizes["Span"])):
        at = (x * c, x * s, sizes[name])
        if not has_face(found, at, (0, 0, 1), sh.disc(2 * sh.HOSE_R), True):
            return u"no end of the hose at {}".format(show(at))
    return None


def build_hose(template):
    """The U: one leg at the origin, the other slides along X. Both legs and the piece at the bottom get their length."""
    first = hose_sizes(sh.pose())
    far = new_part(template, "CI Shower Bend", [("Right Leg", first["Right Leg"])], ())
    with Change(far, "Far half of the loop"):
        finish(far, [leg(far, "Right Leg", first["Right Leg"]), bend(far, -1)], None)
    doc = new_part(template, "CI Shower Hose", [(n, first[n]) for n in HOSE_PARAMS[:-1]], ())
    with Change(doc, "Near half of the loop"):
        flat = rod(doc, P(sh.LOOP_R, 0, -sh.LOOP_R), X, Y, Z, first["Loop Straight"], sh.HOSE_R)
        drive(doc, flat.get_Parameter(DB.BuiltInParameter.EXTRUSION_END_PARAM), "Loop Straight")
        finish(doc, [leg(doc, "Left Leg", first["Left Leg"]), bend(doc, 1), flat], None)
    sym = load_into(far, doc, "CI Shower Bend")
    bad = u""
    for by_plane in (False, True):
        inst_id, had, before = None, planes_of(doc), len(warnings)
        try:
            with Change(doc, "Far half of the hose"):
                inst = kit.place_flat(doc, sym, P(first["Span"], 0, 0), X)
                hold(doc, inst, plane_of(doc, "X"), "X", first["Span"], "Span", by_plane)
                kit.pass_down(doc, inst, ("Right Leg", "Finish"))
                inst_id = inst.Id
            for p in sh.start_poses():
                want = hose_sizes(p)
                with Change(doc, "Stretch the hose"):
                    for n, v in want.items():
                        doc.FamilyManager.Set(fam_param(doc, n), v / 12.0)
                bad = origin_error(doc.GetElement(inst_id), (want["Span"], 0, 0))
                if bad:
                    break
            else:
                bad = warnings[before][1] if len(warnings) > before else None
        except Exception as ex:
            bad = reason(ex)
            log_lines()
        if bad is None:
            return doc
        log(u"  the hose's far half, {}: {}".format(u"by a plane" if by_plane else u"by a dimension", bad))
        remove(doc, [inst_id] + [i for u, i in planes_of(doc).items() if u not in had])
        with Change(doc, "Back to the start"):
            for n, v in first.items():
                doc.FamilyManager.Set(fam_param(doc, n), v / 12.0)
    raise BuildError(u"the hose can't be stretched, last: {}".format(bad))


def build_turn(template):
    """The hose on a hinge."""
    first = hose_sizes(sh.pose())

    def prepare(doc):
        for n in HOSE_PARAMS[:-1]:
            add_param(doc, n, LENGTH, SIZES, True, first[n] / 12.0)
        add_param(doc, "Finish", MATERIAL, DB.GroupTypeId.Materials, True)
    doc = build_hinge(template, "CI Shower Turn", build_hose(template), "CI Shower Hose", prepare, HOSE_PARAMS)
    if blocked:
        raise BuildError(u"no way worked for the hinge of the hose")
    return doc


# ---- the family ---------------------------------------------------------------------------------
def add_parameters(doc):
    G, spec = DB.GroupTypeId, {sh.LENGTH: LENGTH, sh.YESNO: YESNO}
    for n, kind, v, scope in sh.PARAMS:
        add_param(doc, n, spec[kind], G.Geometry, scope == "one", v if kind == sh.YESNO else v / 12.0)
    for n in sh.FLAGS:
        add_param(doc, n, YESNO, G.Geometry, True)
    for n, v in sh.FIXED:
        add_param(doc, n, LENGTH, G.Constraints, False, v / 12.0)
    add_param(doc, "Square Angle", ANGLE, G.Constraints, False, math.pi / 2)
    for n, _ in sh.FORMULAS:
        if n not in sh.FLAGS:
            add_param(doc, n, ANGLE if n in sh.ANGLES else LENGTH, G.Data, n not in sh.ON_TYPE)
    for n, f in sh.FORMULAS:
        try:
            doc.FamilyManager.SetFormula(fam_param(doc, n), f)
        except Exception as ex:
            raise BuildError(u"Formula for '{}' refused: {}".format(n, reason(ex)))
    add_tips(doc, sh.TIPS, sh.CALCULATED)
    del materials[:]
    for param, name, color, clear in (("Finish", "Chrome, Polished", (200, 205, 210), 0),
                                      ("Window Finish", "ADA Window Blue", (31, 116, 200), 60)):
        add_param(doc, param, MATERIAL, G.Materials, False)
        mid = DB.Material.Create(doc, name)
        made = doc.GetElement(mid)
        made.Color, made.Transparency = DB.Color(*color), clear
        doc.FamilyManager.Set(fam_param(doc, param), mid)
        materials.append(mid)
    doc.FamilyManager.RenameCurrentType(sh.TYPE)


def set_pose(doc, step, p):
    """Sets only what changes: Revit works the whole family out again after every one."""
    fm = doc.FamilyManager
    with Change(doc, step):
        for n, v in sorted(p.items()):
            param = fam_param(doc, n)
            if sh.KIND[n] == sh.YESNO:
                if fm.CurrentType.AsInteger(param) != v:
                    fm.Set(param, v)
            elif abs(fm.CurrentType.AsDouble(param) * 12.0 - v) > 1e-6:
                fm.Set(param, v / 12.0)


def to_start(doc):
    set_pose(doc, "Back to the start", sh.pose())


PLATES = {"Square": "Square Plates", "Finish": "Finish"}


def trim(name, **more):
    return dict(PLATES, Plate=name + " Plate Diameter", Handle=name + " Handle Diameter",
                **dict({"Handle Length": name + " Handle Length"}, **more))


# (key in ci_shower, title, family, what is handed down to it)
PARTS = [("valve", u"Valve trim", "trim", trim("Valve")),
         ("diverter", u"Diverter trim", "trim", trim("Diverter", Shown="Separate Diverter")),
         ("lower", u"Lower bar mount", "mount", {"Bar Out": "Bar Out", "Finish": "Finish"}),
         ("upper", u"Upper bar mount", "mount", {"Bar Out": "Bar Out", "Finish": "Finish"}),
         ("elbow", u"Drop ell", "elbow", PLATES),
         ("head", u"Fixed showerhead", "head", dict(PLATES, Shown="Fixed Showerhead", Plate="Showerhead Plate Diameter")),
         ("window", u"ADA window", "window", {"Width": "ADA Window Width", "Height": "ADA Window Height", "Shown": "ADA Window",
                                              "Finish": "Window Finish"}),
         ("bar", u"Slide bar", "bar", {"Bar Length": "Bar Length", "Bar Diameter": "Bar Diameter", "Finish": "Finish"}),
         ("hand", u"Hand shower", "hand", {"Finish": "Finish"})]
BUILDERS = {"trim": build_trim, "mount": build_mount, "bar": build_bar, "hand": build_hand, "elbow": build_elbow,
            "head": build_head, "window": build_window}


def heading(p):
    """Which way the hose points."""
    e = sh.expected(p, limits[0])
    a, b = e["start"], e["end"]
    return math.atan2(b[1] - a[1], b[0] - a[0])


def move_error(doc, inst_id, key):
    """Moves one part through every position. None or what went wrong."""
    before = len(warnings)
    for p in sh.start_poses():
        set_pose(doc, "Move a part", p)
        inst = doc.GetElement(inst_id)
        bad = origin_error(inst, sh.expected(p, limits[0])[key], X * (-1 if key == "hose" else 1))
        if bad is None and key == "hose":
            bad = hose_ends_at(inst, p)
        if bad:
            return u"{}: {}".format(sh.say(p), bad)
    return warnings[before][1] if len(warnings) > before else None


def hose_ends_at(inst, p):
    found = flat_faces(inst)
    for what, at, way, area, is_round, _ in sh.hose_faces(p, limits[0]):
        if not has_face(found, at, way, area, is_round):
            return u"no {} at {}".format(what, show(at))
    return None


def place_part(doc, bases, sym, key, title, passed):
    """Returns the id of the nested part, once it moves the way it should."""
    log(title)
    names, spot = list(sh.SPOTS[key]), sh.expected(sh.pose(), limits[0])[key]
    inst_id, way = mount(doc, title, sym, spot, names, bases, X * (-1 if key == "hose" else 1), passed,
                         lambda: to_start(doc), lambda i: move_error(doc, i, key))
    check(True, u"{} moves with its settings".format(title), way)
    return inst_id


def fix_bar(doc):
    """The bar at one distance from the wall, when Revit won't move it in and out."""
    at = sh.pose()["Wall to Bar"]
    with Change(doc, "Bar at a fixed distance"):
        for n in ("Shortest Bar Out", "Longest Bar Out"):
            doc.FamilyManager.Set(fam_param(doc, n), at / 12.0)
    limits[0] = (at, at)


def place_bar_parts(doc, bases, symbols):
    """The bar and what rides on it also move away from the wall. Returns {key: id}."""
    todo = [q for q in PARTS if sh.SPOTS[q[0]][1]]
    done, had = {}, planes_of(doc)
    try:
        for key, title, family, passed in todo:
            done[key] = place_part(doc, bases, symbols[family], key, title, passed)
        extra(True, u"Wall to Bar can be changed")
    except Exception as ex:
        log(u"  can't move the bar away from the wall: {}".format(reason(ex)))
        remove(doc, list(done.values()) + [i for u, i in planes_of(doc).items() if u not in had])
        fix_bar(doc)
        for key, title, family, passed in todo:
            log(title)
            spot = sh.expected(sh.pose(), limits[0])[key]
            names = (sh.SPOTS[key][0], None, sh.SPOTS[key][2])
            done[key], way = mount(doc, title, symbols[family], spot, names, bases, X, passed, lambda: to_start(doc),
                                   lambda i, k=key: move_error(doc, i, k))
            check(True, u"{} moves with its settings".format(title), way)
        extra(False, u"Wall to Bar can be changed", u"it stays 2-1/4\"")
    return done


def add_hose(doc, bases, template):
    """Returns the hose's id, or None: then the family does without."""
    held, had = len(results), planes_of(doc)
    try:
        sym = load_into(build_turn(template), doc, "CI Shower Turn")
        passed = dict((n, n) for n in HOSE_PARAMS[:-1])
        hose_id = place_part(doc, bases, sym, "hose", u"Hose", dict(passed, **{"Finish": "Finish", "Hinge Angle": "Hose Angle"}))
        extra(True, u"Hose follows the slider")
        return hose_id
    except Exception as ex:
        log_lines()
        results[held:] = [r for r in results[held:] if r[0]]     # they are in the log; this family has no hose
        del blocked[:]
        extra(False, u"Hose follows the slider", u"{}. Built without a hose".format(reason(ex)))
        remove(doc, [i for u, i in planes_of(doc).items() if u not in had])
        return None


# ---- drag handle --------------------------------------------------------------------------------
def handle_error(doc, line_id, p):
    curve, e = doc.GetElement(line_id).GeometryCurve, sh.expected(p, limits[0])
    for i, x in enumerate(sh.HANDLE):
        got, want = inch(curve.GetEndPoint(i)), (e["bar"][0] + x, 0.0, e["handle"])
        if gap(got, want) > TOL:
            return u"the drag handle is at {}, expected {}".format(show(got), show(want))
    return None


def draw_handle(doc, bases, height, own_plane, made):
    before, p = len(warnings), sh.pose(slider_height=height)
    set_pose(doc, "Pose to draw the handle in", p)
    bar = sh.expected(p, limits[0])["bar"][0]
    with Change(doc, "Floor and ends for the handle"):
        floor = parts.pinned_level(doc, 0)
        made.append(floor.Id)
        ends = []
        for n, (x, name) in enumerate(zip(sh.HANDLE, ("Handle Near X", "Handle Far X"))):
            ends.append(parts.moving_plane(doc, doc.GetElement(bases[0]), "X", bar + x, name, side=2 + n))
            made.append(ends[-1].Id)
    parts.height_line(doc, floor, ends, height, "Slider Height", own_plane, made)
    for q in sh.start_poses() + [sh.pose(slider_height=20), sh.pose(slider_height=66, bar_across=9), sh.pose()]:
        set_pose(doc, "Move the handle", q)
        bad = handle_error(doc, made[-1], q)
        if bad:
            raise BuildError(u"{}: {}".format(sh.say(q), bad))
    for step, text in warnings[before:]:
        raise BuildError(text)


def drop_handle(doc, made):
    remove(doc, list(reversed(made)))
    to_start(doc)


def add_handle(doc, bases):
    """Returns the ids of what it is made of, the line's last. Empty when no way worked: the height can still be typed."""
    log(u"Drag handle")
    why = u""
    for own_plane in (True, False):
        for height in sh.HANDLE_DRAW:
            made = []
            try:
                draw_handle(doc, bases, height, own_plane, made)
                extra(True, u"{} moves with its value".format(HANDLE),
                      u"{}, drawn at {}".format(u"on its own plane" if own_plane else u"line alone", height))
                return made
            except Exception as ex:
                why = reason(ex)
                log(u"    didn't work: {}".format(why))
                log_lines()
                drop_handle(doc, made)
    extra(False, HANDLE, u"no way worked, last: {}".format(why))
    return []


# ---- self-test ----------------------------------------------------------------------------------
def pose_error(inst_of, found_of, p):
    """Every part in its place and its solids the right size. None or what's wrong."""
    e = sh.expected(p, limits[0])
    for key in sorted(inst_of):
        bad = origin_error(inst_of[key], e[key], X * (-1 if key == "hose" else 1))
        if bad:
            return u"{}: {}".format(key, bad)
    want = sh.faces(p, limits[0]) + (sh.hose_faces(p, limits[0]) if "hose" in inst_of else [])
    found = found_of()
    for what, at, way, area, is_round, there in want:
        if there and not has_face(found, at, way, area, is_round):
            return u"no {} at {}".format(what, show(at))
    return None


def flex(doc, placed, line_id):
    """Every check box, size and position. Returns [(ok, name, detail)]."""
    poses, bad, before = sh.flex_poses(), [], len(warnings)
    log(u"Flex test in the family")
    for n, p in enumerate(poses):
        if n % 4 == 0:
            progress(66 + 18.0 * n / len(poses), u"Testing the family, {} of {}".format(n + 1, len(poses)))
        try:
            set_pose(doc, "Flex", p)
            insts = dict((k, doc.GetElement(i)) for k, i in placed.items())
            err = pose_error(insts, lambda: [f for k in sorted(insts) for f in flat_faces(insts[k])], p)
            if err is None and line_id is not None:
                err = handle_error(doc, line_id, p)
            flags = [bool(doc.FamilyManager.CurrentType.AsInteger(fam_param(doc, f))) for f in sh.FLAGS]
            if err is None and flags != sh.expected(p, limits[0])["flags"]:
                err = u"warning boxes are {}".format(flags)
        except Exception as ex:
            err = reason(ex)
        if err:
            bad.append(u"{}: {}".format(sh.say(p), err))
            log(u"    " + bad[-1])
            if len(bad) == 5:        # enough to see the pattern
                break
    try:
        to_start(doc)
    except Exception as ex:
        bad.append(reason(ex))
    return [(not bad, u"Flex test, {} poses".format(len(poses)), u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u""),
            (len(warnings) == before, u"Flex test: no Revit warnings",
             u"" if len(warnings) == before else warnings[before][1])]


def flex_test(doc, placed, made):
    """Purge, then the flex test. When it fails with the drag handle, once more without. Returns whether it is kept."""
    purge(doc, sh.FAMILY, materials)             # before the test, so what is tested is what is saved
    got = flex(doc, placed, made[-1] if made else None)
    if made and not all(ok for ok, _, _ in got):
        for ok, name, detail in got:
            if not ok:
                log(u"  with the drag handle: {}: {}".format(name, detail))
        drop_handle(doc, made)
        extra(False, HANDLE, u"the flex test failed with it, so it was taken out")
        made = []
        purge(doc, sh.FAMILY, materials)
        got = flex(doc, placed, None)
    extra(not purged, u"Purge unused", u"; ".join(sorted(set(purged))) or (
        u"Revit refused {} items, named above".format(sum(kept_back)) if sum(kept_back) else u"nothing left"))
    for ok, name, detail in got:
        check(ok, name, detail)
    return bool(made)


def set_values(element, p, scope):
    for n, v in sorted(p.items()):
        if sh.SCOPE[n] == scope:
            element.LookupParameter(n).Set(v if sh.KIND[n] == sh.YESNO else v / 12.0)


def test_in_project(doc, label, with_handle, with_hose):
    """Loads the family into a new empty project and places it in every state, side by side, and once with a second type."""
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
    with Change(project, "Place showers"):
        level = levels[0] if levels else DB.Level.Create(project, 0.0)
        sym = project.GetElement(ids[0])
        sym.Activate()
        project.Regenerate()
        other = sym.Duplicate("Other sizes")
        other.Activate()
        set_values(other, sh.second_type(), "type")
        project.Regenerate()
        for n, (p, s) in enumerate([(p, sym) for p in sh.project_poses()] + [(sh.second_type(), other)]):
            at = DB.XYZ((n % 4) * 8.0, (n // 4) * 8.0, level.Elevation)
            inst = project.Create.NewFamilyInstance(at, s, level, DB.Structure.StructuralType.NonStructural)
            set_values(inst, p, "one")
            placed.append((inst.Id, at, p))
    bad, seen = [], []
    for iid, at, p in placed:
        found = flat_faces(project.GetElement(iid), False, at)
        wrong = [what for what, o, way, area, is_round, there in
                 sh.faces(p, limits[0]) + (sh.hose_faces(p, limits[0]) if with_hose else [])
                 if there and not has_face(found, o, way, area, is_round)]
        if wrong:
            bad.append(u"{}: no {}".format(sh.say(p), u", ".join(wrong)))
        want = sh.faces(p, limits[0])
        shown = [(o, way, area) for _, o, way, area, _, there in want if there and area is not None]
        still = [what for what, o, way, area, is_round, there in want       # not one that looks the same as another part's
                 if not there and has_face(found, o, way, area, is_round) and not has_face(shown, o, way, area, is_round)]
        if still:
            seen.append(u"{}: {}".format(sh.say(p), u", ".join(still)))
    check(not bad, u"{}: {} placed showers, everything in its place and size".format(label, len(placed)),
          u"{} failed, first: {}".format(len(bad), bad[0]) if bad else u"")
    check(len(warnings) == before, u"{}: no Revit warnings".format(label),
          u"" if len(warnings) == before else warnings[before][1])
    extra(not seen, u"{}: the check boxes hide their parts".format(label), u"; ".join(seen))
    if with_handle:
        see_handles(project.GetElement(placed[0][0]), label, 1)
    close(project)


def test_as_fixture(doc, with_handle, with_hose):
    """What Chris does next by hand, on a throwaway copy."""
    save_as(doc, os.path.join(kit.place_of["temp"], "Category test.rfa"))
    with Change(doc, "Switch category"):
        doc.OwnerFamily.FamilyCategory = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_PlumbingFixtures)
    test_in_project(doc, u"Saved as Plumbing Fixture", with_handle, with_hose)


# ---- the run ------------------------------------------------------------------------------------
def run():
    """Builds, tests and saves. Returns the family's path, or None when nothing was saved."""
    del rough[:]
    limits[0] = sh.OUT
    template = find_template()
    if template is None:
        raise BuildError(u"Can't find 'Generic Model.rft' under {}".format(HOST_APP.app.FamilyTemplatePath))
    log(u"Template: {}".format(template))
    doc = new_family(template, "Shower", False)
    symbols = {}
    for n, name in enumerate(("trim", "head", "bar", "window", "mount", "elbow", "hand")):
        progress(2 + 3 * n, u"Modeling the parts, {} of 7".format(n + 1))
        log(u"Part: {}".format(name))
        symbols[name] = load_into(BUILDERS[name](template), doc, "CI Shower " + name[0].upper() + name[1:])
    if rough:
        extra(False, u"Any size works", u"these come in steps, the nearest one shows: {}".format(u", ".join(rough)))
    else:
        extra(True, u"Any size works")
    with Change(doc, "Parameters"):
        add_parameters(doc)
    side = fixed_plane(doc, plan_view(doc), plane_of(doc, "X"), "X", -sh.SIDE, None, u"plane at the side", [])
    with Change(doc, "Plane under the floor"):
        below = parts.pinned_level(doc, -sh.BELOW)
    bases = (side.Id, plane_of(doc, "Y").Id, below.Id)
    placed = {}
    for n, (key, title, family, passed) in enumerate([q for q in PARTS if not sh.SPOTS[q[0]][1]]):
        progress(24 + 3 * n, u"Placing the {}".format(title[0].lower() + title[1:] if title[:3] != u"ADA" else title))
        placed[key] = place_part(doc, bases, symbols[family], key, title, passed)
    progress(46, u"Placing the slide bar")
    placed.update(place_bar_parts(doc, bases, symbols))
    progress(53, u"Building the hose")
    hose_id = add_hose(doc, bases, template)
    if hose_id is not None:
        placed["hose"] = hose_id
    progress(62, u"Adding the drag handle")
    made = add_handle(doc, bases)
    kept = bool(stage(u"Flex test", flex_test, doc, placed, made))
    path_ = save_family(doc, sh.FAMILY + (u"" if hose_id is not None else u" without Hose"))
    progress(86, u"Placing it in a test project")
    stage(u"Project test", test_in_project, doc, u"Generic Model", kept, hose_id is not None)
    progress(93, u"Testing it as a Plumbing Fixture")
    stage(u"Plumbing Fixture test", test_as_fixture, doc, kept, hose_id is not None)
    return rename_failed(path_)


kit.press(ui, HOST_APP.app, "Shower", BUILD, run,
          u"Place one on a wall face at the seat's centerline, drag the slider, then try the check boxes and sizes.")
