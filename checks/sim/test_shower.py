# -*- coding: utf-8 -*-
"""Shower Builder: the numbers in lib/ci_shower.py against the submittal and the plan, then the real button script against
the family stand-in (famsim.py), with Revit methods switched off in turn. Not Revit.
Usage: python checks/sim/test_shower.py [--show] [--part=1/3] [--faults=1/2]   (prints SHOWER PASS or the failures).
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
import ci_shower as sh

SCRIPT = os.path.join(root, "CI Tools.tab", "Dev.panel", "Dev.pulldown", "Shower Builder.pushbutton", "script.py")
fails = []


def check(name, ok, info=""):
    if not ok:
        fails.append(u"{} {}".format(name, info))


def close(a, b, tol=1e-6):
    return abs(a - b) < tol


def same(a, b, tol=1e-6):
    return all(close(i, j, tol) for i, j in zip(a, b))


# 1. the sheet and the plan, and the positions worked out by hand
start = sh.pose()
check("sizes of the sheet", [start[n] for n in ("Valve Plate Diameter", "Diverter Plate Diameter", "Valve Handle Length", "Bar Length",
                                               "Hose Length")] == [7.0, 5.0, 3.4375, 30.0, 59.0])
e = sh.expected(start)
check("mounts are 28-1/2 apart", close(e["upper"][2] - e["lower"][2], 28.5))
check("nothing is out of range at the start", not any(e["flags"]), e["flags"])
check("hose hangs about 15 above the floor", close(e["hose"][2] - sh.LOOP_R, 15.16, 0.02), e["hose"])
up = sh.expected(sh.pose(slider_height=50))
check("slider up 2, loop up 1", close(up["hose"][2] - e["hose"][2], 1.0) and close(up["drawn"], 59.0))
left = sh.expected(sh.pose(opening_on_left=1))
check("mirrored", all(close(left[k][0], -e[k][0]) for k in ("valve", "bar", "elbow", "head", "start", "end"))
      and close(left["window"][0], -15.0), left)
for h, out in ((44, 0), (44.5625, 0), (44.6, 1), (41.4375, 0), (41.4, 1)):
    check("valve at {}".format(h), sh.expected(sh.pose(valve_height=h))["flags"][0] == bool(out))
    check("diverter at {}".format(h), sh.expected(sh.pose(diverter_height=h))["flags"][0] == bool(out)
          and not sh.expected(sh.pose(diverter_height=h, separate_diverter=0))["flags"][0])
for what, p, n in (("slider", dict(slider_height=48.1), 0), ("bar", dict(bar_across=15.1), 1), ("valve", dict(valve_across=-0.1), 1),
                   ("hose", dict(hose_length=58.5), 2), ("reach", dict(hose_length=30, slider_height=66), 3),
                   ("travel", dict(slider_height=41.9), 4)):
    check(what + " warns", sh.expected(sh.pose(**p))["flags"][n])
check("warnings follow the window", not any(sh.expected(sh.pose(valve_height=30, slider_height=50, ada_window_bottom=20,
                                                                 ada_window_height=30))["flags"][:2]))
check("the hidden window still counts", sh.expected(sh.pose(ada_window=0, valve_height=30))["flags"][0])
every = sh.flex_poses() + sh.start_poses() + sh.project_poses() + [sh.second_type()]
for p in every:
    e = sh.expected(p)
    a = math.degrees(math.atan2(e["start"][1] - e["end"][1], abs(e["end"][0] - e["start"][0])))
    check("hose at " + sh.say(p), 15 <= a <= 165 and min(e["legs"]) >= sh.SHORTEST_LEG - 1e-9 and e["span"] - 2 * sh.LOOP_R > 0.25
          and (close(e["drawn"], p["Hose Length"]) or e["flags"][3] and e["drawn"] > p["Hose Length"]), (a, e["legs"], e["drawn"]))
    lengths = [sh.SIDE + e[k][0] for k in sh.SPOTS] + [sh.BELOW + e[k][2] for k in sh.SPOTS]
    check("distances stay above 0", min(lengths) > 1, lengths)
switches = [n for n, k, _, _ in sh.PARAMS if k == sh.YESNO]
check("every setting is flexed", not [n for n, _, v, _ in sh.PARAMS if not [p for p in sh.flex_poses() if p[n] != v]])
check("every check box alone", all([p for p in sh.flex_poses() if [n for n in start if p[n] != start[n]] == [b]] for b in switches))
check("tips are for real parameters", all(n in sh.KIND or n in sh.FLAGS for n in sh.TIPS), sorted(sh.TIPS))
for name in ("ELL", "THREAD", "BREAKER", "HOSE_NUT", "CONE", "HEAD", "SHOWER_HEAD"):
    o = getattr(sh, name)
    short = min(math.hypot(o[i][0] - o[i - 1][0], o[i][1] - o[i - 1][1]) for i in range(len(o)))
    check(name + " edges", short >= 0.04, short)

# the hand shower stands in its hook
f, w = sh.foot(), sh.on_hand([sh.WAND_END, sh.HEAD_AT])
n = math.hypot(*sh.HEAD_AXIS)
rim = sh.HEAD_D / 2 * abs(sh.HEAD_AXIS[0]) / n
check("8-1/8 long", close(w[1][1] + rim - f[1], 8.125, 0.3) or close(math.hypot(sh.HEAD_AT[0], sh.HEAD_AT[1]) + 1, 8.2, 0.3), w)
check("the cone fits the hook", sh.CONE[1][0] < sh.HOOK_BORE < sh.HOOK_R and sh.WAND_R > sh.HOOK_BORE)
check("the hose fits through the slot", 2 * sh.HOSE_R <= sh.HOOK_GAP)
check("the hose is on the hook side of the bar", sh.HOSE_OUT - sh.HOSE_R > sh.BAR_STEPS[1] / 2)
top = sh.hose_top()
length = 0
for q in top:
    chord = math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1])
    length += chord if len(q) == 2 else sh.HOSE_BEND * 2 * math.asin(chord / 2 / sh.HOSE_BEND)
check("the piece of hose on the hook", close(length + 1.21, sh.HOSE_TOP, 0.03) and same(top[-1][1], (sh.HOSE_OUT, -sh.HOSE_DROP)), length)
check("the ends meet the hose", close(sh.HOSE_NUT[0][1], -sh.OUTLET_DROP))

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
        out = os.path.join(home, "Documents", "CI Tools Snapshots", "Shower")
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


SHARE = ([tuple(int(v) for v in a.split("=")[1].split("/")) for a in sys.argv if a.startswith("--part=")] or [(1, 1)])[0]
case = [0]


def mine():
    """Whether this process runs the next case: --part=1/3 shares them between three."""
    case[0] += 1
    return case[0] % SHARE[1] == SHARE[0] % SHARE[1]


GOOD, BARE = [u"ADA Shower Trim.rfa"], [u"ADA Shower Trim without Hose.rfa"]


def expect(name, broken, text, files=GOOD, missing=()):
    """A family that passed. missing: the extras it has to do without, and says so."""
    if not mine():
        return u""
    kind, report, saved = click(broken)
    lost = [ln.strip() for ln in report.splitlines() if ln.startswith(u"  MISSING ")]
    check(name, kind == "ok" and saved == files and text in report and len(lost) == len(missing)
          and all([ln for ln in lost if m in ln] for m in missing) and (not missing or u"Still missing" in shown[-1][2]),
          u"{} {} {}\n{}".format(kind, saved, lost, report))
    return report


PART = [tuple(int(v) for v in a.split("=")[1].split("/")) for a in sys.argv if a.startswith("--faults=")]


def finish():
    print("SHOWER FAIL" if fails else "SHOWER PASS")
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

case[0] = SHARE[0] - 1                # every part runs the first one
report = expect("everything works", (), u"on its own level plane, dimension to the part")
if "--show" in sys.argv:
    print(report)
check("nothing failed", u"FAIL" not in report and u"didn't work" not in report, report)
check("progress only goes up", len(bar_state[1]) > 15 and bar_state[1] == sorted(bar_state[1]) and bar_state[1][-1] < 100, bar_state[1])
case[0] = 0
ANY, HOSE, DRAG, WALL = u"Any size works", u"Hose follows the slider", u"Slider drag handle", u"Wall to Bar can be changed"
# diameters and sides: every way in turn, then in steps
expect("no labeled diameters", ("diametric",), u"Plate: labeled radius")
expect("no references in sketches", ("sketchrefs",), u"Plate: labeled diameter on its edge")
expect("no round references at all", ("sketchrefs", "edgerefs"), u"one solid for each", missing=[ANY])
expect("no round dimensions", ("diametric", "radial"), u"the nearest one shows: plate diameters, handle diameters, slide bar", missing=[ANY])
expect("circles grow off their center", ("loosecircle",), u"one solid for each", missing=[ANY])
expect("solids can't be locked to planes", ("facealign",), u"square plates, ADA window height", missing=[ANY])
expect("the start of a solid has no parameter", ("startparam",), u"steps, the nearest one shows: square plates", missing=[ANY])
report = expect("no size works", ("diametric", "radial", "facealign"), u"steps", missing=[ANY])
# places
expect("no dimension to a part", ("lineardim",), u"planes, part aligned to them", missing=[DRAG])
expect("parts only go on a sketch plane", ("planehost",), u"on a sketch plane on its level plane")
expect("a part doesn't follow its level plane", ("stucklevel",), u"by its offset")
expect("new planes face the other way", ("minusnormal", "standflip"), u"on its own level plane, other side")
expect("new planes face down", ("minusnormal",), u"turned right side up")
expect("center planes face the other way", ("backplanes",), HOSE)
expect("no distances to the wall", ("ydim",), u"it stays 2-1/4", missing=[WALL])
expect("no elevation in the template", ("noelevation",), u"by its offset", missing=[ANY, DRAG])
expect("no distances up and down", ("zdim",), u"by its offset", missing=[ANY, DRAG])
expect("no handle line", ("linehandle",), u"no way worked", missing=[DRAG])
expect("ends can't be locked", ("endlock",), HOSE, missing=[DRAG])
expect("project doesn't see the handle", ("unseen",), u"MISSING", missing=[u"Generic Model: the project sees the handle",
                                                                        u"Plumbing Fixture: the project sees the handle"])
expect("the boxes don't hide", ("hiddenseen",), u"MISSING", missing=[u"Generic Model: the check boxes", u"Fixture: the check boxes"])
expect("no face references", ("faces",), u"built reference (up)")
expect("purge left something", ("stubborn",), u"Revit refused")
expect("no purge", ("nopurge",), u"no purge for tools", missing=[u"Purge unused"])
# the hose can't turn: the family comes without it, and says so
report = expect("no hinge", ("faces", "built", "align", "partangle"), u"Built without a hose", BARE, [ANY, HOSE, DRAG])
check("the bare family is still tested", not report or u"PASS Flex test, " in report and u"PASS Generic Model: 7 placed" in report, report)
if mine():
    kind, report, saved = click(("badrange",))
    check("a formula Revit refuses", kind == "warn" and not saved and u"Formula for 'Hose Angle' refused" in report, report[:400])
if mine():
    kind, report, saved = click(("planehost", "planesketch", "stucklevel", "offsetparam"))
    check("nothing can go up and down", kind == "warn" and not saved and u"Valve trim can't be placed" in report, report[:400])
if mine():
    kind, report, saved = click((), template=False)
    check("no template", kind == "warn" and u"Can't find 'Generic Model.rft'" in report, report)
if mine():
    kind, report, saved = click(("projects",))
    check("project test can't run", kind == "warn" and saved and u"(failed)" in saved[0], saved)

# what is saved: one type, everything at its start, both materials kept, no connectors
state, real_save = [], F.Document.SaveAs


def look(self, path, opts):
    if os.path.basename(path) in GOOD:
        v = self.values()
        off = [n for n, k, x, _ in sh.PARAMS if not close(v[n] * (1 if k == sh.YESNO else 12.0), x)]
        state.append(([t.Name for t in self.fm.Types], off, len(self.of(F.Material)), len(self.of(F.Leftover)),
                      len(self.of(F.ConnectorElement))))
        fp = self.fm.params
        state.append([n for n, _, _, scope in sh.PARAMS if fp[n].inst != (scope == "one") or fp[n].formula])
        state.append([n for n, p in fp.items() if p.formula and not p.tip])
        state.append(sorted(set(i.driven["Finish"] for i in self.of(F.FamilyInstance))))
    real_save(self, path, opts)


F.Document.SaveAs = look
click()
F.Document.SaveAs = real_save
check("saved state", state == [([sh.TYPE], [], 2, 0, 0), [], [], ["Finish", "Window Finish"]], state)

F.FAULT["n"], F.FAULT["commits"] = 0, 0
click()
total, commits = F.FAULT["n"], F.FAULT["commits"]
faults([s for s in [("at", 1 + n * total // 4) for n in range(4)] + [("commit", 1 + n * commits // 4) for n in range(4)] if mine()])


# 3. mutations: a wrong family must not pass its own test. A wrong hose may only cost it the hose
def mutated(name, attr, value, bare=False):
    if not mine():
        return
    keep = getattr(sh, attr)
    setattr(sh, attr, value)
    try:
        kind, report, saved = click()
        check("mutation caught: " + name, GOOD[0] not in saved or kind != "ok", saved)
        check("mutation holds the family back: " + name, bare or kind != "ok", saved)
    finally:
        setattr(sh, attr, keep)


def formula(name, text):
    assert name in dict(sh.FORMULAS)
    return [(n, text if n == name else f) for n, f in sh.FORMULAS]


for name, text, bare in (
        ("Valve X", "Side + Valve Across", 0), ("Showerhead X", "Side - Showerhead Across", 0), ("Valve Z", "Below + Diverter Height", 0),
        ("Upper Mount Z", "Bar Z + Bar Length - Mount Inset", 0), ("Slider Used", "Slider Height", 0),
        ("Window X", "Side + if(Opening on Left, -1 * ADA Window Across, ADA Window Across)", 0),
        ("Bar Out", "Wall to Bar", 0), ("Gap Used", "Elbow to Bar", 0),
        ("Hose Angle", "2 * Square Angle - atan(Hose Out / Gap Used)", 1), ("Span", "Gap Used + Hose Out", 1),
        ("Loop Free", "(Outlet Level + Hook Level + Bend Length + Loop Straight - Hose Length) / 2", 1),
        ("Loop Level", "Loop Free", 1), ("Right Leg", "Left Leg", 1),
        ("Height Out of Range", "or({}, {}, {})".format(sh.outside("Valve Height", "Valve Handle Length"),
                                                       sh.outside("Diverter Height", "Diverter Handle Length"),
                                                       sh.outside("Slider Height")), 0),
        ("Height Out of Range", "Valve Height > Window Top", 0), ("Across Out of Range", sh.beside("Valve Across"), 0),
        ("Hose Under Code", "Hose Length < Hose Top", 0), ("Slider Past Bar", "Slider Height > Slider High + Tolerance", 0)):
    mutated(name + ": " + text, "FORMULAS", formula(name, text), bare)

answer[0] = u"Cancel"
try:
    click()
    check("cancel stops", False)
except (SystemExit, OSError):
    pass
finish()
