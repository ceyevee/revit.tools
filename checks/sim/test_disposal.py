# -*- coding: utf-8 -*-
"""Disposal Builder: the numbers in lib/ci_disposal.py against the submittal sheet, then the real button script against
the family stand-in (famsim.py), with Revit methods switched off in turn. Not Revit.
Usage: python checks/sim/test_disposal.py [--show] [--faults=1/2]   (prints DISPOSAL PASS or the failures).
CPython 3 and IronPython 2.7."""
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
import ci_disposal as dp
import ci_ptrap as pt

SCRIPT = os.path.join(root, "CI Tools.tab", "Dev.panel", "Dev.pulldown", "Disposal Builder.pushbutton", "script.py")
fails = []


def check(name, ok, info=""):
    if not ok:
        fails.append(u"{} {}".format(name, info))


def close(a, b, tol=1e-6):
    return abs(a - b) < tol


def same(a, b):
    return all(close(i, j) for i, j in zip(a, b))


# 1. the sheet, and the positions worked out by hand
def low(outline):
    return min(z for r, z in outline)


check("overall height", close(low(dp.MOTOR), -11.5) and close(max(z for r, z in dp.FLANGE), 0))
check("body diameter", close(max(r for r, z in dp.CHAMBER) * 2, 6.3125))
check("start of the family", dp.pose() == {"stainless": 1, "trap": 1, "drop": 3.0, "swing": 0.0, "arm": 6.0})
e = dp.expected(dp.pose())
check("trap on: 9.05 below a stainless sink", same(e["at"], (14.5, 0, -9.05)) and same(e["way"], (1, 0, 0)), e)
e = dp.expected(dp.pose(stainless=0))
check("trap on: 8.55 below a cast iron sink", same(e["at"], (14.5, 0, -8.55)), e)
e = dp.expected(dp.pose(trap=0, swing=90, arm=99))
check("trap off: bottom of the tube, facing down", same(e["at"], (5, 0, -9.5)) and same(e["way"], (0, 0, -1))
      and e["flags"] == [False] * 3, e)
e = dp.expected(dp.pose(stainless=0, trap=0, drop=9))
check("full tube", same(e["at"], (5, 0, -10)) and e["flags"][0], e)
e = dp.expected(dp.pose(swing=90))
check("swing 90", same(e["at"], (8.5, 6, -9.05)) and same(e["way"], (0, 1, 0)), e)
for trap in (1, 0):          # the ring turns around a point behind it: both ends of that must fit
    along, pitch, at, way = dp.ring_place(trap, 6.0)
    a = math.radians(pitch - dp.RING_ON)         # 0 is along the arm, -90 is down
    spot = (dp.RING_SETBACK - along - dp.NUT_TO_ARM * math.cos(a), 0, dp.NUT_TO_ARM * math.sin(a))
    check("ring geometry {}".format(trap), same(spot, at) and 15 <= pitch <= 165, (spot, at))
check("distances stay above 0", min(dp.DATUM, dp.ring_place(0, 0)[0], dp.ring_place(1, dp.ARM_MIN)[0],
                                    dp.DROP_MIN - dp.TUBE_BEND, dp.ARM_MIN - pt.BEND_R) > 0.5)
for name, o in (("flange", dp.FLANGE), ("collar", dp.COLLAR), ("chamber", dp.CHAMBER), ("motor", dp.MOTOR)):
    short = min(math.hypot(o[i][0] - o[i - 1][0], o[i][1] - o[i - 1][1]) for i in range(len(o)))
    check(name + " edges", short >= pt.MIN_EDGE, short)

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    n = len(o)
    check(name + " doesn't cross itself", not [
        1 for i in range(n) for j in range(i + 2, n if i else n - 1)
        if side(o[i], o[(i + 1) % n], o[j]) * side(o[i], o[(i + 1) % n], o[(j + 1) % n]) < 0
        and side(o[j], o[(j + 1) % n], o[i]) * side(o[j], o[(j + 1) % n], o[(i + 1) % n]) < 0])
check("no gap at the sink", low(dp.FLANGE) < dp.COLLAR[0][1] - dp.STAINLESS and dp.FLANGE[6][0] < dp.COLLAR[-1][0])
check("the trap clears the body", dp.REACH - pt.nut_radii(dp.SIZE)["outer"] - (dp.R + 0.06) > 0.75)
used = " ".join(n + " " + f for n, f in dp.CORE + dp.TRAP)
check("tips are for real parameters", all(n in used for n in dp.TIPS))
poses = dp.flex_poses()
check("flex test covers all four states", len(set((p["stainless"], p["trap"]) for p in poses)) == 4 and len(poses) > 70)
check("flex without the trap", set(p["trap"] for p in dp.flex_poses(False)) == set([0]))


# 2. the button
shown = []


def message(self, msg, body=None, kind="info", buttons=None):
    shown.append((kind, msg, body or u""))
    return answer[0] if buttons and u"Build" in buttons else u"OK"


