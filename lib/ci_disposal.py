# -*- coding: utf-8 -*-
"""Numbers and pure logic for the Disposal Builder (Dev panel). No Revit imports, so the cloud checks can test it.

Lengths are inches. Frame of the family: the origin is the center of the drain at the underside of the sink, +X points to
the outlet, +Z is up. Everything hangs from two level planes that are measured down from a datum plane above the sink, so
no labeled distance can reach 0.

The P-trap is the 1-1/2" one of ci_ptrap (Chris's Dearborn 704GBN-1). Here the U stays put under the tube and the arm
swings, the other way round from the P-trap family, because this one hangs from the disposal and not from the wall.

One waste connector serves both states of the P Trap box: on, it is at the wall end of the arm; off, it moves to the
bottom of the tube and turns down. A hidden part's connector stays active in Revit, so two connectors would leave one open.
"""
import math

import ci_ptrap as pt

SIZE = "large"
# InSinkErator Badger 5 submittal H1026-24D-83-10. Its drawing is not to one scale: only its written numbers are used.
OVERALL = 11.5
BODY_D = 6.3125
OUTLET = 6.0             # sink to the center of the outlet
STAINLESS = 0.5          # "add 1/2" when stainless steel sinks are used". Assumed: the whole disposal hangs lower by that
REACH = 5.0              # center of the disposal to the center of the tube
DROP_MAX = 4.0           # center of the outlet to the end of the tube
# not on the sheet
TUBE_BEND = 1.24         # scaled from the photo
DROP_MIN = 2.0           # the bend ends 1.24 below the outlet, then the tube needs some length in the nut
DROP_START = 3.0         # 1" of the 4" tube is taken to sit inside the trap (assumed)
INLET_Z, INLET_REACH, INLET_D = -2.96, 3.25, 0.875      # dishwasher inlet: scaled, scaled, assumed. Looks only

ARM_START = 6.0
ARM_MIN, ARM_MAX = pt.ARM_MIN, 15.0          # 15: the longest 1-1/2" wall tube Dearborn lists
SWING_MAX = pt.SIZES[SIZE]["limit"]
CENTERS = pt.centers(SIZE)
NUT_TO_ARM = -pt.inlet_z(SIZE)               # the arm's center is this far above the top of the trap's inlet nut

DATUM = 6.0              # the datum plane, above the sink
RING_SETBACK = 10.0      # the connector ring's place along the arm is measured from here, behind the outlet leg
RING_ON, RING_OFF = 135.0, 45.0      # the ring's hinge, well away from 0 and 180
HANDLE_XS = (6.1, 7.3)   # the drag handle's line, between the U's legs: its middle is clear of the connector's grip
HANDLE_DRAW = (5.0, DROP_START)

FAMILY = u"Badger 5 Disposal"
TYPE = u"Badger 5"

# Formulas. Plain names only: a slash or a dash in a name is read as math, so the box is called P Trap.
CORE = [("Body Level", "if(Stainless Sink, Datum + Stainless Offset, Datum)"),
        ("Outlet Distance", "Body Level + Outlet Level"),
        ("Drop Used", "if(Trap Drop > Longest Drop, Longest Drop, if(Trap Drop < Shortest Drop, Shortest Drop, Trap Drop))"),
        ("Trap Level", "Outlet Distance + Drop Used - Nut to Arm"),
        ("Tube Straight", "Drop Used - Tube Bend"),
        # 1.0001: a length typed exactly at the limit must not trip the box on rounding
        ("Drop Out of Range", "or(Trap Drop > Longest Drop * 1.0001, Trap Drop < Shortest Drop * 0.9999)")]
