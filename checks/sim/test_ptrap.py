# -*- coding: utf-8 -*-
"""P-Trap Builder: the numbers in lib/ci_ptrap.py against the spec sheets, then the real button script against
the family stand-in (famsim.py), with each Revit method switched off in turn. Not Revit.
Usage: python checks/sim/test_ptrap.py   (prints PTRAP PASS or the failures). CPython 3 and IronPython 2.7."""
from __future__ import print_function
import io
import math
import os
import runpy
import shutil
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..", "..")
sys.path.insert(0, os.path.join(root, "lib"))
sys.path.insert(0, here)
try:
    import builtins
    builtins.unicode = str      # CPython 3: the scripts are IronPython 2.7 code
    sys.path.insert(0, os.path.join(here, "cpython"))
except ImportError:
    pass
import pyrevit
import famsim as F
import ci_ui
import ci_ptrap as pt

SCRIPT = os.path.join(root, "CI Tools.tab", "Dev.panel", "Dev.pulldown", "P-Trap Builder.pushbutton", "script.py")
fails = []


def check(name, ok, info=""):
    if not ok:
        fails.append(u"{} {}".format(name, info))


def close(a, b, tol=1e-6):
    return abs(a - b) < tol


# 1. the spec sheets
check("H height", close(pt.INLET_Z - pt.BOTTOM, 4.3))
check("F slip", close(pt.INLET_Z - pt.OUTLET_FOOT, 1.8))
check("bend starts at the nut", close(pt.OUTLET_FOOT + pt.NUT_H, -pt.BEND_R))
for size, od in (("small", 1.25), ("large", 1.5)):
    check(size + " tube", pt.SIZES[size]["od"] == od)
    check(size + " trap bottom", close(pt.bend_z(size) - pt.CENTERS / 2 - od / 2, pt.BOTTOM))
    check(size + " flange", max(r for r, x in pt.flange(size)) * 2 == 2.8
          and close(min(x for r, x in pt.flange(size)), -0.4))
    outlines = [pt.inlet_leg(size), pt.outlet_leg(size), pt.nut_cap(size, 0), pt.nut_band(size, 0)[0], pt.flange(size)]
    for n, o in enumerate(outlines):
        short = min(math.hypot(o[i][0] - o[i - 1][0], o[i][1] - o[i - 1][1]) for i in range(len(o)))
        check("{} outline {} edges".format(size, n), short >= pt.MIN_EDGE, short)
    # the inlet nut clears the arm at the swing limit
    lim = math.radians(180 - pt.SIZES[size]["limit"])
    check(size + " swing limit", pt.CENTERS * math.sin(lim) > od / 2 + pt.nut_radii(size)["outer"])
    for s in pt.swing_steps(size):
        check("hinge stays off 0 and 180", 15 <= pt.hinge_angle(s, size) <= 165)


def inside(p, o):
    hit = False
    for i in range(len(o)):
        (x1, y1), (x2, y2) = o[i - 1], o[i]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


# the connector rings are buried in the nut and the flange of both sizes
for size in pt.SIZES:
    for seat, part in ((pt.inlet_seat(), pt.nut_cap(size, pt.INLET_Z - pt.NUT_H)), (pt.outlet_seat(), pt.flange(size))):
        mid = [sum(q[k] for q in seat) / 4.0 for k in (0, 1)]
        check(size + " connector ring is hidden", all(
            inside([q[k] + (mid[k] - q[k]) * 0.01 for k in (0, 1)], part) for q in seat), seat)
    check("ring edges", min(math.hypot(s[i][0] - s[i - 1][0], s[i][1] - s[i - 1][1])
                            for s in (pt.inlet_seat(), pt.outlet_seat()) for i in range(4)) >= pt.MIN_EDGE)
check("arm max", close(pt.arm_max(7.5), 6.6875) and close(pt.arm_max(8.125), 7.3125))
e = pt.expected("small", 7.5, 6.0, 90.0)
check("swing 90", close(e["inlet"][0], -6.0) and close(e["inlet"][1], -3.1))
check("types", [t[2] for t in pt.TYPES] == [7.5, 9.5, 10.0, 8.125, 11.125, 15.0])


