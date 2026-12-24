# -*- coding: utf-8 -*-
"""Numbers and pure logic for the Shower Builder (Dev panel). No Revit imports, so the cloud checks can test it.

Lengths are inches. Frame of the family: the origin is the centerline of the seat, on the finished wall face, at the
shower floor. +X runs along the wall, +Z is up, -Y comes out of the wall into the shower. "Across" is measured from the
seat toward the opening: +X normally, -X with Opening on Left.

Trim only (Chris, 2026-12-24): no wall, no valve body, no connectors. Every part is its own nested family, moved by
labeled distances from two far planes (SIDE to the left, BELOW under the floor), so no labeled distance can reach 0.

The hose keeps its length: two straight legs, two bends and the piece between them always add up to Hose Length. Move
the slider up 2" and the loop comes up 1". It hangs in a plane that is turned with a hinge, from the drop ell close to
the wall to the hook further out.
"""
import math

FAMILY, TYPE = u"ADA Shower Trim", u"Moen T8342"
# Moen T8342EP15 submittal, rev 11/12: 7" and 5" plates, 3-7/16" handle, 30" bar with 28-1/2" between its mounts, 2" drop
# ell, 6-3/4" fixed head reach. Its drawing is marked DO NOT SCALE; shapes without a number only look like it.
MOUNT_INSET = 0.75       # end of the bar to the center of its mount
BAR_MARGIN = 2.0         # the slider stays this far from the mounts
PLATE_T, HUB_OUT = 0.25, 2.25                 # assumed
LEVER = (0.7, 0.5, 0.1)                       # width, thickness, behind the hub's face. Assumed
FLANGE_R, FLANGE_T, POST_R = 1.0, 0.375, 0.45                 # assumed
KNOB = (1.75, 0.7)                            # across the flats, half its width. Clears a 1-1/2" bar
WINDOW_T = 0.0625
HOSE_R, LOOP_R = 0.25, 2.1
OUTLET_DROP, OUTLET_OUT = 2.5, 0.75           # from the drop ell's center: where the hose starts
HOSE_OUT, HOSE_DROP, HOSE_TOP = 2.45, 2.717, 3.724            # from the bar and slider: where the hose starts to hang
                                              # straight, and the length above that, which is part of the hook
SHORTEST_LEG = 0.5
GAP = (3.0, 12.0)        # Elbow to Bar: closer and the loop's bends don't fit, further and the hinge leaves 15 to 165
OUT = (1.75, 4.0)        # Wall to Bar
CODE_HOSE = 59.0         # CBC 11B-608.6 (read through search results)
SIDE, BELOW = 120.0, 60.0
TOLERANCE = 0.01
HANDLE = (1.5, 3.5)      # the drag handle's line, beside the bar
HANDLE_DRAW = (75.0, 31.0)       # slider heights it is drawn at: past the bar, so no other plane is at that height

# When Revit won't make a size adjustable, it comes in steps: (smallest, largest, step)
PLATE_STEPS, HANDLE_STEPS, BAR_STEPS, WINDOW_STEPS = (2.0, 12.0, 0.25), (1.0, 3.0, 0.125), (0.5, 2.0, 0.125), (1.0, 48.0, 1.0)

