# -*- coding: utf-8 -*-
"""Numbers and pure logic for the P-Trap Builder (Dev panel). No Revit imports, so the cloud checks can test it.

Lengths are inches. Frame of the finished family: the origin is on the arm centerline at the trap
adapter's connection point, +X points into the wall, +Z is up. The U hangs from the elbow at x = -(adapter to trap center) and swings
around the vertical line through it; at swing 0 it points straight away from the wall. The deep escutcheon's
back sits wherever it is dragged, "back" inches behind the origin (negative: in front of it).

Why the hinge is two half hinges: a labeled angle in a Revit family tends to break at 0 and 180 degrees. The U
sits in a chain of two identical hinges, each turned to 90 + swing / 2, so over the whole -150..150 swing each
labeled angle stays between 15 and 165.
"""
import math

HEIGHT = 4.3             # H, inlet nut top to the bottom of the U, both sizes. Chris measured "very close to that" on 1-1/2"
BEND_R = 1.55            # scaled from the sheet's drawing
FLANGE_D = 3.0           # I, deep flange
FLANGE_T = 1.4           # J, deep flange
BACK_MAX = 1.25          # the escutcheon's back can't go further behind the connection point than this
SETBACK = 3.0            # from the escutcheon family's own origin to its back, and from the back's start to the plane
                         # its handle is measured from; keeps both labeled distances above 0
NUT_H = 0.5              # assumed
NUT_BELOW = 0.38         # nut below its lip, the rest is above it
OUTLET_FOOT = -BEND_R - NUT_H                # bottom of the outlet nut: the bend starts at its top, as drawn
RING_BASE = -2.0         # the drain connector's ring is measured up from here, so its offsets stay above 0
MIN_STRAIGHT = 0.5625    # the fab adapter's connection point is about this far inside its face (Chris's screenshot,
                         # 2026-12-22), so a shorter straight part puts the bend in the adapter
HANDLE_SETBACK = 6.0
HANDLE_YS = (HANDLE_SETBACK * 0.1, HANDLE_SETBACK * 0.3)    # the drain handle's line, sideways from the inlet's center:
                         # its middle clears the nut, so it isn't under the connector's grip
RIM_YS = (HANDLE_SETBACK * 0.15, HANDLE_SETBACK * 0.35)     # the escutcheon handle's line: its middle is on the rim, its ends
                         # are never where the drain handle's planes are when it's drawn
HINGE_START = 60.0       # angle each hinge is drawn at
MIN_EDGE = 0.0325        # Revit refuses curves shorter than about 1/32"

# centers: C, the U's legs. arm: the arm's center above the bottom of the U.
# large: measured by Chris on the Dearborn 704GBN-1 he installs (2026-12-23): 3.5 center to center, 5.5 to the top of the
# arm. The Dearborn sheets say 3.1 for C. small: C from the 701-1 sheet, arm height scaled from its drawing.
SIZES = {"small": {"od": 1.25, "wall": 0.054, "limit": 150.0, "centers": 3.1, "arm": 4.55},
         "large": {"od": 1.5, "wall": 0.035, "limit": 150.0, "centers": 3.5, "arm": 4.75}}

# (type name, size, wall tube length D)
# The first one is what Revit places first: 1-1/4" is rare (Chris, 2026-12-22).
TYPES = [(u'1-1/2" x 8-1/8" tube', "large", 8.125),
         (u'1-1/2" x 11-1/8" tube', "large", 11.125),
         (u'1-1/2" x 15" tube', "large", 15.0),
         (u'1-1/4" x 7-1/2" tube', "small", 7.5),
         (u'1-1/4" x 9-1/2" tube', "small", 9.5),
         (u'1-1/4" x 10" tube', "small", 10.0)]