class Bar(object):
    def step(self, text, percent):
        bar_state[1].append(percent)

    def close(self):
        bar_state[0] -= 1


def work_bar(self, text):
    bar_state[:] = [1, []]
    return Bar()


bar_state, answer = [0, []], [u"Build"]
ci_ui.UI.work_bar = work_bar
ci_ui.UI.message = message
F.Element.Name = property(lambda self: "x")


def click(broken=(), template=True):
    """Runs the button with some Revit methods switched off. Returns (kind, report, names of the saved families)."""
    home, old = tempfile.mkdtemp(), os.path.expanduser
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
        out = os.path.join(home, "Documents", "CI Tools Snapshots", "Disposal")
        report = u""
        for f in os.listdir(out):
            if f.endswith(".txt"):
                report += io.open(os.path.join(out, f), encoding="utf-8").read()
        check("documents closed", all(d.closed for d in app.docs), broken)
        check("bar closed", bar_state[0] == 0, bar_state)
        return shown[-1][0], report, sorted(f for f in os.listdir(out) if f.endswith(".rfa"))
    finally:
        os.path.expanduser = old
        shutil.rmtree(home, ignore_errors=True)


GOOD, BARE = [u"Badger 5 Disposal.rfa"], [u"Badger 5 Disposal without P-Trap.rfa"]


def expect(name, broken, text, files=GOOD, missing=()):
    """A family that passed. missing: the extras it has to do without, and says so."""
    kind, report, saved = click(broken)
    lost = [ln.strip() for ln in report.splitlines() if ln.startswith(u"  MISSING ")]
    check(name, kind == "ok" and saved == files and text in report and len(lost) == len(missing)
          and all([ln for ln in lost if m in ln] for m in missing) and (not missing or u"Still missing" in shown[-1][2]),
          u"{} {} {}\n{}".format(kind, saved, lost, report))
    return report


PART = [tuple(int(v) for v in a.split("=")[1].split("/")) for a in sys.argv if a.startswith("--faults=")]


def finish():
    print("DISPOSAL FAIL" if fails else "DISPOSAL PASS")
    for f in fails:
        print(f)
    sys.exit(1 if fails else 0)


def faults(spots):
    """One change or commit goes wrong anywhere in the run: the report is always written, every document closed, and
    nothing is called good unless all of it passed."""
    for kind, n in spots:
        F.FAULT.update({"n": 0, "commits": 0, "at": None, "commit": None})
        F.FAULT[kind] = n
        label = "fault {} {}".format(kind, n)
        try:
            k, report, saved = click()
        except Exception as ex:
            check(label, False, "got out of the button: {!r}".format(ex))
            continue
        head = report[:report.index(u"\r\n\r\n")] if u"\r\n\r\n" in report else report[:300]
        n_ok = [ln.split() for ln in report.splitlines() if ln.endswith(u"checks passed")][0]
        check(label + " verdict", (k == "ok") == (n_ok[0] == n_ok[2] and u"STOPPED" not in head and bool(saved)), head)
        check(label + " name", k == "ok" or not [f for f in saved if f in GOOD + BARE], saved)
    F.FAULT.update({"n": 0, "commits": 0, "at": None, "commit": None})