LENGTH, YESNO = "length", "yesno"
# (name, kind, start, belongs to: "one" shower or the "type")
PARAMS = [("Separate Diverter", YESNO, 1, "one"), ("Fixed Showerhead", YESNO, 1, "one"), ("ADA Window", YESNO, 1, "one"),
          ("Opening on Left", YESNO, 0, "one"),
          ("Valve Height", LENGTH, 44.0, "one"), ("Valve Across", LENGTH, 3.5, "one"),
          ("Diverter Height", LENGTH, 44.0, "one"), ("Diverter Across", LENGTH, 10.0, "one"),
          ("Bar Height", LENGTH, 40.0, "one"), ("Bar Across", LENGTH, 14.0, "one"),
          ("Slider Height", LENGTH, 48.0, "one"),
          ("Elbow Height", LENGTH, 39.0, "one"), ("Elbow to Bar", LENGTH, 4.0, "one"),
          ("Showerhead Height", LENGTH, 80.0, "one"), ("Showerhead Across", LENGTH, 3.5, "one"),
          ("ADA Window Width", LENGTH, 15.0, "one"), ("ADA Window Height", LENGTH, 10.0, "one"),
          ("ADA Window Bottom", LENGTH, 38.0, "one"), ("ADA Window Across", LENGTH, 0.0, "one"),
          ("Square Plates", YESNO, 0, "type"),
          ("Valve Plate Diameter", LENGTH, 7.0, "type"), ("Valve Handle Length", LENGTH, 3.4375, "type"),
          ("Valve Handle Diameter", LENGTH, 1.75, "type"),
          ("Diverter Plate Diameter", LENGTH, 5.0, "type"), ("Diverter Handle Length", LENGTH, 3.4375, "type"),
          ("Diverter Handle Diameter", LENGTH, 1.75, "type"),
          ("Showerhead Plate Diameter", LENGTH, 2.5, "type"),
          ("Bar Length", LENGTH, 30.0, "type"), ("Bar Diameter", LENGTH, 1.0, "type"), ("Wall to Bar", LENGTH, 2.25, "type"),
          ("Hose Length", LENGTH, 59.0, "type")]
KIND = dict((n, k) for n, k, _, _ in PARAMS)
SCOPE = dict((n, s) for n, _, _, s in PARAMS)
FLAGS = ("Height Out of Range", "Across Out of Range", "Hose Under Code", "Hose Out of Reach", "Slider Past Bar")

# lengths that never change, all on the type
FIXED = [("Side", SIDE), ("Below", BELOW), ("Mount Inset", MOUNT_INSET), ("Bar Margin", BAR_MARGIN),
         ("Outlet Drop", OUTLET_DROP), ("Outlet Reach", OUTLET_OUT), ("Hose Reach", HOSE_OUT), ("Hose Drop", HOSE_DROP),
         ("Hose Top", HOSE_TOP), ("Loop Radius", LOOP_R), ("Bend Length", math.pi * LOOP_R), ("Shortest Leg", SHORTEST_LEG), ("Shortest Gap", GAP[0]),
         ("Longest Gap", GAP[1]), ("Shortest Bar Out", OUT[0]), ("Longest Bar Out", OUT[1]), ("Handle Near", HANDLE[0]),
         ("Handle Far", HANDLE[1]), ("Code Hose Length", CODE_HOSE), ("Tolerance", TOLERANCE)]


def across(name):
    return "Side + if(Opening on Left, -1 * {0}, {0})".format(name)


def outside(value, handle=None):
    """A height that leaves the ADA window. With a handle: at any turn of it."""
    up, down = (value + " + " + handle, value + " - " + handle) if handle else (value, value)
    return "or({} > Window Top + Tolerance, {} < ADA Window Bottom - Tolerance)".format(up, down)


def beside(value):
    return "or({0} > ADA Window Across + ADA Window Width + Tolerance, {0} < ADA Window Across - Tolerance)".format(value)