# Formulas of the finished family. Plain names only: a slash or a dash in a name is read as math.
FORMULAS = [("Small Size", "not(Large Size)"),
            ("Escutcheon Distance", "if(Escutcheon Handle < Least Setback, Least Setback, Escutcheon Handle)"),
            ("Shortest Reach", "Bend Radius + Shortest Straight"),
            ("Longest Reach", "Tube Length"),
            ("Arm Used", "if(Adapter to Trap Center > Longest Reach, Longest Reach, "
                         "if(Adapter to Trap Center < Shortest Reach, Shortest Reach, Adapter to Trap Center))"),
            ("Arm Straight", "Arm Used - Bend Radius"),
            # 1.0001: a length typed exactly at the limit must not trip the box on rounding
            ("Arm Out of Range", "or(Adapter to Trap Center > Longest Reach * 1.0001, "
                                 "Adapter to Trap Center < Shortest Reach * 0.9999)"),
            ("Escutcheon Hits Bend", "Arm Straight < Escutcheon Depth + Escutcheon Distance - Escutcheon Setback"),
            ("Swing Used", "if(Trap Swing > Swing Limit, Swing Limit, "
                           "if(Trap Swing < -1 * Swing Limit, -1 * Swing Limit, Trap Swing))"),
            ("Swing Out of Range", "or(Trap Swing > Swing Limit * 1.0001, Trap Swing < -1.0001 * Swing Limit)"),
            ("Hinge Angle", "Square Angle + Swing Used / 2"),
            # where the drain handle's helper planes go, measured from planes Handle Setback to the side
            ("Handle Along", "Handle Setback + U Centers * cos(Swing Used)"),
            ("Handle Near", "Handle Setback * 0.9 + U Centers * sin(Swing Used)"),
            ("Handle Far", "Handle Setback * 0.7 + U Centers * sin(Swing Used)"),
            # what holds the ends of the escutcheon handle's line
            ("Rim Near", "Handle Setback * 0.15"),
            ("Rim Far", "Handle Setback * 0.35")]


# Backup for the drain connector: a ring placed by formula, measured from planes set CARRIER_OFFSET to the side.
CARRIER_OFFSET = 6.0
CARRIER_FORMULAS = [("Drain X", "Carrier Offset + Arm Used + U Centers * cos(Swing Used)"),
                    ("Drain Y", "Carrier Offset + U Centers * sin(Swing Used)")]


# What Revit shows when the mouse rests on a parameter.
TIPS = {"Adapter to Trap Center": u"From the trap adapter's connection point to the center of the arm's down leg, where "
                                  u"the U swings. Type it (more than 0) or drag the handle beside the drain inlet.",
        "Longest Reach": u"The most Adapter to Trap Center can be: the full Tube Length.",
        "Shortest Reach": u"The least Adapter to Trap Center can be: the bend meets the trap adapter there.",
        "Trap Swing": u"Turns the U around the arm's down leg. 0 points straight away from the wall. The inlet nut hits "
                      u"the arm past {:.0f}\xb0 either way on both sizes. On a short arm the wall or the escutcheon can be "
                      u"in the way sooner.".format(max(s["limit"] for s in SIZES.values())),
        "Escutcheon Handle": u"Don't type this. Drag the handle on the escutcheon's back edge to the wall or finish "
                             u"face. It goes no further back than 1-1/4\" behind the connection point.",
        "Escutcheon Hits Bend": u"Checked when the escutcheon runs into the arm's bend. The escutcheon stays where you "
                                u"put it.",
        "Arm Out of Range": u"Checked when Adapter to Trap Center is past a limit. The arm stops at the limit.",
        "Swing Out of Range": u"Checked when Trap Swing is past Swing Limit. The U stops at the limit.",
        "Swing Limit": u"How far the U can turn either way before the inlet nut hits the arm.",
        "Tube Length": u"Cut length of the wall tube, D on the Dearborn sheet."}
CALCULATED = u"Calculated by the family. Don't edit."


def clamp(v, low, high):
    return max(low, min(high, v))