# 2. the button
class Stop(Exception):
    pass


shown = []


def message(self, msg, body=None, kind="info", buttons=None):
    shown.append((kind, msg, body or u""))
    return u"Build" if buttons and u"Build" in buttons else u"OK"


ci_ui.UI.message = message
F.Element.Name = property(lambda self: "x")


def click(broken=(), template=True):
    """Runs the button with some Revit methods switched off. Returns (kind, message, report, saved)."""
    home = tempfile.mkdtemp()
    old = os.path.expanduser
    try:
        folder = os.path.join(home, "templates", "English-Imperial")
        os.makedirs(folder)
        if template:
            io.open(os.path.join(folder, "Generic Model.rft"), "w").close()
        os.path.expanduser = lambda p: p.replace("~", home)
        F.BROKEN.clear()
        F.BROKEN.update(broken)
        app = F.Application(os.path.join(home, "templates"))
        pyrevit.DB = F
        pyrevit.HOST_APP = type("Host", (), {"app": app, "uiapp": None})
        del shown[:]
        runpy.run_path(SCRIPT, run_name="__main__")
        out = os.path.join(home, "Documents", "CI Tools Snapshots", "P-Trap")
        report = u""
        for f in os.listdir(out):
            if f.endswith(".txt"):
                report = io.open(os.path.join(out, f), encoding="utf-8").read()
        check("documents closed", all(d.closed for d in app.docs), broken)
        return shown[-1][0], shown[-1][1], report, os.path.exists(os.path.join(out, u"Chrome P-Trap.rfa"))
    finally:
        os.path.expanduser = old
        shutil.rmtree(home, ignore_errors=True)


def expect_ok(name, broken, text):
    kind, msg, report, saved = click(broken)
    check(name, kind == "ok" and saved and text in report and "FAIL" not in report, u"{} {}\n{}".format(kind, msg, report))
    return report


def expect_stop(name, broken, text, **more):
    kind, msg, report, saved = click(broken, **more)
    check(name, kind == "warn" and not saved and text in report, u"{} {} saved={}\n{}".format(kind, msg, saved, report))


# --faults=1/4: only that share of the long fault sweep (run_all.sh runs the shares side by side)
PART = [tuple(int(v) for v in a.split("=")[1].split("/")) for a in sys.argv if a.startswith("--faults=")]
PART = (PART[0][0] - 1, PART[0][1]) if PART else None


def finish():
    print("PTRAP FAIL" if fails else "PTRAP PASS")
    for f in fails:
        print(f)
    sys.exit(1 if fails else 0)


report = expect_ok("everything works", (), u"hosted on the line, plane 1")
if "--show" in sys.argv:
    print(report)
expect_ok("no face references", ("faces",), u"built reference (up)")
expect_ok("only alignment", ("faces", "built", "drift"), u"aligned to the line, end pinned")
expect_ok("no dimension to the elbow", ("lineardim",), u"plane, elbow aligned to it")
expect_ok("no symbol face references", ("symbolfaces",), u"Drain connector placed")
expect_ok("radius only connectors", ("diameter",), u"Drain connector placed")
expect_ok("face refuses the part, sketch plane takes it", ("facehost",), u"sketch plane on the line, plane 1")
expect_ok("line faces only in a view", ("viewonly",), u"face reference (up)")
expect_ok("only a face looking down", ("downonly",), u"turned right side up")
expect_ok("no line geometry at all", ("nosolid",), u"face number")
expect_ok("level refuses the part", ("levelhost",), u"placed on a point")
expect_ok("no sketch plane on the level", ("levelsketch",), u"line drawn on a loose plane")
expect_ok("face without edge", ("edges",), u"no edge: placed")
expect_ok("nested faces take no connector", ("deep",), u"Drain connector placed: on its own carrier")
expect_ok("nested faces have no reference", ("norefs",), u"on its own carrier")
expect_ok("dimension accepted but the elbow stays put", ("stuckdim",), u"plane, elbow aligned to it")
expect_stop("project test can't run", ("projects",), u"Project test ran to the end")
expect_ok("only an angle on the part", ("faces", "built", "align"), u"angle on the part itself")