# Formulas: plain names only, a slash or a dash in a name is read as math.
FORMULAS = [
    ("Bar Out", "if(Wall to Bar < Shortest Bar Out, Shortest Bar Out, if(Wall to Bar > Longest Bar Out, Longest Bar Out, Wall to Bar))"),
    ("Gap Used", "if(Elbow to Bar < Shortest Gap, Shortest Gap, if(Elbow to Bar > Longest Gap, Longest Gap, Elbow to Bar))"),
    ("Elbow Across", "Bar Across - Gap Used"),
    ("Valve X", across("Valve Across")), ("Diverter X", across("Diverter Across")), ("Bar X", across("Bar Across")),
    ("Elbow X", across("Elbow Across")), ("Showerhead X", across("Showerhead Across")),
    ("Window X", "Side + if(Opening on Left, -1 * ADA Window Across - ADA Window Width, ADA Window Across)"),
    ("Valve Z", "Below + Valve Height"), ("Diverter Z", "Below + Diverter Height"), ("Bar Z", "Below + Bar Height"),
    ("Upper Mount Z", "Bar Z + Bar Length - 2 * Mount Inset"), ("Elbow Z", "Below + Elbow Height"),
    ("Showerhead Z", "Below + Showerhead Height"), ("Window Z", "Below + ADA Window Bottom"),
    ("Slider Low", "Bar Height + Bar Margin"), ("Slider High", "Bar Height + Bar Length - 2 * Mount Inset - Bar Margin"),
    ("Slider Used", "if(Slider Height < Slider Low, Slider Low, if(Slider Height > Slider High, Slider High, Slider Height))"),
    ("Slider Z", "Below + Slider Used"),
    ("Hose Out", "Bar Out + Hose Reach - Outlet Reach"),
    ("Span", "sqrt(Gap Used * Gap Used + Hose Out * Hose Out)"),
    ("Loop Straight", "Span - 2 * Loop Radius"),
    ("Hose Angle", "if(Opening on Left, atan(Hose Out / Gap Used), 2 * Square Angle - atan(Hose Out / Gap Used))"),
    ("Outlet Level", "Elbow Height - Outlet Drop"), ("Hook Level", "Slider Used - Hose Drop"),
    ("Loop Free", "(Outlet Level + Hook Level + Bend Length + Loop Straight + Hose Top - Hose Length) / 2"),
    ("Loop Limit", "if(Outlet Level < Hook Level, Outlet Level, Hook Level) - Shortest Leg"),
    ("Loop Level", "if(Loop Free > Loop Limit, Loop Limit, Loop Free)"),
    ("Loop Z", "Below + Loop Level"), ("Left Leg", "Outlet Level - Loop Level"), ("Right Leg", "Hook Level - Loop Level"),
    ("Handle Near X", "Bar X + Handle Near"), ("Handle Far X", "Bar X + Handle Far"),
    ("Window Top", "ADA Window Bottom + ADA Window Height"),
    ("Height Out of Range", "or({}, and(Separate Diverter, {}), {})".format(
        outside("Valve Height", "Valve Handle Length"), outside("Diverter Height", "Diverter Handle Length"),
        outside("Slider Height"))),
    ("Across Out of Range", "or({}, and(Separate Diverter, {}), {})".format(
        beside("Valve Across"), beside("Diverter Across"), beside("Bar Across"))),
    ("Hose Under Code", "Hose Length < Code Hose Length - Tolerance"),
    ("Hose Out of Reach", "Loop Free > Loop Limit + Tolerance"),
    ("Slider Past Bar", "or(Slider Height > Slider High + Tolerance, Slider Height < Slider Low - Tolerance)")]
ON_TYPE = ("Bar Out",)
ANGLES = ("Hose Angle",)

# what each part is measured with: across, out of the wall (None: always at the wall or its own fixed distance), up
SPOTS = {"valve": ("Valve X", None, "Valve Z"), "diverter": ("Diverter X", None, "Diverter Z"),
         "bar": ("Bar X", "Bar Out", "Bar Z"), "lower": ("Bar X", None, "Bar Z"), "upper": ("Bar X", None, "Upper Mount Z"),
         "hand": ("Bar X", "Bar Out", "Slider Z"), "elbow": ("Elbow X", None, "Elbow Z"),
         "head": ("Showerhead X", None, "Showerhead Z"), "window": ("Window X", None, "Window Z"),
         "hose": ("Elbow X", None, "Loop Z")}

CALCULATED = u"Calculated. Change the settings above instead."
TIPS = {
    "Separate Diverter": u"Shows the diverter's plate and handle.",
    "Fixed Showerhead": u"Shows the fixed showerhead.",
    "ADA Window": u"Shows the blue window. The warnings keep checking against it when it is off.",
    "Opening on Left": u"Flips the layout for a shower with its opening on the left.",
    "Slider Height": u"Floor to the hand shower's slider. Type it or drag the handle beside the bar. It stops 2\" from the "
                     u"bar's mounts.",
    "Bar Height": u"Floor to the bar's lower mount.",
    "Elbow Height": u"Floor to the center of the drop ell.",
    "Elbow to Bar": u"From the bar back to the drop ell, 3\" to 12\".",
    "ADA Window Width": u"Starts at 15\", the California limit for a transfer shower. The warnings check against the size set here.",
    "ADA Window Height": u"Starts at 10\": 38\" to 48\" above the floor.",
    "ADA Window Bottom": u"Floor to the bottom of the window.",
    "ADA Window Across": u"From the seat's centerline to where the window starts.",
    "Square Plates": u"Square plates and drop ell. The diameters are then the sides of the squares.",
    "Valve Handle Length": u"From the center of the handle to its tip.",
    "Diverter Handle Length": u"From the center of the handle to its tip.",
    "Bar Length": u"End to end. The mounts are 1-1/2\" closer together.",
    "Wall to Bar": u"Finished wall to the center of the bar, 1-3/4\" to 4\".",
    "Hose Length": u"The hose keeps this length wherever the slider is. 59\" is the code minimum.",
    "Height Out of Range": u"Checked when the valve's or diverter's handle can reach outside the ADA window at any turn, or "
                           u"the slider is set outside it.",
    "Across Out of Range": u"Checked when the valve, diverter or bar is outside the ADA window sideways.",
    "Hose Under Code": u"Checked when the hose is shorter than 59\".",
    "Hose Out of Reach": u"Checked when the hose is too short to reach the slider. It is then drawn longer than it is.",
    "Slider Past Bar": u"Checked when Slider Height is past the end of its travel. The slider stops there."}