ARM_MIN = BEND_R + MIN_STRAIGHT


def handle_value(back):
    """What Escutcheon Handle reads when the escutcheon's back is dragged to this spot."""
    return SETBACK - back


def back_used(back):
    return min(back, BACK_MAX)


def arm_used(length, tube_length):
    return clamp(length, ARM_MIN, tube_length)


def swing_used(swing, size):
    lim = SIZES[size]["limit"]
    return clamp(swing, -lim, lim)


def hinge_angle(swing, size):
    return 90.0 + swing_used(swing, size) / 2.0


def expected(size, tube_length, length, swing, back=0.0):
    """Where the drain connector and the escutcheon must be, and whether the flags must be on."""
    a = arm_used(length, tube_length)
    s = swing_used(swing, size)
    t = math.radians(180.0 + s)
    c = centers(size)
    return {"inlet": (-a + c * math.cos(t), c * math.sin(t), inlet_z(size)),
            "arm": a, "arm_flag": a != length, "swing_flag": s != swing,
            "escutcheon": (back_used(back) - SETBACK, 0.0, 0.0),
            "hit_flag": a - BEND_R < FLANGE_T - back_used(back)}


def circle_radii(size):
    d = SIZES[size]
    return d["od"] / 2.0, d["od"] / 2.0 - d["wall"]


def centers(size):
    return SIZES[size]["centers"]


def bottom(size):
    return -SIZES[size]["arm"]


def inlet_z(size):
    """Top of the inlet nut, where the drain connector sits."""
    return bottom(size) + HEIGHT


def ring_top(size):
    """The same height, measured from RING_BASE."""
    return inlet_z(size) - RING_BASE


def bend_z(size):
    return bottom(size) + SIZES[size]["od"] / 2.0 + centers(size) / 2.0


def inlet_leg(size):
    """(radius, z) outline turned around the inlet axis: a widened socket for the tailpiece."""
    r, ri = circle_radii(size)
    w, sr, b, top = r - ri, r + 0.01, bend_z(size), inlet_z(size) - (NUT_H - NUT_BELOW)
    return [(ri, b), (r, b), (r, b + 0.24), (sr + w, b + 0.34), (sr + w, top), (sr, top), (sr, b + 0.34),
            (ri, b + 0.24)]


def outlet_leg(size):
    """(radius, z) outline turned around the outlet axis: plain tube that flares under the nut."""
    r, ri = circle_radii(size)
    w, sr, b, foot = r - ri, r + 0.01, bend_z(size), OUTLET_FOOT
    top = foot + NUT_BELOW
    return [(ri, b), (r, b), (r, foot - 0.1), (sr + w, foot), (sr + w, top), (sr, top), (sr, foot),
            (ri, foot - 0.1)]


def nut_radii(size):
    r = SIZES[size]["od"] / 2.0
    return {"outer": r + 0.24, "thread": r + 0.075, "lip": r + 0.015}


def nut_band(size, foot):
    """Octagon corners (x, y), hole radius, bottom z and height of the nut's wrench band."""
    n = nut_radii(size)
    pts = [(n["outer"] * math.cos(math.radians(22.5 + 45 * i)), n["outer"] * math.sin(math.radians(22.5 + 45 * i)))
           for i in range(8)]
    return pts, n["thread"], foot, NUT_BELOW - 0.02


def nut_cap(size, foot):
    """(radius, z) outline of the rounded top that holds the washer."""
    n, lip = nut_radii(size), foot + NUT_BELOW
    return [(n["thread"], lip - 0.02), (n["outer"], lip - 0.02), (n["outer"] - 0.045, lip + 0.12),
            (n["lip"], lip + 0.12), (n["lip"], lip + 0.03), (n["thread"], lip + 0.03)]