if PART:
    F.FAULT["n"], F.FAULT["commits"] = 0, 0
    click()
    total, commits, some = F.FAULT["n"], F.FAULT["commits"], 60
    spots = [("at", 1 + n * total // some) for n in range(some)] + [("commit", 1 + n * commits // some) for n in range(some)]
    faults(spots[PART[0][0] - 1::PART[0][1]])
    finish()

report = expect("everything works", (), u"on the center plane, dimension to the part")
if "--show" in sys.argv:
    print(report)
check("nothing failed", u"FAIL" not in report and u"didn't work" not in report, report)
check("progress only goes up", len(bar_state[1]) > 15 and bar_state[1] == sorted(bar_state[1]) and bar_state[1][-1] < 100, bar_state[1])
BUILT_IN = u"P-trap built in"
expect("center planes face the other way", ("backplanes",), u"turned to face the other way")
expect("a standing part can't be flipped", ("backplanes", "standflip"), u"on its own plane")
expect("no dimension to the ring's hinge", ("lineardim",), u"plane, part aligned to it", missing=[u"Trap Drop handle"])
expect("parts only go on a sketch plane", ("planehost",), u"on a sketch plane on its level plane")
expect("a part doesn't follow its level plane", ("stucklevel",), u"by its offset")
expect("no sketch plane on a plane", ("planesketch",), u"line drawn on a loose plane")
expect("no face references", ("faces",), u"built reference (up)")
expect("no symbol face references", ("symbolfaces",), u"it moves and turns with the P Trap box")
expect("radius only connectors", ("diameter",), u"it moves and turns with the P Trap box")
expect("new planes face the other way", ("minusnormal", "standflip"), u"on its own level plane, other side")
expect("new planes face down", ("minusnormal",), u"turned right side up")
expect("no elevation in the template", ("noelevation",), u"by its offset", missing=[u"Trap Drop handle"])
expect("no distances up and down", ("zdim",), u"by its offset", missing=[u"Trap Drop handle"])
expect("no handle line", ("linehandle",), u"no way worked", missing=[u"Trap Drop handle"])
expect("ends can't be locked", ("endlock",), u"P-trap built in")
expect("project doesn't see the handle", ("unseen",), u"MISSING", missing=[u"Generic Model: the project sees the handle",
                                                                        u"Plumbing Fixture: the project sees the handle"])
expect("the box doesn't hide the trap", ("hiddenseen",), u"MISSING", missing=[u"Generic Model: the P Trap box", u"Fixture: the P Trap box"])
expect("purge left something", ("stubborn",), u"Revit refused")
expect("no purge", ("nopurge",), u"no purge for tools", missing=[u"Purge unused"])
# the ring can't be moved: the family comes without the trap, and says so
report = expect("no upright parts", ("planehost", "planesketch", "stucklevel"), u"on the tube", BARE, [BUILT_IN])
check("bare family has no trap boxes", u"trap 1" not in report[report.index(u"Flex test in"):], report)
expect("no hinge", ("faces", "built", "align", "partangle"), u"no way worked for CI Disposal Turn", BARE, [BUILT_IN, u"Trap Drop handle"])
expect("nested faces take no connector", ("deep",), u"the waste connector can't be placed", BARE, [BUILT_IN])
# nothing takes a connector: nothing is saved
kind, report, saved = click(("connectors",))
check("no connectors", kind == "warn" and not saved and u"STOPPED: BuildError: the waste connector" in report
      or kind == "warn" and not saved and u"STOPPED: the waste connector" in report, report[:400])
kind, report, saved = click((), template=False)
check("no template", kind == "warn" and u"Can't find 'Generic Model.rft'" in report, report)
kind, report, saved = click(("projects",))
check("project test can't run", kind == "warn" and saved and u"(failed)" in saved[0], saved)

# what is saved: one type, both boxes on, stainless first, chrome and the three other finishes kept
state, real_save = [], F.Document.SaveAs


def look(self, path, opts):
    if os.path.basename(path) in GOOD:
        v = self.values()
        state.append(([t.Name for t in self.fm.Types], v["Stainless Sink"], v["P Trap"], round(v["Trap Drop"] * 12, 6),
                      round(v["Arm Length"] * 12, 6), v["Trap Swing"], len(self.of(F.Material)), len(self.of(F.Leftover)),
                      len(self.of(F.ConnectorElement))))
    real_save(self, path, opts)


F.Document.SaveAs = look
click()
F.Document.SaveAs = real_save
check("saved state", state == [([u"Badger 5"], 1, 1, 3.0, 6.0, 0.0, 4, 0, 1)], state)

F.FAULT["n"], F.FAULT["commits"] = 0, 0
click()
total, commits = F.FAULT["n"], F.FAULT["commits"]
faults([("at", 1 + n * total // 4) for n in range(4)] + [("commit", 1 + n * commits // 4) for n in range(4)])


# 3. mutations: a wrong family must not pass its own test, not even as the one without a trap
def mutated(name, attr, value):
    keep = getattr(dp, attr)
    setattr(dp, attr, value)
    try:
        kind, report, saved = click()
        check("mutation caught: " + name, GOOD[0] not in saved or kind != "ok", saved)
    finally:
        setattr(dp, attr, keep)


def formula(where, name, text):
    assert name in [n for n, f in getattr(dp, where)]
    return [(n, text if n == name else f) for n, f in getattr(dp, where)]


for where, name, text in (
        ("CORE", "Body Level", "Datum + Stainless Offset"), ("CORE", "Body Level", "if(Stainless Sink, Datum, Datum + Stainless Offset)"),
        ("CORE", "Drop Used", "Trap Drop"), ("CORE", "Trap Level", "Outlet Distance + Drop Used"),
        ("CORE", "Drop Out of Range", "Trap Drop > Longest Drop * 1.0001"),
        ("TRAP", "Ring Along", "Ring Setback + Arm Used - Nut to Arm"), ("TRAP", "Ring Pitch", "Square Angle * 1.5"),
        ("TRAP", "Swing Used", "if(P Trap, Trap Swing, Square Angle * 0)"),
        ("TRAP", "Swing Used", "if(Trap Swing > Swing Limit, Swing Limit, if(Trap Swing < -1 * Swing Limit, -1 * Swing Limit, Trap Swing))"),
        ("TRAP", "Hinge Angle", "Square Angle - Swing Used / 2"), ("TRAP", "Arm Used", "Arm Length"),
        ("TRAP", "Arm Out of Range", "or(Arm Length > Longest Arm * 1.0001, Arm Length < Shortest Arm * 0.9999)"),
        ("TRAP", "Arm Straight", "Arm Used - Bend Radios")):
    mutated(name + ": " + text, where, formula(where, name, text))

answer[0] = u"Cancel"
try:
    click()
    check("cancel stops", False)
except (SystemExit, OSError):
    pass
finish()