for _n in ("Valve", "Diverter", "Bar", "Showerhead"):
    TIPS[_n + " Across"] = u"From the seat's centerline toward the opening."


def clamp(v, limits):
    return max(limits[0], min(limits[1], v))


def pose(**changes):
    """Every setting at its start, with changes: names in lower case with _ for the spaces."""
    out = dict((n, v) for n, _, v, _ in PARAMS)
    names = dict((n.lower().replace(" ", "_"), n) for n in out)
    for k, v in changes.items():
        out[names[k]] = v if KIND[names[k]] == YESNO else float(v)
    return out


def say(p):
    """Only what differs from the start."""
    diff = [u"{} {}".format(n, p[n]) for n, _, v, _ in PARAMS if p[n] != v]
    return u", ".join(diff) or u"at the start"


def expected(p, out_limits=OUT):
    """Where everything must be for one pose, worked out without the formulas.
    out_limits: narrower when the family had to be built with the bar at one distance from the wall."""
    way = -1.0 if p["Opening on Left"] else 1.0
    out = clamp(p["Wall to Bar"], out_limits)
    gap = clamp(p["Elbow to Bar"], GAP)
    bar, elbow = way * p["Bar Across"], way * (p["Bar Across"] - gap)
    top_mount = p["Bar Height"] + p["Bar Length"] - 1.5
    low, high = p["Bar Height"] + BAR_MARGIN, top_mount - BAR_MARGIN
    slider = low if p["Slider Height"] < low else min(p["Slider Height"], high)
    start = (elbow, -OUTLET_OUT, p["Elbow Height"] - OUTLET_DROP)
    end = (bar, -(out + HOSE_OUT), slider - HOSE_DROP)
    span = math.hypot(end[0] - start[0], end[1] - start[1])
    around = math.pi * LOOP_R + span - 2 * LOOP_R             # the bends and the piece between them
    free = (start[2] + end[2] + around - (p["Hose Length"] - HOSE_TOP)) / 2.0
    limit = min(start[2], end[2]) - SHORTEST_LEG
    level = min(free, limit)
    w_low, w_side = p["ADA Window Bottom"], p["ADA Window Across"]
    w_top, w_end = w_low + p["ADA Window Height"], w_side + p["ADA Window Width"]
    handles = [("Valve", True), ("Diverter", p["Separate Diverter"])]
    tall = [(p[n + " Height"], p[n + " Handle Length"]) for n, on in handles if on] + [(p["Slider Height"], 0)]
    wide = [p[n + " Across"] for n, on in handles if on] + [p["Bar Across"]]
    t = TOLERANCE
    return {"valve": (way * p["Valve Across"], 0.0, p["Valve Height"]),
            "diverter": (way * p["Diverter Across"], 0.0, p["Diverter Height"]),
            "bar": (bar, -out, p["Bar Height"]), "lower": (bar, 0.0, p["Bar Height"]), "upper": (bar, 0.0, top_mount),
            "hand": (bar, -out, slider), "elbow": (elbow, 0.0, p["Elbow Height"]),
            "head": (way * p["Showerhead Across"], 0.0, p["Showerhead Height"]),
            "window": (w_side if way > 0 else -w_end, 0.0, w_low), "hose": (elbow, -OUTLET_OUT, level),
            "start": start, "end": end, "span": span, "legs": (start[2] - level, end[2] - level),
            "drawn": start[2] + end[2] - 2 * level + around + HOSE_TOP,          # the length of the hose as drawn
            "handle": p["Slider Height"], "out": out,
            "flags": [any(h + r > w_top + t or h - r < w_low - t for h, r in tall),
                      any(a > w_end + t or a < w_side - t for a in wide),
                      p["Hose Length"] < CODE_HOSE - t, free > limit + t,
                      p["Slider Height"] > high + t or p["Slider Height"] < low - t]}