# whatever is missing, the run goes on to the end, reports everything and hands over nothing
AFTER = u"Project test: Saved as Plumbing Fixture"
expect_stop("no hinge way", ("faces", "built", "align", "partangle"), u"CI P-Trap Elbow turns: none of the")
for name, broken in (("no hinge", ("faces", "built", "align", "partangle")), ("no slide", ("lineardim", "align")),
                     ("no angle dimension", ("angular",)), ("no connectors", ("connectors",))):
    if name == "no slide":
        F.Create.NewLinearDimension, keep = F.Create.NewAlignment, F.Create.NewLinearDimension
    expect_stop(name + " still tests the rest", broken, AFTER)
    if name == "no slide":
        F.Create.NewLinearDimension = keep
expect_stop("no template", (), u"Can't find 'Generic Model.rft'", template=False)

# faults: one change, or one commit, goes wrong anywhere in the run. The report must always be written, every
# document closed, and nothing called good unless all of it passed. (Run 1 in Revit broke exactly this.)
F.FAULT["n"], F.FAULT["commits"] = 0, 0
click()
total, commits = F.FAULT["n"], F.FAULT["commits"]
some = 5
spots = [("at", 1 + n * total // some) for n in range(some)] + [("commit", 1 + n * commits // some) for n in range(some)]
if PART:
    some = 70
    spots = [("at", 1 + n * total // some) for n in range(some)] + [
        ("commit", 1 + n * commits // some) for n in range(some)] + [
        ("at", n) for n in range(1, 260, 5)] + [("commit", n) for n in range(1, 40)]
    spots = spots[PART[0]::PART[1]]
for kind, n in spots:
    F.FAULT.update({"n": 0, "commits": 0, "at": None, "commit": None})
    F.FAULT[kind] = n
    label = "fault {} {}".format(kind, n)
    try:
        k, msg, report, saved = click()
    except Exception as ex:
        check(label, False, "got out of the button: {!r}".format(ex))
        continue
    check(label + " report", u"checks passed" in report, msg)
    check(label + " verdict", (k == "ok") == (u"FAIL" not in report and u"STOPPED" not in report), report[:300])
F.FAULT.update({"n": 0, "commits": 0, "at": None, "commit": None})
if PART:
    finish()


# 3. mutations: a wrong family must not pass its own test
def mutated(name, attr, value):
    keep = getattr(pt, attr)
    setattr(pt, attr, value)
    try:
        kind, msg, report, saved = click()
        check("mutation caught: " + name, kind == "warn" and not saved and ("FAIL" in report or "STOPPED" in report), msg)
    finally:
        setattr(pt, attr, keep)


def formulas(name, text):
    return [(n, text if n == name else f) for n, f in pt.FORMULAS]


mutated("connector on the small nut only", "SEAT_IN", (0.64, 0.82))
mutated("no arm limit", "FORMULAS", formulas("Arm Used", "Arm Length"))
mutated("no swing limit", "FORMULAS", formulas("Swing Used", "Trap Swing"))
mutated("full angle on each hinge", "FORMULAS", formulas("Hinge Angle", "Square Angle + Swing Used"))
mutated("flag never on", "FORMULAS", formulas("Arm Out of Range", "Arm Length > Arm Max * 100"))
mutated("formula typo", "FORMULAS", formulas("Arm Max", "Tube Lenght - Min Insertion"))

F.FAILURES.append(F.Message(u"Elements are slightly off axis", F.FailureSeverity.Warning))
kind, msg, report, saved = click()
check("a warning is written down", u"slightly off axis" in report)

finish()