TRAP = [("Arm Used", "if(Arm Length > Longest Arm, Longest Arm, if(Arm Length < Shortest Arm, Shortest Arm, Arm Length))"),
        ("Arm Straight", "Arm Used - Bend Radius"),
        ("Swing Used", "if(P Trap, if(Trap Swing > Swing Limit, Swing Limit, "
                       "if(Trap Swing < -1 * Swing Limit, -1 * Swing Limit, Trap Swing)), Square Angle * 0)"),
        ("Hinge Angle", "Square Angle + Swing Used / 2"),
        # the ring turns around a point Nut to Arm behind it, so turning it down also lowers it to the nut's top
        ("Ring Along", "if(P Trap, Ring Setback + Arm Used - Nut to Arm, Ring Setback - U Centers)"),
        ("Ring Pitch", "if(P Trap, Square Angle * 1.5, Square Angle / 2)"),
        ("Arm Out of Range", "and(P Trap, or(Arm Length > Longest Arm * 1.0001, Arm Length < Shortest Arm * 0.9999))"),
        ("Swing Out of Range", "and(P Trap, or(Trap Swing > Swing Limit * 1.0001, Trap Swing < -1.0001 * Swing Limit))")]
FLAGS = ("Drop Out of Range", "Arm Out of Range", "Swing Out of Range")

TIPS = {"Stainless Sink": u"On for stainless: the disposal hangs 1/2\" lower. Off for cast iron.",
        "P Trap": u"Shows the P-trap and puts the waste connector at the end of its arm. Off: bare tube, with the connector "
                  u"at its bottom, facing down.",
        "Trap Drop": u"From the center of the outlet down to the top of the trap's inlet nut. Type it (more than 0) or "
                     u"drag the handle between the legs of the trap.",
        "Trap Swing": u"Turns the trap's arm. 0 points straight away from the disposal. The arm hits the inlet nut past "
                      u"{:.0f}\xb0 either way. The disposal or the wall can be in the way sooner.".format(SWING_MAX),
        "Arm Length": u"From the center of the trap's outlet leg to the trap adapter's connection point.",
        "Drop Out of Range": u"Checked when Trap Drop is past a limit. The tube stops at the limit.",
        "Arm Out of Range": u"Checked when Arm Length is past a limit. The arm stops at the limit.",
        "Swing Out of Range": u"Checked when Trap Swing is past a limit. The arm stops at the limit."}

# (radius, z) outlines turned around the drain's center. From the photo on the sheet unless a number above says otherwise.
R = BODY_D / 2.0
FLANGE = [(1.55, 0.0), (2.59, 0.0), (2.67, -0.08), (2.67, -0.32), (2.55, -0.36), (1.95, -0.3), (1.63, -0.42),
          (1.63, -1.6), (1.55, -1.6)]          # stays at the sink; its neck reaches into the collar, also 1/2" lower
COLLAR = [(1.72, -0.9), (1.72, -1.75), (2.35, -1.75), (2.5, -1.9), (2.5, -2.2), (2.38, -2.4), (2.1, -2.46),
          (1.64, -2.3), (1.64, -0.9)]
UPPER_RING = (2.55, 1.73, -1.55, 0.34)         # outer radius, inner radius, bottom, thickness
SCREWS = (2.4, 0.125, -1.74, 1.44)             # distance from the center, radius, bottom, length
CHAMBER = [(1.6, -1.8), (1.6, -2.5), (1.76, -2.5), (1.76, -3.26), (2.56, -4.76), (R, -4.76), (R, -4.98), (2.95, -5.0),
           (2.95, -5.92), (R, -5.94), (R, -6.13), (2.95, -6.15), (2.95, -7.63), (0.0, -7.63), (0.0, -6.6), (2.4, -6.6),
           (2.4, -4.9), (1.45, -3.3), (1.45, -1.8)]
MOTOR = [(0.0, -7.63), (R + 0.06, -7.63), (R + 0.06, -7.82), (R, -7.88), (R, 0.06 - OVERALL), (R - 0.06, -OVERALL),
         (0.0, -OVERALL)]