UP, DOWN, FRONT, RIGHT = (0, 0, 1), (0, 0, -1), (0, -1, 0), (1, 0, 0)


def disc(d):
    return math.pi * d * d / 4.0


def plate(d, square):
    return d * d if square else disc(d)


def faces(p, out_limits=OUT):
    """Flat faces that must be there or not: [(what, point, direction, area, round, there)]. A round face is known by its
    center, any other only by its plane."""
    e = expected(p, out_limits)

    def off(spot, x, y, z):
        return (spot[0] + x, spot[1] + y, spot[2] + z)

    out, square = [], p["Square Plates"]
    for key, name, on in (("valve", "Valve", 1), ("diverter", "Diverter", p["Separate Diverter"])):
        at = e[key]
        out += [(name + " plate", off(at, 0, -PLATE_T, 0), FRONT, plate(p[name + " Plate Diameter"], square), not square, on),
                (name + " handle", off(at, 0, -HUB_OUT, 0), FRONT, disc(p[name + " Handle Diameter"]), True, on),
                (name + " handle's tip", off(at, 0, 0, -p[name + " Handle Length"]), DOWN, LEVER[0] * LEVER[1], False, on)]
    out.append(("showerhead plate", off(e["head"], 0, -PLATE_T, 0), FRONT, plate(p["Showerhead Plate Diameter"], square),
                not square, p["Fixed Showerhead"]))
    out.append(("bar's top", off(e["bar"], 0, 0, p["Bar Length"] - MOUNT_INSET), UP, disc(p["Bar Diameter"]), True, 1))
    for key in ("lower", "upper"):
        out.append((key + " mount", off(e[key], 0, -FLANGE_T, 0), FRONT, disc(2 * FLANGE_R), True, 1))
        out.append((key + " mount's post", off(e[key], 0, -e["out"], 0), FRONT, disc(2 * POST_R), True, 1))
    out.append(("slider's knob", off(e["hand"], KNOB[1], 0, 0), RIGHT, None, False, 1))
    w, h = p["ADA Window Width"], p["ADA Window Height"]
    for what, d, a in (("front", FRONT, w * h), ("side", RIGHT, WINDOW_T * h), ("top", UP, WINDOW_T * w)):
        out.append(("window's " + what, off(e["window"], w, -WINDOW_T, h), d, a, False, p["ADA Window"]))
    return out


def hose_faces(p, out_limits=OUT):
    """The two ends of the hose, where they meet the vacuum breaker and the hook."""
    e = expected(p, out_limits)
    return [("hose at the drop ell", e["start"], UP, disc(2 * HOSE_R), True, 1),
            ("hose at the hook", e["end"], UP, disc(2 * HOSE_R), True, 1)]


# ---- outlines -----------------------------------------------------------------------------------
# The drop ell with its vacuum breaker, from its center: (radius, distance) from the wall, then (radius, height).
ELL = [(0.0, 0.0), (1.0, 0.0), (0.66, 1.2), (0.6, 1.25), (0.0, 1.25)]
ELL_SQUARE = [(1.0, 0.0, 0.3), (0.75, 0.3, 1.25)]              # half its side, from, to
THREAD = [(0.0, -0.4), (0.41, -0.4), (0.41, -1.2), (0.0, -1.2)]
BREAKER = [(0.0, -1.13), (0.43, -1.13), (0.48, -1.35), (0.53, -1.65), (0.56, -2.0), (0.56, -2.25), (0.53, -2.5), (0.0, -2.5)]
HOSE_NUT = [(0.0, -2.5), (0.35, -2.5), (0.35, -3.0), (0.3, -3.4), (0.0, -3.4)]