# (radius, depth from the wall) of the deep escutcheon, scaled from the sheet's drawing: straight rim, hollow curve,
# cone, small front. It is a shell, so the adapter fits inside. Both sizes share it; only the hole differs.
SHELL_OUT = [(FLANGE_D / 2.0, 0.0), (FLANGE_D / 2.0, 0.19), (1.44, 0.28), (1.255, 0.51), (1.06, 0.86), (0.91, 1.32),
             (0.87, FLANGE_T)]
SHELL_IN = [(0.86, 1.33), (1.01, 0.84), (1.205, 0.485), (1.39, 0.255), (1.45, 0.175), (1.45, 0.0)]


def flange(size):
    """(radius, x) outline turned around the arm centerline. x = 0 is the wall."""
    hole = SIZES[size]["od"] / 2.0 + 0.01
    front = [(hole, FLANGE_T), (hole, SHELL_IN[0][1])]
    return [(r, 0.0 - d) for r, d in SHELL_OUT + front + SHELL_IN]


# The two connectors sit on their own small rings, visible in every type and hidden inside the parts of BOTH
# sizes. A connector on a 1-1/4 part would ride on something that is hidden in the 1-1/2 types.
SEAT_IN = (0.775, 0.812)        # inner and outer radius of the ring in the top of the inlet nut
SEAT_OUT = (0.528, 0.565)       # and of the one inside the bore of the arm, at its end


SEAT_T = 0.04                   # thickness of both


def inlet_seat(size):
    """(radius, z) outline, flush with the top of the inlet nut."""
    (a, b), z = SEAT_IN, inlet_z(size)
    return [(a, z - SEAT_T), (b, z - SEAT_T), (b, z), (a, z)]


def outlet_seat():
    """(radius, x) outline, at the connection point."""
    a, b = SEAT_OUT
    return [(a, 0.0), (b, 0.0), (b, -SEAT_T), (a, -SEAT_T)]


def ring_area(seat):
    """Square inches of the ring's flat face."""
    return math.pi * (seat[1] ** 2 - seat[0] ** 2)


def elbow_down():
    """How far the elbow's down leg reaches below the arm centerline (inside the outlet nut)."""
    return BEND_R + 0.32


def swing_steps(size):
    """Test swings: every 15 degrees, the limits, and past both limits."""
    lim = SIZES[size]["limit"]
    inside = [s for s in range(-150, 151, 15) if abs(s) <= lim]
    return sorted(set([float(s) for s in inside] + [-lim, lim])) + [lim + 20.0, -lim - 20.0]


def arm_steps(tube_length):
    """Test arm lengths: shortest, middle, longest, too long, too short."""
    return [ARM_MIN, round((ARM_MIN + tube_length) / 2.0, 3), tube_length, tube_length + 3.0, 1.0]


# Test spots for the escutcheon's back: at the connection point, behind it, furthest, too far, and in front of it.
BACKS = [0.0, 0.5, BACK_MAX, BACK_MAX + 1.0, -1.0, -4.0]


def flex_poses(size, tube_length, every_swing):
    """[(arm, swing, back)] for one type, back to the start at the end. The longer tubes of a size differ only
    in reach, so they get the middle and both ends of the swing."""
    lim = SIZES[size]["limit"]
    swings = swing_steps(size) if every_swing else [0.0, lim, -lim]
    poses = [(a, s, 0.0) for a in arm_steps(tube_length) for s in swings]
    for k in BACKS:                  # each side of the arm length where the escutcheon meets the bend
        meet = BEND_R + FLANGE_T - back_used(k)
        poses += [(a, 30.0, k) for a in (meet - 0.02, meet + 0.02, 6.0, 0.5)]
    return poses + [(6.0, 0.0, 0.0)]


# Placed in a project: too long, too short with the escutcheon in the bend, and one with the escutcheon pulled out.
PROJECT_POSES = [(6.0, 0.0, 0.0), (99.0, 65.0, -1.0), (1.0, -999.0, 0.5)]
