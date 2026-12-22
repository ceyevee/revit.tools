# -*- coding: utf-8 -*-
"""Numbers and pure logic for the P-Trap Builder (Dev panel). No Revit imports, so the cloud checks can test it.

Lengths are inches. Frame of the finished family: the origin is on the arm centerline at the face of the trap
adapter, +X points into the wall, +Z is up. The U hangs from the elbow at x = -(arm length) and swings around the
vertical line through it; at swing 0 it points straight away from the wall.

Why the hinge is two half hinges: a labeled angle in a Revit family tends to break at 0 and 180 degrees. The U
sits in a chain of two identical hinges, each turned to 90 + swing / 2, so over the whole -150..150 swing each
labeled angle stays between 15 and 165.
"""
import math

CENTERS = 3.1            # C on the Dearborn sheets, both sizes
HEIGHT = 4.3             # H
SLIP = 1.8               # F, top of the inlet nut to the bottom of the outlet nut
BEND_R = 1.55            # scaled from the sheet's drawing
FLANGE_D = 2.8           # I
FLANGE_T = 0.4           # J
NUT_H = 0.5              # assumed
NUT_BELOW = 0.38         # nut below its lip, the rest is above it
ARM_ABOVE_BOTTOM = 4.55  # follows from H, F, the nut and a bend that starts at the top of the nut
BOTTOM = -ARM_ABOVE_BOTTOM
INLET_Z = BOTTOM + HEIGHT                    # top of the inlet nut, where the drain connector sits
OUTLET_FOOT = INLET_Z - SLIP                 # bottom of the outlet nut
MIN_INSERTION = 0.8125   # deepest approximate insertion of Pasco 1942 / 1943 / 1944
ARM_MIN = 2.0            # below this the bend runs into the flange
HINGE_START = 60.0       # angle each hinge is drawn at
MIN_EDGE = 0.0325        # Revit refuses curves shorter than about 1/32"

SIZES = {"small": {"od": 1.25, "wall": 0.054, "limit": 150.0},
         "large": {"od": 1.5, "wall": 0.035, "limit": 145.0}}

# (type name, size, wall tube length D)
TYPES = [(u'1-1/4" x 7-1/2" tube', "small", 7.5),
         (u'1-1/4" x 9-1/2" tube', "small", 9.5),
         (u'1-1/4" x 10" tube', "small", 10.0),
         (u'1-1/2" x 8-1/8" tube', "large", 8.125),
         (u'1-1/2" x 11-1/8" tube', "large", 11.125),
         (u'1-1/2" x 15" tube', "large", 15.0)]

# Formulas of the finished family. Plain names only: a slash or a dash in a name is read as math.
FORMULAS = [("Small Size", "not(Large Size)"),
            ("Arm Max", "Tube Length - Min Insertion"),
            ("Arm Used", "if(Arm Length > Arm Max, Arm Max, if(Arm Length < Arm Min, Arm Min, Arm Length))"),
            ("Arm Straight", "Arm Used - Bend Radius"),
            # 1.0001: a length typed exactly at the limit must not trip the box on rounding
            ("Arm Out of Range", "or(Arm Length > Arm Max * 1.0001, Arm Length < Arm Min * 0.9999)"),
            ("Swing Used", "if(Trap Swing > Swing Limit, Swing Limit, "
                           "if(Trap Swing < -1 * Swing Limit, -1 * Swing Limit, Trap Swing))"),
            ("Swing Out of Range", "or(Trap Swing > Swing Limit * 1.0001, Trap Swing < -1.0001 * Swing Limit)"),
            ("Hinge Angle", "Square Angle + Swing Used / 2")]


# Backup for the drain connector: a ring placed by formula, measured from planes set CARRIER_OFFSET to the side.
CARRIER_OFFSET = 6.0
CARRIER_FORMULAS = [("Drain X", "Carrier Offset + Arm Used + U Centers * cos(Swing Used)"),
                    ("Drain Y", "Carrier Offset + U Centers * sin(Swing Used)")]


def clamp(v, low, high):
    return max(low, min(high, v))


def arm_max(tube_length):
    return tube_length - MIN_INSERTION


def arm_used(length, tube_length):
    return clamp(length, ARM_MIN, arm_max(tube_length))


def swing_used(swing, size):
    lim = SIZES[size]["limit"]
    return clamp(swing, -lim, lim)


def hinge_angle(swing, size):
    return 90.0 + swing_used(swing, size) / 2.0


def expected(size, tube_length, length, swing):
    """Where the drain connector must be, and whether the flags must be on."""
    a = arm_used(length, tube_length)
    s = swing_used(swing, size)
    t = math.radians(180.0 + s)
    return {"inlet": (-a + CENTERS * math.cos(t), CENTERS * math.sin(t), INLET_Z),
            "arm": a, "arm_flag": a != length, "swing_flag": s != swing}


def circle_radii(size):
    d = SIZES[size]
    return d["od"] / 2.0, d["od"] / 2.0 - d["wall"]


def bend_z(size):
    return BOTTOM + SIZES[size]["od"] / 2.0 + CENTERS / 2.0


def inlet_leg(size):
    """(radius, z) outline turned around the inlet axis: a widened socket for the tailpiece."""
    r, ri = circle_radii(size)
    w, sr, b, top = r - ri, r + 0.01, bend_z(size), INLET_Z - (NUT_H - NUT_BELOW)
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


def flange(size):
    """(radius, x) outline turned around the arm centerline. x = 0 is the wall."""
    hole = SIZES[size]["od"] / 2.0 + 0.01
    rim = FLANGE_D / 2.0
    return [(hole, 0.0), (rim, 0.0), (rim, -0.1), (1.2, -0.16), (1.02, -0.25), (hole + 0.08, -0.35),
            (hole + 0.05, -FLANGE_T), (hole, -FLANGE_T)]


# The two connectors sit on their own small rings, visible in every type and buried inside the parts of BOTH
# sizes. A connector on a 1-1/4 part would ride on something that is hidden in the 1-1/2 types.
SEAT_IN = (0.775, 0.812)        # inner and outer radius of the ring in the top of the inlet nut
SEAT_OUT = (0.85, 1.3)          # and of the one in the back of the wall flange


SEAT_T = 0.08                   # thickness of both


def inlet_seat():
    """(radius, z) outline, flush with the top of the inlet nut."""
    a, b = SEAT_IN
    return [(a, INLET_Z - SEAT_T), (b, INLET_Z - SEAT_T), (b, INLET_Z), (a, INLET_Z)]


def outlet_seat():
    """(radius, x) outline, flush with the wall side of the flange."""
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
    m = arm_max(tube_length)
    return [ARM_MIN, round((ARM_MIN + m) / 2.0, 3), m, m + 3.0, 1.0]