PAD = (1.0, 2.6, 0.8)                          # radius, from x, length: where the tube bolts on
CLAMP = (0.975, 3.4, 0.12)


def drop_used(drop):
    return pt.clamp(drop, DROP_MIN, DROP_MAX)


def arm_used(length):
    return pt.clamp(length, ARM_MIN, ARM_MAX)


def swing_used(swing):
    return pt.clamp(swing, -SWING_MAX, SWING_MAX)


def pose(stainless=1, trap=1, drop=DROP_START, swing=0.0, arm=ARM_START):
    return {"stainless": stainless, "trap": trap, "drop": float(drop), "swing": float(swing), "arm": float(arm)}


def expected(p):
    """Where the connector must be and which way it faces, for one pose, and everything that moves with it."""
    lower = STAINLESS if p["stainless"] else 0.0
    nut = -(OUTLET + lower + drop_used(p["drop"]))
    out = {"body": -lower, "trap": nut + NUT_TO_ARM, "handle": -(OUTLET + lower + p["drop"])}
    if p["trap"]:
        a, turn = arm_used(p["arm"]), math.radians(swing_used(p["swing"]))
        out["at"] = (REACH + CENTERS + a * math.cos(turn), a * math.sin(turn), nut + NUT_TO_ARM)
        out["way"] = (math.cos(turn), math.sin(turn), 0.0)
    else:
        out["at"], out["way"] = (REACH, 0.0, nut), (0.0, 0.0, -1.0)
    out["flags"] = [drop_used(p["drop"]) != p["drop"], bool(p["trap"]) and arm_used(p["arm"]) != p["arm"],
                    bool(p["trap"]) and swing_used(p["swing"]) != p["swing"]]
    return out


def ring_place(trap, arm):
    """(Ring Along, Ring Pitch, center, direction) in the arm's own family, where the arm points to -X."""
    if trap:
        return RING_SETBACK + arm - NUT_TO_ARM, RING_ON, (-arm, 0.0, 0.0), (-1.0, 0.0, 0.0)
    return RING_SETBACK - CENTERS, RING_OFF, (CENTERS, 0.0, -NUT_TO_ARM), (0.0, 0.0, -1.0)


# The arm family's own test: there and back, with the box on and off.
RING_STEPS = [(1, ARM_START), (0, ARM_START), (1, ARM_MAX), (0, ARM_MIN), (1, ARM_MIN), (1, ARM_MAX), (1, ARM_START)]


def switch_poses():
    """First test of the moving connector, before anything else is built."""
    return [pose(), pose(trap=0), pose(), pose(trap=0, swing=90), pose(swing=90), pose(swing=-150, arm=15),
            pose(stainless=0, trap=0, drop=4), pose(stainless=0, drop=2), pose(swing=170, arm=1), pose()]


def flex_poses(with_trap=True):
    """Both boxes in all four states, each through every drop, swing and arm, also past the limits."""
    out = []
    for stainless in (1, 0):
        for trap in ((1, 0) if with_trap else (0,)):
            more = [pose(drop=d) for d in (2, 4, 1, 6, 2.75)]
            if with_trap:
                more += [pose(swing=s) for s in (45, 90, 150, 170, -45, -90, -150, -170)]
                more += [pose(arm=a) for a in (ARM_MIN, 15, 1, 20)]
                more += [pose(drop=4, swing=-120, arm=12), pose(drop=0.5, swing=30, arm=3), pose()]
            out += [dict(p, stainless=stainless, trap=trap) for p in more]
    return out + [pose(trap=1 if with_trap else 0)]


def project_poses(with_trap=True):
    """Placed in a project: every state of the boxes, at the start, turned, and past the limits."""
    return [dict(p, stainless=s, trap=t) for s in (1, 0) for t in ((1, 0) if with_trap else (0,))
            for p in (pose(), pose(drop=2.5, swing=60, arm=8), pose(drop=9, swing=-999, arm=99))]