# The hook and hand shower, from the center of the bar at the slider's height. Points are (out of the wall, up).
TILT = math.radians(18.0)
LEAN = (math.sin(TILT), math.cos(TILT))        # the hand shower's direction in the hook, away from the wall
HOOK = (HOSE_OUT + 1.772 * LEAN[0], 0.551)     # center of the hook
HOOK_R, HOOK_BORE, HOOK_H, HOOK_GAP = 0.56, 0.365, 0.787, 0.51               # its slot faces away from the wall
COLLAR = (1.0, 0.525, 0.45)                    # from, radius, length
NECK_R, ARM_R = 0.4, 0.275
CONE = [(0.0, 0.0), (0.315, 0.0), (0.315, -0.9), (0.28, -1.26), (0.0, -1.26)]          # along LEAN, from the hand shower's foot
WAND_R, HEAD_D = 0.575, 3.3125                 # 3-5/16" head on the sheet
HEAD_AXIS = (-0.65, 0.76)                      # from the face of the head to its back
HEAD = [(0.0, 0.0), (HEAD_D / 2 - 0.12, 0.0), (HEAD_D / 2, 0.12), (HEAD_D / 2, 0.31), (1.5, 0.6), (1.2, 0.9), (0.75, 1.17),
        (0.3, 1.31), (0.0, 1.34)]              # radius, from the face
WAND_END, HEAD_AT = (4.29, 5.31), (5.16, 5.04)                 # from the foot. 8-1/8" from the foot to the top of the head

HOSE_BEND = 5.5                                # where the hose leaves the hand shower
ARM = [(1.3, 0.0), (2.0, 0.0), (2.47, 0.47)]   # from the collar to the back of the hook
ARM_BEND = 0.5

# The fixed showerhead, from the center of its plate: 6-3/4" out.
SHOWER_ARM = [(0.0, 0.0), (3.2, 0.0), (5.1, -1.9)]             # (out, up), bent where it turns
SHOWER_ARM_R, SHOWER_BEND = 0.42, 1.0
SHOWER_HEAD = [(0.0, 0.0), (0.55, 0.0), (0.6, 0.45), (0.95, 1.05), (1.6, 1.5), (1.75, 1.62), (1.75, 1.72), (0.0, 1.72)]
                                                               # radius, along the arm from its end


def foot():
    """Bottom of the hand shower, on top of the hook: (out, up)."""
    return HOOK[0] + LEAN[0] * HOOK_H / 2, HOOK[1] + LEAN[1] * HOOK_H / 2


def on_hand(points):
    """(out, up) of points given from the hand shower's foot."""
    f = foot()
    return [(f[0] + a, f[1] + b) for a, b in points]


def hose_top():
    """The piece of hose that belongs to the hand shower: from its cone down to where it hangs straight."""
    f, low = foot(), CONE[-1][1] + 0.05
    a = (f[0] + LEAN[0] * low, f[1] + LEAN[1] * low)
    k = (a[0] - HOSE_OUT) / LEAN[0]
    return rounded([a, (HOSE_OUT, a[1] - LEAN[1] * k), (HOSE_OUT, -HOSE_DROP)], HOSE_BEND)


def hook_slot():
    """The open sleeve of the hook: (across, away from the wall) of its four corners and of the middle of its arcs."""
    g = HOOK_GAP / 2.0
    outer, inner = math.sqrt(HOOK_R ** 2 - g * g), math.sqrt(HOOK_BORE ** 2 - g * g)
    return (g, outer), (0, -HOOK_R), (-g, outer), (-g, inner), (0, -HOOK_BORE), (g, inner)


