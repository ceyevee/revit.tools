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
check("H height", all(close(pt.inlet_z(s) - pt.bottom(s), 4.3) for s in pt.SIZES))
check("F slip on the 701-1", close(pt.inlet_z("small") - pt.OUTLET_FOOT, 1.8))
# Chris's tape on a 704GBN-1 (2026-12-23): legs 5 outside to outside and 2 inside to inside, 5.5 to the top of the arm
check("measured legs", close(pt.centers("large") + 1.5, 5.0) and close(pt.centers("large") - 1.5, 2.0))
check("measured arm height", close(0.75 - pt.bottom("large"), 5.5))
check("701-1 as before", close(pt.centers("small"), 3.1) and close(pt.bottom("small"), -4.55))
check("the outlet leg has room under the nut", all(pt.bend_z(s) < pt.OUTLET_FOOT - 0.15 for s in pt.SIZES))
check("bend starts at the nut", close(pt.OUTLET_FOOT + pt.NUT_H, -pt.BEND_R))
for size, od in (("small", 1.25), ("large", 1.5)):
    check(size + " tube", pt.SIZES[size]["od"] == od)
    check(size + " trap bottom", close(pt.bend_z(size) - pt.centers(size) / 2 - od / 2, pt.bottom(size)))
    check(size + " deep escutcheon", max(r for r, x in pt.flange(size)) * 2 == 3.0
          and close(min(x for r, x in pt.flange(size)), -1.4) and close(max(x for r, x in pt.flange(size)), 0))
    check(size + " escutcheon lets the tube through", od / 2 < min(r for r, x in pt.flange(size)) < od / 2 + 0.02)
    outlines = [pt.inlet_leg(size), pt.outlet_leg(size), pt.nut_cap(size, 0), pt.nut_band(size, 0)[0], pt.flange(size)]
    for n, o in enumerate(outlines):
        short = min(math.hypot(o[i][0] - o[i - 1][0], o[i][1] - o[i - 1][1]) for i in range(len(o)))
        check("{} outline {} edges".format(size, n), short >= pt.MIN_EDGE, short)
    # the inlet nut clears the arm at the swing limit
    lim = math.radians(180 - pt.SIZES[size]["limit"])
    check(size + " swing limit", pt.centers(size) * math.sin(lim) > od / 2 + pt.nut_radii(size)["outer"])
    for s in pt.swing_steps(size):
        check("hinge stays off 0 and 180", 15 <= pt.hinge_angle(s, size) <= 165)


def inside(p, o):
    hit = False
    for i in range(len(o)):
        (x1, y1), (x2, y2) = o[i - 1], o[i]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def crossed(o):
    """True when an outline crosses itself."""
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    n = len(o)
    for i in range(n):
        for j in range(i + 2, n if i else n - 1):
            a, b, c, d = o[i], o[(i + 1) % n], o[j], o[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


# the drain connector's ring is buried in the nut, the outlet's ring is inside the arm
for size in pt.SIZES:
    seat, part = pt.inlet_seat(size), pt.nut_cap(size, pt.inlet_z(size) - pt.NUT_H)
    mid = [sum(q[k] for q in seat) / 4.0 for k in (0, 1)]
    check(size + " connector ring is hidden", all(
        inside([q[k] + (mid[k] - q[k]) * 0.01 for k in (0, 1)], part) for q in seat), seat)
    shell, r = pt.flange(size), pt.SIZES[size]["od"] / 2.0
    check(size + " escutcheon outline", not crossed(shell))
    # nothing but plain tube at the arm's end (Chris, 1.3): the connector's ring stays inside the bore
    check(size + " outlet ring is inside the arm", all(a < r - pt.SIZES[size]["wall"] for a, x in pt.outlet_seat()))
check("labeled distances stay above zero", pt.SETBACK - pt.BACK_MAX > 0.5 and pt.handle_value(max(pt.BACKS)) > 0.5)
check("escutcheon meets the bend", [pt.expected("small", 7.5, a, 0, k)["hit_flag"] for a, k in (
    (2.94, 0), (2.96, 0), (1.0, 0), (1.0, 1.25), (6.0, -3.0), (6.0, -3.1), (3.4, -0.5))] == [
        True, False, True, False, False, True, True])
check("the escutcheon never moves the arm", len(set(pt.expected("small", 7.5, 2.5, 0, k)["arm"] for k in pt.BACKS)) == 1)
lims = pt.TIPS["Trap Swing"]
check("swing tip gives the limit", u"past 150\xb0 either way on both sizes" in lims
      and all(s["limit"] == 150.0 for s in pt.SIZES.values()), lims)
check("wall of the shell", min(a[0] - b[0] for a, b in zip(pt.SHELL_OUT, reversed(pt.SHELL_IN))) > 0.03)
check("ring edges", min(math.hypot(s[i][0] - s[i - 1][0], s[i][1] - s[i - 1][1])
                        for s in (pt.inlet_seat("large"), pt.outlet_seat()) for i in range(4)) >= pt.MIN_EDGE)
check("longest arm is the whole tube", pt.arm_used(99, 7.5) == 7.5 and pt.arm_used(99, 8.125) == 8.125)
e = pt.expected("small", 7.5, 6.0, 90.0)
check("swing 90", close(e["inlet"][0], -6.0) and close(e["inlet"][1], -3.1))
check("shortest arm", close(pt.arm_used(0, 7.5), 2.1125))
used = " ".join(f for n, f in pt.FORMULAS)
check("tips are for real parameters", all(n in used or n in [f[0] for f in pt.FORMULAS] for n in pt.TIPS))
check("types, 1-1/2 first", [t[1:] for t in pt.TYPES] == [
    ("large", 8.125), ("large", 11.125), ("large", 15.0), ("small", 7.5), ("small", 9.5), ("small", 10.0)])
check("drain handle clears the inlet nut", sum(pt.HANDLE_YS) / 2 - pt.nut_radii("large")["outer"] > 0.1
      and min(pt.HANDLE_SETBACK * k - pt.centers("large") for k in (0.7, 0.9, 1.0)) > 0.5)


# 2. the button
class Stop(Exception):
    pass


shown = []


def message(self, msg, body=None, kind="info", buttons=None):
    shown.append((kind, msg, body or u""))
    return u"Build" if buttons and u"Build" in buttons else u"OK"


class Bar(object):
    def step(self, text, percent):
        bar_state[1].append((percent, text))

    def close(self):
        bar_state[0] -= 1


def work_bar(self, text):
    bar_state[:] = [1, []]
    return Bar()


bar_state = [0, []]
ci_ui.UI.work_bar = work_bar
ci_ui.UI.message = message
F.Element.Name = property(lambda self: "x")


all_poses = pt.flex_poses


def few_poses(*a):
    """Enough for runs that test the building, not the numbers. The first run and the mutations use them all."""
    got = all_poses(*a)
    return got[:-1:9] + got[-1:]


def click(broken=(), template=True, full=False):
    """Runs the button with some Revit methods switched off. Returns (kind, message, report, saved)."""
    pt.flex_poses = all_poses if full else few_poses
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
        bar_state[:] = [0, []]
        runpy.run_path(SCRIPT, run_name="__main__")
        out = os.path.join(home, "Documents", "CI Tools Snapshots", "P-Trap")
        report = u""
        for f in os.listdir(out):
            if f.endswith(".txt"):
                report = io.open(os.path.join(out, f), encoding="utf-8").read()
        check("documents closed", all(d.closed for d in app.docs), broken)
        check("bar closed", bar_state[0] == 0, bar_state)
        return shown[-1][0], shown[-1][1], report, os.path.exists(os.path.join(out, u"Chrome P-Trap.rfa"))
    finally:
        os.path.expanduser = old
        shutil.rmtree(home, ignore_errors=True)


def expect_ok(name, broken, text, full=False):
    kind, msg, report, saved = click(broken, full=full)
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


report = expect_ok("everything works", (), u"hosted on the line, plane 1", full=True)
if "--show" in sys.argv:
    print(report)
check("all extras work", u"7 of 7 extras work" in report and u"MISSING" not in report, report)
steps = [p for p, t in bar_state[1]]
check("progress only goes up", len(steps) > 30 and steps == sorted(steps) and steps[-1] < 100, steps)
expect_ok("no face references", ("faces",), u"built reference (up)")
expect_ok("only alignment", ("faces", "built", "drift"), u"aligned to the line, end pinned")
expect_ok("no dimension to the elbow", ("lineardim",), u"plane, part aligned to it")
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
expect_ok("dimension accepted but the elbow stays put", ("stuckdim",), u"plane, part aligned to it")
# the connector's ring moves between the two sizes (1.7): one that stays put is never handed over
expect_stop("ring keeps one height", ("stuckring",), u"small size: the ring is at")
expect_ok("no dimension to the ring", ("lineardim",), u"plane, part aligned to it: follows both sizes")
expect_stop("project test can't run", ("projects",), u"Project test ran to the end")
expect_ok("only an angle on the part", ("faces", "built", "align"), u"angle on the part itself")

# the drag handle is an extra: without it the family is still good, and the last message says what is missing
def expect_missing(name, broken, what, count):
    text = expect_ok(name, broken, u"MISSING " + what)
    check(name + " count", [ln.split()[0] for ln in text.splitlines() if ln.endswith(u"extras work")] == [str(count)], text[:400])
    check(name + " is said at the end", u"Still missing" in shown[-1][2] and what.split(":")[0] in shown[-1][2], shown[-1])


expect_missing("no handles", ("linehandle",), u"Down leg handle", 1)
END = u"Adapter end set to Not a Reference"
expect_missing("plane settings can't be changed", ("isref",), u"Escutcheon handle", 4)
expect_missing("adapter end keeps its handle", ("originref",), END, 6)
expect_missing("project doesn't see the handles", ("unseen",), u"Generic Model: the project sees both handles", 5)
expect_missing("handles don't move", ("stuckhandle",), u"Down leg handle", 1)
expect_missing("settings can't be read", ("blanktext",), END, 4)
expect_missing("handles break the flex test", ("handlejam",), u"Drag handles: the flex test failed with them", 6)
# without planes to follow, the drain handle can't be built: the one on the down leg from 1.3.1 takes over
text = expect_ok("no dimension between planes", ("planedim",), u"plane behind the escutcheon (dimension)")
check("down leg handle as a backup", u"MISSING Drain handle" in text and u"OK Down leg handle moves" in text
      and text.count(u"moves with its value: line alone") == 2 and u"6 of 7 extras" in text, text)
# Revit won't lock the line's ends: the handle stays in line with the inlet but doesn't go sideways
text = expect_ok("drain handle fails the flex test", ("drainjam",), u"so the one on the down leg takes over")
check("both handles are left", u"OK Down leg handle" in text and u"OK Generic Model: the project sees both handles" in text
      and u"Still missing: Drain handle" in shown[-1][2], text)
text = expect_ok("no sine in formulas", ("trig",), u"OK Down leg handle moves")
expect_missing("ends can't be locked", ("endlock",), u"Drain handle follows the swing", 6)
# run 4 (1.3): Revit ties a line to the part it is drawn on, and takes no dimension to a plane that is brand new
text = click(full=True)[2]
check("both handles the first way", text.count(u"moves with its value: on its own plane, drawn clear") == 2
      and u"didn't work" not in text, text)
text = expect_ok("setback refused at the commit", ("setbackcommit",), u"plane behind the escutcheon (dimension)")
check("pinned plane works too", u"7 of 7 extras" in text, text)
# a failed way leaves its plane behind: it gets hidden, so the project still sees two references
text = expect_ok("planes can't be deleted", ("keepplanes", "planedim"), u"can't remove part of a handle")
check("leftover planes are hidden", u"OK Generic Model: the project sees both handles" in text and u"6 of 7 extras" in text, text)
real_of = F.FilteredElementCollector.OfClass
F.FilteredElementCollector.OfClass = lambda self, cls: list(reversed(self.doc.of(cls))) if cls is F.ReferencePlane else self.doc.of(cls)
text = expect_ok("planes come in another order", (), u"7 of 7 extras")
F.FilteredElementCollector.OfClass = real_of
end = text[text.index(u"Adapter end"):]
check("the right plane is the adapter end", u"'Center (Left/Right)' (1)" in end[:200], end[:300])
# a drain handle that is off is never kept, and the family opens on the 1-1/2" type
keep = pt.FORMULAS
for wrong in (("Handle Along", "Handle Setback - U Centers * cos(Swing Used)"),
              ("Handle Near", "Handle Setback * 0.9 - U Centers * sin(Swing Used)")):
    pt.FORMULAS = [(n, wrong[1] if n == wrong[0] else f) for n, f in keep]
    expect_ok("wrong " + wrong[0], (), u"OK Down leg handle moves" if "Along" in wrong[0] else u"MISSING Drain handle follows")
pt.FORMULAS = keep
opened, real_save = [], F.Document.SaveAs
F.Document.SaveAs = lambda self, path, opts: (opened.append((path, self.fm._cur.Name)), real_save(self, path, opts))[1]
click()
F.Document.SaveAs = real_save
check("saved on the 1-1/2 type", [n for p, n in opened if p.endswith(u"Chrome P-Trap.rfa")] == [u'1-1/2" x 8-1/8" tube'], opened)
expect_ok("a line without the setting keeps its handle", ("nolineref",), u"reference setting not confirmed")

# run 6 (1.4): the escutcheon handle's loose ends went along with the drain handle's planes
text = click(full=True)[2]
check("both handles pass the flex test", u"takes over" not in text and u"OK Drain handle follows the swing" in text, text)
text = expect_ok("the escutcheon's ends can't be held", ("rimplane",), u"OK Drain handle follows the swing")
check("the drain handle stays", u"MISSING Escutcheon handle" in text and u"takes over" not in text, text)

# Purge Unused: in the family editor, nested families before they are loaded, the trap before it is tested
saves, real_save = [], F.Document.SaveAs


def look(self, path, opts):
    if self.family:
        saves.append((os.path.basename(path), len(self.of(F.Leftover)), len(self.of(F.Material))))
    real_save(self, path, opts)


for broken, left in (((), 0), (("loosechrome",), 0), (("stubborn",), 3), (("secondpass",), 0), (("nopurge",), 6), (("purgejam",), 6)):
    del saves[:]
    F.Document.SaveAs = look
    text = click(broken)[2]
    F.Document.SaveAs = real_save
    name = "purge {}".format(" ".join(broken))
    check(name, len(saves) >= 4 and [s for s in saves if s[1] != left] == [], saves)
    check(name + " keeps the chrome", [s[2] for s in saves if s[0] == u"Chrome P-Trap.rfa"] == [1], saves)
    check(name + " report", (u"OK Purge unused" in text) == (left < 6) and u"FAIL" not in text, text)
    want = {(): u": 2 passes removed 6 + 0", ("stubborn",): u": 2 passes removed 3 + 0, Revit refused 3:",
            # what Revit refuses in the first pass is tried again in the second
            ("secondpass",): u": 3 passes removed 0 + 6 + 0"}.get(broken)
    check(name + " count", want is None or text.count(want) == 6, text)
    check(name + " verdict", left >= 6 or (u"OK Purge unused: nothing left" in text) == (left == 0), text)
    check(name + " names what is left", (u"    Leftover / " in text and u"can't be deleted" in text) == (broken == ("stubborn",)), text)

# Revit refuses a move after the adapter end was changed: everything goes back and the family is still good
real_edit, state = F.FamilyManager.Set, {"left": 0}


def refuse(self, p, v):
    walls = [q for q in self.doc.of(F.ReferencePlane) if q.origin and q.refkind == 12]
    F.need(not walls or not state["left"], "Constraints are not satisfied")
    real_edit(self, p, v)


F.FamilyManager.Set, state["left"] = refuse, 1
docs = []
real_close = F.Document.Close
F.Document.Close = lambda self, save: (docs.append([q.refkind for q in self.of(F.ReferencePlane)]
                                                  if "Trap Swing" in self.fm.params else None), real_close(self, save))[1]
expect_missing("adapter end is put back", (), END, 6)
F.FamilyManager.Set, F.Document.Close = real_edit, real_close
check("adapter end is a center plane again", [d for d in docs if d] == [[1, 4] + [12] * 10], docs)
expect_ok("no tips", ("tips",), u"no tip on")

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
        kind, msg, report, saved = click(full=True)
        check("mutation caught: " + name, kind == "warn" and not saved and ("FAIL" in report or "STOPPED" in report), msg)
    finally:
        setattr(pt, attr, keep)


def formulas(name, text):
    return [(n, text if n == name else f) for n, f in pt.FORMULAS]


pt_flange = pt.flange
real_chain = F.FamilyManager.Set
F.FamilyManager.Set = lambda self, p, v: None if p.name == "U Centers" and len(self.Types) > 1 else real_chain(self, p, v)
kind, msg, report, saved = click(full=True)
F.FamilyManager.Set = real_chain
check("a type with the other size's U is caught", kind == "warn" and not saved and u"FAIL 1-1/4" in report, msg)
mutated("connector on the small nut only", "SEAT_IN", (0.64, 0.82))
mutated("no arm limit", "FORMULAS", formulas("Arm Used", "Adapter to Trap Center"))
mutated("escutcheon doesn't move", "FORMULAS", formulas("Escutcheon Distance", "Escutcheon Setback"))
mutated("escutcheon moves the wrong way", "FORMULAS", formulas(
    "Escutcheon Distance", "Escutcheon Setback + Escutcheon Setback - Escutcheon Handle"))
mutated("escutcheon modeled back to front", "flange", lambda size: [(r, -pt.FLANGE_T - x) for r, x in reversed(pt_flange(size))])
mutated("escutcheon not limited", "FORMULAS", formulas("Escutcheon Distance", "Escutcheon Handle"))
mutated("escutcheon blocks the short arm", "FORMULAS", formulas("Shortest Reach", "Bend Radius + Escutcheon Depth"))
mutated("longest reach stops early", "FORMULAS", formulas("Longest Reach", "Tube Length - Shortest Straight"))
mutated("escutcheon box never on", "FORMULAS", formulas("Escutcheon Hits Bend", "Arm Straight < 0 * Bend Radius"))
mutated("escutcheon box comes on late", "FORMULAS", formulas(
    "Escutcheon Hits Bend", "Arm Straight < Escutcheon Depth * 0.98 + Escutcheon Distance - Escutcheon Setback"))
mutated("no swing limit", "FORMULAS", formulas("Swing Used", "Trap Swing"))
mutated("full angle on each hinge", "FORMULAS", formulas("Hinge Angle", "Square Angle + Swing Used"))
mutated("flag never on", "FORMULAS", formulas("Arm Out of Range", "Adapter to Trap Center > Longest Reach * 100"))
mutated("formula typo", "FORMULAS", formulas("Longest Reach", "Tube Lenght"))

F.FAILURES.append(F.Message(u"Elements are slightly off axis", F.FailureSeverity.Warning))
kind, msg, report, saved = click()
check("a warning is written down", u"slightly off axis" in report)

finish()