def arc_from(start, way, end):
    """A point halfway on the arc that leaves start in direction way and gets to end."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    side = (-way[1], way[0])
    r = (dx * dx + dy * dy) / (2.0 * (dx * side[0] + dy * side[1]))          # signed
    c = (start[0] + side[0] * r, start[1] + side[1] * r)
    mid = ((start[0] + end[0]) / 2.0 - c[0], (start[1] + end[1]) / 2.0 - c[1])
    k = abs(r) / math.hypot(*mid)
    return c[0] + mid[0] * k, c[1] + mid[1] * k


def rounded(points, r):
    """[(a, b)] lines and [(a, b, middle)] arcs along a path of points, bent with radius r."""
    out, at = [], points[0]
    for i in range(1, len(points) - 1):
        p, q, n = points[i - 1], points[i], points[i + 1]
        u = [(q[k] - p[k]) / math.hypot(q[0] - p[0], q[1] - p[1]) for k in (0, 1)]
        v = [(n[k] - q[k]) / math.hypot(n[0] - q[0], n[1] - q[1]) for k in (0, 1)]
        turn = math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))
        t = r * math.tan(turn / 2.0)
        a, b = tuple(q[k] - u[k] * t for k in (0, 1)), tuple(q[k] + v[k] * t for k in (0, 1))
        out += [(at, a), (a, b, arc_from(a, u, b))]
        at = b
    return out + [(at, points[-1])]


# ---- test poses ---------------------------------------------------------------------------------
def start_poses():
    """Each part is moved through these right after it is placed, there and back."""
    return [pose(),
            pose(opening_on_left=1),
            pose(valve_height=40, valve_across=-6, diverter_height=52, diverter_across=0, bar_height=30, bar_across=20,
                 slider_height=50, elbow_height=60, elbow_to_bar=8, showerhead_height=72, showerhead_across=-10,
                 ada_window_bottom=30, ada_window_across=5, wall_to_bar=3.5, bar_length=42, hose_length=72),
            pose(opening_on_left=1, elbow_to_bar=1, wall_to_bar=1, slider_height=99, bar_across=5),
            pose()]


def flex_poses():
    one = [dict(separate_diverter=0), dict(fixed_showerhead=0), dict(ada_window=0), dict(square_plates=1),
           dict(opening_on_left=1), dict(separate_diverter=0, fixed_showerhead=0, ada_window=0, square_plates=1, opening_on_left=1),
           dict(separate_diverter=0, diverter_height=60, diverter_across=30),
           dict(slider_height=42), dict(slider_height=55), dict(slider_height=66.5), dict(slider_height=90), dict(slider_height=20),
           dict(valve_plate_diameter=5, valve_handle_length=5, valve_handle_diameter=1.25),
           dict(diverter_plate_diameter=7, diverter_handle_length=2, diverter_handle_diameter=2.5),
           dict(valve_plate_diameter=9, diverter_plate_diameter=3, showerhead_plate_diameter=4, square_plates=1),
           dict(bar_length=24, bar_diameter=1.5), dict(bar_length=48, bar_diameter=0.75, slider_height=80),
           dict(bar_length=48, slider_height=99), dict(wall_to_bar=3), dict(wall_to_bar=1), dict(wall_to_bar=9),
           dict(hose_length=69), dict(hose_length=84, slider_height=42), dict(hose_length=48),
           dict(hose_length=30, slider_height=66), dict(elbow_to_bar=3), dict(elbow_to_bar=12), dict(elbow_to_bar=1),
           dict(elbow_to_bar=30, opening_on_left=1), dict(elbow_height=78), dict(elbow_height=78, opening_on_left=1, slider_height=60),
           dict(ada_window_width=30, ada_window_height=20, ada_window_bottom=30, ada_window_across=-4),
           dict(ada_window_width=8, opening_on_left=1, ada_window_across=3), dict(valve_height=41, diverter_height=45),
           dict(valve_across=16), dict(bar_across=15), dict(bar_across=16, separate_diverter=0), dict(diverter_across=-1),
           dict(valve_across=-8, diverter_across=0, showerhead_across=0, bar_across=-14, showerhead_height=84)]
    return [pose(**c) for c in one] + start_poses()[1:]


def project_poses():
    """Placed in a project, instance settings only."""
    return [pose(**c) for c in (dict(), dict(opening_on_left=1), dict(separate_diverter=0, fixed_showerhead=0, ada_window=0),
                                dict(slider_height=60), dict(slider_height=99, elbow_height=78, elbow_to_bar=8),
                                dict(ada_window_width=30, ada_window_height=20, valve_height=30, opening_on_left=1))]


def second_type():
    """The type duplicated in the project, the way another product is set up."""
    return pose(square_plates=1, valve_plate_diameter=6, valve_handle_length=4, valve_handle_diameter=1.5,
                diverter_plate_diameter=4, diverter_handle_length=2.5, diverter_handle_diameter=1.25,
                showerhead_plate_diameter=3, bar_length=36, bar_diameter=1.25, wall_to_bar=2.75, hose_length=69)
