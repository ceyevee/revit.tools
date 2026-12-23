# -*- coding: utf-8 -*-
"""Tests for the Renumber button. First its logic (lib/ci_renumber.py), then the real button script run
against the fab simulator: the window's answers and the clicks are given by the test, and the names, colors,
undo and messages are checked. The simulator is NOT Revit.
Usage: python checks/sim/test_renumber.py   (prints RENUMBER PASS or the failures). Runs on CPython 3
(with checks/sim/cpython on the path) and IronPython 2.7."""
from __future__ import print_function
import os
import runpy
import shutil
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..", "..")
sys.path.insert(0, os.path.join(root, "lib"))
try:
    import builtins
    builtins.unicode = str      # CPython 3: the scripts are IronPython 2.7 code
    sys.path.insert(0, os.path.join(here, "cpython"))     # a fake .NET System module
except ImportError:
    pass                        # IronPython 2.7: the real System namespace, like pyRevit
import ci_renumber as rn

fails, count = [], [0]


def check(name, ok, info=""):
    count[0] += 1
    if not ok:
        fails.append(u"{} {}".format(name, info))


# ==== the logic ===================================================================================
KNOWN = [u"DCW", u"DHW", u"DHWR", u"SS", u"SSV", u"CHWS", u"CHWR", u"HHWS", u"CWS", u"RWL", u"V"]
for prefix, service, want in [
        (u"L2-DCW-", u"DCW", None), (u"L2-DHW-", u"DCW", u"DHW"), (u"L2-DCW-", u"DHW", u"DCW"),
        (u"l2-dhw-", u"DCW", u"DHW"), (u"L2DHW-", u"DCW", u"DHW"), (u"VDHW-", u"DCW", u"DHW"),
        (u"L2-DHWR-", u"DHW", u"DHWR"), (u"L2-DHW-", u"DHWR", u"DHW"), (u"L2-DHWR-", u"DHWR", None),
        (u"L2-CW-", u"DCW", None), (u"MECH-", u"DCW", None), (u"L2-DCW-DHW-", u"DCW", u"DHW"),
        (u"L2-DCW-", u"DCW / DHW", None), (u"L2-DHW-", u"DCW / DHW", None), (u"L2-SS-", u"DCW / DHW", u"SS"),
        (u"L2-DHW-", rn.UNDEFINED, None), (u"VDCW-", u"DCW", None), (u"L2-SSV-", u"SS", u"SSV"), (u"", u"DCW", None),
        (u"L2-DCWDHW-", u"DCW", u"DHW"), (u"VDHWR-", u"DHW", u"DHWR"), (u"VDHWR-", u"DHWR", None),
        (u"L2-V-", u"DCW", u"V"), (u"V-DCW-", u"DCW", None), (u"DCWCW-", u"DCW", None)]:
    check("wrong_service {} on {}".format(prefix, service), rn.wrong_service(prefix, service, KNOWN) == want,
          rn.wrong_service(prefix, service, KNOWN))
for prefix, old, new, want in [
        (u"L2-DCW-", u"DCW", u"DHW", u"L2-DHW-"), (u"", None, u"DCW", u"DCW-"), (u"L2-", rn.UNDEFINED, u"DCW", u"L2-DCW-"),
        (u"L2-DCW-", u"DCW", rn.UNDEFINED, u"L2-"), (u"L2-CW-", u"DCW", u"DHW", u"L2-DHW-"),
        (u"CW-", u"DCW", u"DHW", u"DHW-"), (u"L2-DHWR-", u"DHWR", u"DHW", u"L2-DHW-")]:
    got = rn.change_service(prefix, old, new)
    check("change_service {} {}>{}".format(prefix, old, new), got == want, got)

names = {1: u"L2-DCW-01", 2: u"L2-DCW-7", 3: u"L2-DHW-09", 4: u"l2-dcw-03", 5: u"L2-DCW-03", 6: None, 7: u"L2-DCW-3A"}
used = rn.used_numbers(names, u"L2-DCW-")
check("used", dict((n, sorted(i)) for n, i in used.items()) == {1: [1], 7: [2], 3: [4, 5]}, used)
check("next first", rn.next_first(names, u"L2-DHW-", 1) == u"10" and rn.next_first(names, u"L9-", 1) == u"01")
check("next first, own parts left out", rn.next_first(names, u"L2-DHW-", 1, [3]) == u"01")
check("next first step", rn.next_first({1: u"A-090"}, u"A-", 10) == u"100")
check("99 to 100", rn.make_name(u"A-", 99, 2) + rn.make_name(u"A-", 100, 2) == u"A-99A-100")
check("clashes step", rn.clashes({1: 0, 2: 0, 5: 0, 9: 0}, 1, 4) == [1, 5, 9])
c = rn.Counter(u"A-", u"01", u"1", {2: [8], 3: [9]})
seq = [c.name()]
c.advance()
seq.append(c.name())
check("counter skips", seq == [u"A-01", u"A-04"] and c.skipped == [2, 3], (seq, c.skipped))
c.back_to(1)
check("counter back", c.name() == u"A-01" and c.skipped == [])

grid = [(0, 10, "a"), (5, 10.1, "b"), (10, 9.95, "c"), (0.1, 0, "d"), (5, 0, "e")]
for order, want in [(u"Left to Right", "adbec"), (u"Right to Left", "cbead"), (u"Top to Bottom", "abcde"),
                    (u"Bottom to Top", "deabc")]:
    got = "".join(rn.sort_parts(grid, order))
    check("sort " + order, got == want, got)


class P(object):
    def __init__(self, i, kind, service, cat=rn.FAB_PIPEWORK, rfa=False, minor=False):
        self.id, self.kind, self.service, self.cat, self.rfa, self.minor = i, kind, service, cat, rfa, minor


parts = [P(1, u"Valve", u"DCW"), P(2, u"Valve", u"DHW"), P(3, u"Pipework", u"DCW"), P(4, u"Weld", u"DCW", minor=True),
         P(5, u"Balance Valve", rn.UNDEFINED, u"Pipe Accessories", True)]


def setup(last=None, batch=False, names=None, some=None):
    return rn.Setup(some if some is not None else parts, lambda ps: [u"Comments", u"PMI Item Number"] if ps else [],
                    lambda p: names or {}, KNOWN, last, batch)


def values(fields):
    return dict((f["key"], f["value"]) for f in fields)


s = setup()
f = s.fields()
v = values(f)
check("defaults", (v["category"], v["kind"], v["param"], v["service"], v["prefix"], v["first"], v["step"]) ==
      (rn.FAB_PIPEWORK, u"Valve", u"PMI Item Number", u"DCW", u"DCW-", u"01", u"1"), v)
check("mode first", f[0]["key"] == "order" and f[0]["options"][0] == rn.CLICK and len(f[0]["options"]) == 5
      and v["order"] == rn.CLICK, f[0])
check("any .rfa", f[1]["options"] == [rn.FAB_PIPEWORK, u"Pipe Accessories", rn.ANY_FAMILY], f[1]["options"])
check("no All services when clicking", f[4]["options"] == [u"DCW", u"DHW"], f[4])


def edit(s, v, key, value):
    v[key] = value
    up = s.change(v, key)
    v.update(up["values"])
    return up


edit(s, v, "prefix", u"L2-DCW-")
up = edit(s, v, "service", u"DHW")
check("service change keeps the level", v["prefix"] == u"L2-DHW-" and up["ok"], v)
up = edit(s, v, "prefix", u"L2-DCW-")
check("prefix of another service blocks", not up["ok"] and u"DCW is a different service" in up["note"], up)
edit(s, v, "prefix", u"L2-DHW-")
for key, bad in [("first", u"x"), ("first", u""), ("step", u"0"), ("step", u"-1"), ("prefix", u" "), ("prefix", u"L2")]:
    keep = dict(v)
    up = edit(s, v, key, bad)
    check("blocked {}={}".format(key, bad), not up["ok"], up)
    v = keep
up = edit(s, v, "kind", rn.ALL)
check("All leaves welds out", len(s.scope(v)) == 3 and up["note"].endswith(u"in this view"), up)
up = edit(s, v, "category", rn.ANY_FAMILY)
check("any .rfa is undefined", v["service"] == rn.UNDEFINED and v["prefix"] == u"L2-" and s.targets(v)[0].id == 5, v)
check("dash alone after a level is fine", up["ok"], up)
s2 = setup(last=v)
check("last run is offered", values(s2.fields())["category"] == rn.ANY_FAMILY)
s3 = setup(batch=True, names={1: u"DCW-01", 9: u"DCW-04"})
v3 = values(s3.fields())
edit(s3, v3, "service", u"DCW")
check("batch offers after others only", v3["first"] == u"05" and v3["order"] == u"Left to Right", v3)
s3 = setup(batch=True, names={1: u"DCW-07", 9: u"DCW-04"}, last={"service": u"DCW", "kind": rn.ALL})
check("half filled goes on after the highest", values(s3.fields())["first"] == u"08")      # part 3 is empty
s3 = setup(batch=True, names={1: u"DCW-01"}, last={"service": u"DCW"})
check("all filled = do-over", values(s3.fields())["first"] == u"01")
s6 = rn.Setup(parts, lambda ps: [u"Comments"] + ([] if ps[0].rfa else [u"Mark", u"PMI Item Number"]),
              lambda p: {}, KNOWN)
v6 = values(s6.fields())
up = edit(s6, v6, "category", u"Pipe Accessories")
check("never another parameter by itself", v6["param"] is None and not up["ok"] and u"no PMI Item Number" in up["note"], up)
edit(s6, v6, "category", rn.FAB_PIPEWORK)
check("parameter comes back", v6["param"] == u"PMI Item Number", v6)
edit(s6, v6, "param", u"Mark")
edit(s6, v6, "category", u"Pipe Accessories")
edit(s6, v6, "category", rn.FAB_PIPEWORK)
check("picked parameter comes back", v6["param"] == u"Mark", v6)
s4 = setup(names={9: u"L2-DHW-03"})
v4 = values(s4.fields())
edit(s4, v4, "prefix", u"L2-DCW-")
up = edit(s4, v4, "order", rn.AUTO + u"Left to Right")
check("Auto takes every service", v4["service"] == rn.ALL_SERVICES and v4["prefix"] == u"L2-<Service>-" and up["ok"], v4)
check("Auto preview per service", up["note"] == u"Starts at L2-DCW-01, L2-DHW-04\n2 parts in this view", up["note"])
for bad in (u"L2-DCW-", u"L2-DHW-<Service>-", u"L2-<Service>"):
    keep = dict(v4)
    up = edit(s4, v4, "prefix", bad)
    check("Auto prefix {}".format(bad), up["ok"] == (bad == u"L2-<Service>"), up)
    v4 = keep
up = edit(s4, v4, "service", u"DHW")
check("Auto on one service", v4["prefix"] == u"L2-DHW-" and v4["first"] == u"04" and up["ok"], v4)
up = edit(s4, v4, "prefix", u"L2-<Service>-")
check("mark needs All", not up["ok"], up)
edit(s4, v4, "service", rn.ALL_SERVICES)
edit(s4, v4, "order", rn.CLICK)
check("back to clicking", v4["service"] in (u"DCW", u"DHW") and u"<" not in v4["prefix"], v4)
s5 = setup(last=dict(v4, order=rn.AUTO + u"Top to Bottom", service=rn.ALL_SERVICES, prefix=u"L2-<Service>-"))
v5 = values(s5.fields())
check("Auto is remembered", v5["order"] == rn.AUTO + u"Top to Bottom" and v5["service"] == rn.ALL_SERVICES
      and v5["prefix"] == u"L2-<Service>-", v5)
s5 = setup(batch=True, last=dict(v4, service=u"DCW", prefix=u"L2-DCW-", order=rn.CLICK))
check("mixed selection takes every service", values(s5.fields())["service"] == rn.ALL_SERVICES)
e = setup(some=[]).fields()
check("no parts doesn't crash", values(e)["category"] is None or values(e)["category"] == rn.ANY_FAMILY, e)
odd = setup(last={"prefix": u"L2-X-", "service": u"GONE", "kind": u"Nope", "category": u"Nope", "param": u"Nope"})
check("stale last choices", values(odd.fields())["kind"] == u"Valve")

# ==== the button ==================================================================================
import pyrevit
import fabsim as F
import ci_ui
from Autodesk.Revit.Exceptions import OperationCanceledException

doc, uidoc = pyrevit._doc, pyrevit.revit.uidoc
view = doc.ActiveView
SCRIPT = os.path.join(root, "CI Tools.tab", "Piping.panel", "Renumber.pushbutton", "script.py")
PMI = u"PMI Item Number"
home = tempfile.mkdtemp()
os.environ["APPDATA"] = home
shown = []                      # (window kind, text, rows)
asked = {}                      # what the form showed
answers = {}                    # what the test types in the form, and the answer to the choice
clicks = []                     # elements to click, functions to run, or an exception; then Esc
refused = []                    # clicks the filter didn't allow
bars = []


class Bar(object):
    def __init__(self, prompt, verb):
        self.log, self.open = [(prompt, 0, None)], True
        bars.append(self)

    def update(self, n=0, last=None, prompt=None):
        self.log.append((prompt, n, last))

    def close(self):
        self.open = False


def record(kind):
    def show(self, msg, body=None, *a, **k):
        shown.append((kind, msg, body))
        if kind == "stop":
            raise SystemExit(msg)
    return show


def form(self, msg, fields, change, **k):
    """Types the answers in one by one, like a user; the button works only when the window says ok."""
    v = dict((f["key"], f["value"]) for f in fields)
    asked.clear()
    asked.update(msg=msg, first=dict(v), fields=fields)
    up = change(dict(v), "")
    v.update(up["values"])
    for key, value in answers.get("form", []):
        v[key] = value
        up = change(dict(v), key)
        v.update(up["values"])
    asked.update(last=dict(v), note=up["note"], ok=up["ok"])
    return v if up["ok"] and not answers.get("cancel") else None


def choice(self, msg, options, *a, **k):
    shown.append(("choice", msg, k.get("body")))
    got = answers.get("choice")
    return got.pop(0) if isinstance(got, list) else got


def pick_object(kind, allow, prompt):
    while clicks:
        c = clicks.pop(0)
        if isinstance(c, Exception):
            raise c
        if not hasattr(c, "Id"):
            c()
            continue
        if allow.AllowElement(c):
            return F.Reference(c)
        refused.append(c.Id.Value)
    raise OperationCanceledException()


ci_ui.UI.toast = record("toast")
ci_ui.UI.check_list = record("check")
ci_ui.UI.stop = record("stop")
ci_ui.UI.form = form
ci_ui.UI.choice = choice
ci_ui.UI.click_bar = lambda self, prompt, verb=None: Bar(prompt, verb)
uidoc.Selection.PickObject = pick_object

buttons = [b for sv in doc._cfg._services for pal in sv._pal for b in pal[1]]


def fab(kind, service, x=0.0, y=0.0, name=None):
    b = [b for b in buttons if b._kind == kind and b._service.Abbreviation == service][0]
    e = F.FabricationPart(doc, b, 1.0 / 12)
    e._translate(F.XYZ(x, y, 0))
    e._params["eM_Service Type"].v = {"valve": u"Valve", "weld": u"Weld"}.get(kind, u"Pipework")
    e._params[PMI] = F.Param(PMI, F.StorageType.String, name, doc=doc)
    return e


def rfa(family, x=0.0, y=0.0, cat=("Pipe Accessories", -2008055)):
    e = F.FamilyInstance(doc, family, F.Category(*cat), F.XYZ(x, y, 0))
    e._params[PMI] = F.Param(PMI, F.StorageType.String, None, doc=doc)
    return e


def name(e):
    return e._params[PMI].v


def names_now(*es):
    return [name(e) for e in es]


def fresh():
    """An empty model and no memory of the last run."""
    doc._els.clear()
    doc._state["looks"].clear()
    doc.IsWorkshared = False
    F.WorksharingUtils.others = set()
    if os.path.isdir(os.path.join(home, "CI Tools")):
        shutil.rmtree(os.path.join(home, "CI Tools"))
    view.RightDirection, view.UpDirection = F.XYZ(1, 0, 0), F.XYZ(0, 1, 0)


def press(form=(), todo=(), select=(), **more):
    """Clicks the Renumber button. form: [(box, text)]; todo: the clicks; select: selected first."""
    for box in (shown, refused, clicks, bars):
        del box[:]
    answers.clear()
    answers.update(form=list(form), **more)
    clicks.extend(todo)
    uidoc.Selection.SetElementIds([e.Id for e in select])
    try:
        runpy.run_path(SCRIPT, run_name="__main__")
    except SystemExit:
        pass
    check("no transaction left open", doc._open == 0, doc._open)
    check("bar closed", not [b for b in bars if b.open])


def looks():
    return dict((k, look.set) for k, look in doc._state["looks"].items() if look.set)


L2 = [("prefix", u"L2-DCW-")]

# 1. Click mode: the order of the clicks is the order of the numbers; one toast; view as it was
fresh()
a, b, c = fab("valve", "DCW"), fab("valve", "DCW", 5), fab("valve", "DCW", 10)
press(L2, [c, a, b])
check("click order", names_now(c, a, b) == [u"L2-DCW-01", u"L2-DCW-02", u"L2-DCW-03"], names_now(c, a, b))
check("one toast", shown == [("toast", u"3 parts numbered", u"L2-DCW-01 to L2-DCW-03 in PMI Item Number")], shown)
check("bar", bars[0].log[0][0] == u"Next: L2-DCW-01" and bars[0].log[-1] == (u"Next: L2-DCW-04", 3, u"L2-DCW-03"),
      bars[0].log)
check("view colors back", looks() == {}, looks())

# 2. The next run remembers the setup and goes on after the highest number
d = fab("valve", "DCW", 15)
press([], [d])
check("goes on", name(d) == u"L2-DCW-04" and asked["first"]["prefix"] == u"L2-DCW-", (name(d), asked["first"]))

# 3. The service lock: a DHW valve is grayed, can't be clicked, and other things aren't touched
fresh()
cold, hot, pipe = fab("valve", "DCW"), fab("valve", "DHW", 5), fab("straight", "DHW", 10)
was = F.OverrideGraphicSettings()
was.SetHalftone(True)
doc._state["looks"][hot.Id.Value] = was          # its own look before the run
seen = {}
press([("service", u"DCW")] + L2, [hot, pipe, cold, lambda: seen.update(looks())])
check("hot refused", refused == [hot.Id.Value, pipe.Id.Value] and name(hot) is None, refused)
check("hot is gray, cold green, pipe normal", seen[hot.Id.Value]["line"] == (190, 190, 190)
      and seen[cold.Id.Value]["line"] == (46, 139, 87) and pipe.Id.Value not in seen, seen)
check("own look is back", doc._state["looks"][hot.Id.Value] is was and list(looks()) == [hot.Id.Value], looks())

# 4. A DHW valve can't get a DCW name through the prefix either
press([("service", u"DHW"), ("prefix", u"L2-DCW-")], [hot])
check("prefix block", not asked["ok"] and name(hot) is None and shown == [], asked)

# 5. The last guard: the part's service changes after it was allowed
fresh()
cold = fab("valve", "DCW")


class Turncoat(object):
    """A part whose service reads DHW from the write on."""
    def __init__(self, e):
        self.e = e

    def __call__(self):
        self.e._params["eM_Service Abbreviation"].v = u"DHW"


real_pick = uidoc.Selection.PickObject


def late(kind, allow, prompt):
    ref = real_pick(kind, allow, prompt)
    cold._params["eM_Service Abbreviation"].v = u"DHW"
    return ref


uidoc.Selection.PickObject = late
press(L2, [cold])
uidoc.Selection.PickObject = real_pick
check("last guard", name(cold) is None and shown[-1][0] == "check" and u"on DHW, not DCW" in shown[-1][2][0]["detail"],
      shown)

# 6. Click the last one again: its old name comes back and the number is used for the next click
fresh()
a, b = fab("valve", "DCW", 0, 0, u"OLD"), fab("valve", "DCW", 5)
press(L2, [a, a, b, a], choice=u"Overwrite From Now On")
check("take back", names_now(b, a) == [u"L2-DCW-01", u"L2-DCW-02"], names_now(b, a))
fresh()
a, b = fab("valve", "DCW", 0, 0, u"OLD"), fab("valve", "DCW", 5)
press(L2, [a, b, a, b, a], choice=u"Overwrite This One")
check("only the last can be taken back", name(a) == u"OLD" and name(b) is None and refused == [a.Id.Value],
      (names_now(a, b), refused))
check("all taken back = nothing said", [x[0] for x in shown] == ["choice"] and looks() == {}, shown)

# 6b. A part that already has something is never overwritten without a yes
fresh()
a, b, c, d = [fab("valve", "DCW", 5 * i, 0, n) for i, n in enumerate((u"V-7", u"V-8", u"V-9", None))]
press(L2, [a, b, c, d], choice=[u"Keep It", u"Overwrite This One", None])
check("keep, one, closed", names_now(a, b, c, d) == [u"V-7", u"L2-DCW-01", u"V-9", u"L2-DCW-02"], names_now(a, b, c, d))
check("asked each time", [x[1] for x in shown if x[0] == "choice"] ==
      [u"This part already has V-7", u"This part already has V-8", u"This part already has V-9"], shown)
press(L2, [a, c], choice=[u"Overwrite From Now On"])
check("from now on", names_now(a, c) == [u"L2-DCW-03", u"L2-DCW-04"] and len(shown) == 2, shown)
for answer, want in [(u"Keep Them", [u"V-7", u"L2-DCW-01"]), (u"Overwrite Them", [u"L2-DCW-01", u"L2-DCW-02"]),
                     (None, [u"V-7", None])]:
    fresh()
    a, b = fab("valve", "DCW", 0, 0, u"V-7"), fab("valve", "DCW", 5)
    press(L2, select=[a, b], choice=answer)
    check("selection: {}".format(answer), names_now(a, b) == want, names_now(a, b))
    check("asked once", shown[0][:2] == ("choice", u"1 of 2 parts already has a PMI Item Number"), shown[0])
    if answer == u"Keep Them":
        check("kept is said", shown[-1] == ("toast", u"1 part numbered",
                                            u"L2-DCW-01 in PMI Item Number\n1 part kept what it had"), shown[-1])

# 6b2. Half filled, then overwritten: both ways of picking the service start at 01, or where the user says
for mode in ([("service", u"DCW")] + L2, [("prefix", u"L2-<Service>-")]):
    for typed, want in ([], (1, 2, 3)), ([("first", u"20")], (20, 21, 22)):
        fresh()
        trio = [fab("valve", "DCW", 5 * i, 0, n) for i, n in enumerate((u"L2-DCW-01", u"L2-DCW-02", None))]
        press([("order", rn.AUTO + u"Left to Right"), ("service", rn.ALL_SERVICES)] + mode + typed,
              choice=u"Overwrite Them")
        check("overwrite start {} {}".format(mode, typed), names_now(*trio) == [u"L2-DCW-%02d" % n for n in want],
              names_now(*trio))

# 6c. A value typed after the question was answered is safe too (Auto and a selection)
fresh()
a, b = fab("valve", "DCW"), fab("valve", "DCW", 5)
real_start = F.Transaction.Start


def someone_types(self):
    b._params[PMI].v = u"V-1"
    return real_start(self)


F.Transaction.Start = someone_types
press(L2, select=[a, b])
F.Transaction.Start = real_start
check("late value kept", names_now(a, b) == [u"L2-DCW-01", u"V-1"] and shown[-1][0] == "check", (names_now(a, b), shown))

# 6d. Auto: every valve in the view, each service on its own; pipe and welds untouched
fresh()
c2, c1, h1, h2 = fab("valve", "DCW", 9), fab("valve", "DCW", 1), fab("valve", "DHW", 3), fab("valve", "DHW", 5)
pipe, loose = fab("straight", "DCW", 30), rfa("Outside Valve", 60)
AUTO = [("order", rn.AUTO + u"Left to Right"), ("prefix", u"L2-<Service>-")]
press(AUTO)
check("auto", names_now(c1, c2, h1, h2, pipe, loose) ==
      [u"L2-DCW-01", u"L2-DCW-02", u"L2-DHW-01", u"L2-DHW-02", None, None], names_now(c1, c2, h1, h2, pipe, loose))
check("auto toast", shown == [("toast", u"4 parts numbered", u"L2-DCW-01 to L2-DCW-02\nL2-DHW-01 to L2-DHW-02 in "
                                                             u"PMI Item Number")] and not bars, shown)
c3 = fab("valve", "DCW", 0)
press([], choice=u"Keep Them")
check("auto again fills only the new one", names_now(c3, c1, c2, h1) ==
      [u"L2-DCW-03", u"L2-DCW-01", u"L2-DCW-02", u"L2-DHW-01"], names_now(c3, c1, c2, h1))
press([], choice=u"Overwrite Them")
check("auto do-over", names_now(c3, c1, c2, h1, h2) ==
      [u"L2-DCW-01", u"L2-DCW-02", u"L2-DCW-03", u"L2-DHW-01", u"L2-DHW-02"], names_now(c3, c1, c2, h1, h2))
press([], choice=u"Keep Them")
check("auto, nothing left", shown[-1][:2] == ("toast", u"Nothing was numbered"), shown)
press([("service", u"DHW")], choice=u"Overwrite Them")
check("auto on one service", names_now(c3, h1) == [u"L2-DCW-01", u"L2-DHW-01"] and shown[-1][0] == "toast", shown)

# 6e. Auto: a part between two services or with none has no name of its own: left alone and listed
fresh()
cold, hot = fab("straight", "DCW"), fab("straight", "DHW", 21.5)
mix, none, good = rfa("Mixing Valve", 21), rfa("Mixing Valve", 80), rfa("Mixing Valve", 121)
cold2 = fab("straight", "DCW", 100)
cold._conns[1].ConnectTo(mix._conns[0])
mix._conns[1].ConnectTo(hot._conns[0])
cold2._conns[1].ConnectTo(good._conns[0])
press([("order", rn.AUTO + u"Left to Right"), ("category", u"Pipe Accessories"), ("kind", u"Mixing Valve")])
check("no single service", names_now(mix, none, good) == [None, None, u"DCW-01"]
      and [r["title"] for r in shown[-1][2]] == [u"1 part on DCW / DHW", u"1 part on Undefined"], shown)

# 7. Numbers already used: skipped by default, or numbered over with the other holder listed
fresh()
old = fab("valve", "DCW", 0, 0, u"L2-DCW-02")
a, b = fab("valve", "DCW", 5), fab("valve", "DCW", 10)
press(L2 + [("first", u"01")], [a, b], choice=u"Keep Them")
check("keep", names_now(old, a, b) == [u"L2-DCW-02", u"L2-DCW-01", u"L2-DCW-03"], names_now(old, a, b))
a._params[PMI].v = b._params[PMI].v = None
press(L2 + [("first", u"01")], [a, b], choice=u"Number Them Over")
press(L2 + [("first", u"01")], [a, b], choice=u"Number Them Over")
check("same numbers again", names_now(a, b) == [u"L2-DCW-01", u"L2-DCW-02"] and [x[0] for x in shown] ==
      ["choice", "check"], shown)
check("number over", names_now(a, b) == [u"L2-DCW-01", u"L2-DCW-02"] and name(old) == u"L2-DCW-02"
      and shown[-1][0] == "check" and shown[-1][2][0]["ids"] == [old.Id.Value], shown)
a._params[PMI].v = b._params[PMI].v = None
fresh()
a, b, c = fab("valve", "DCW", 0, 0, u"L2-DCW-05"), fab("valve", "DCW", 5), fab("valve", "DCW", 9, 0, u"L2-DCW-06")
press(L2 + [("first", u"04")], [a, b], choice=[u"Keep Them", u"Overwrite This One"])
check("an overwritten number is free again", names_now(a, b) == [u"L2-DCW-04", u"L2-DCW-05"], names_now(a, b))
press(L2 + [("first", u"05")], [b], choice=None)
check("choice cancelled", names_now(a, b) == [u"L2-DCW-04", u"L2-DCW-05"])

# 8. Order mode: rows as seen on screen, in a plan and in a section
fresh()
grid = [fab("valve", "DCW", x, y) for y in (10, 0) for x in (10, 0, 5)]
press(L2 + [("order", u"Top to Bottom")], select=grid)
check("top to bottom", names_now(*grid) == [u"L2-DCW-0%d" % n for n in (3, 1, 2, 6, 4, 5)], names_now(*grid))
check("selection stays", len(uidoc.Selection.GetElementIds()) == 6 and not bars)
view.RightDirection, view.UpDirection = F.XYZ(-1, 0, 0), F.XYZ(0, 0, 1)      # looking at it from behind
press(L2 + [("order", u"Left to Right"), ("first", u"07")], select=grid[:3], choice=u"Overwrite Them")
check("from behind", names_now(*grid[:3]) == [u"L2-DCW-07", u"L2-DCW-09", u"L2-DCW-08"], names_now(*grid[:3]))

# 9. Order mode leaves other services alone and says so; a number held outside the selection is skipped
fresh()
a, b, hot = fab("valve", "DCW", 0), fab("valve", "DCW", 5), fab("valve", "DHW", 2)
out = fab("valve", "DCW", 50, 0, u"L2-DCW-02")
press([("service", u"DCW")] + L2 + [("first", u"01")], select=[a, b, hot])
check("others alone", names_now(a, b, hot, out) == [u"L2-DCW-01", u"L2-DCW-03", None, u"L2-DCW-02"],
      names_now(a, b, hot, out))
rows = shown[-1][2]
check("both listed", [r["badge"] for r in rows] == [u"Skipped", u"Service"]
      and rows[0]["ids"] == [out.Id.Value] and rows[1]["ids"] == [hot.Id.Value], rows)

# 10. Outside families: the service comes from the pipe they sit on, through a flange; never through a pump
fresh()
pipe = fab("straight", "DHW")
flange, valve, loose = rfa("Flange", 21), rfa("Outside Valve", 21.5), rfa("Outside Valve", 40)
pipe._conns[1].ConnectTo(flange._conns[0])
flange._conns[1].ConnectTo(valve._conns[0])
pump = rfa("Pump", 22, 0, ("Mechanical Equipment", -2001140))
valve._conns[1].ConnectTo(pump._conns[0])
beyond = rfa("Outside Valve", 22.5)
pump._conns[1].ConnectTo(beyond._conns[0])
press([("category", rn.ANY_FAMILY), ("kind", u"Outside Valve"), ("service", u"DHW"), ("prefix", u"L1-DHW-")],
      [loose, beyond, valve])
check("rfa service from the pipe", names_now(loose, beyond, valve) == [None, None, u"L1-DHW-01"],
      names_now(loose, beyond, valve))
pump.Category = F.Category("Plumbing Fixtures", -2001160)
press([("category", rn.ANY_FAMILY), ("kind", u"Outside Valve"), ("service", rn.UNDEFINED), ("prefix", u"X-")],
      [valve, beyond, loose])
check("a fixture is never passed through", name(beyond) == u"X-01")
check("undefined", names_now(loose, valve) == [u"X-02", u"L1-DHW-01"], names_now(loose, valve))

# 10b. A mixing valve joins two services; the check valve behind it is on its own side only
fresh()
cold, mix, chk, hot = fab("straight", "DCW"), rfa("Mixing Valve", 21), rfa("Check", 21.5), fab("straight", "DHW", 22)
for one, two in ((cold, mix), (mix, chk), (chk, hot)):
    one._conns[1].ConnectTo(two._conns[0])
MODE = [("order", rn.AUTO + u"Left to Right"), ("category", u"Pipe Accessories"), ("kind", rn.ALL)]
press(MODE + [("prefix", u"<Service>-")])
check("nearest pipe counts", name(chk) == u"DHW-01" and name(mix) is not None, names_now(mix, chk))
fresh()
cold, mix, flange, chk = fab("straight", "DCW"), rfa("Mixing Valve", 21), rfa("Flange", 21.5), rfa("Check", 22)
for one, two in ((cold, mix), (mix, flange), (flange, chk)):
    one._conns[1].ConnectTo(two._conns[0])
mix._conns.append(F.Connector(mix, 2, F.XYZ(21, 1, 0), F.XYZ(0, 1, 0), 0.04, 0))
press(MODE + [("prefix", u"<Service>-")])
check("a third port ends the search", names_now(mix, flange, chk) == [u"DCW-01", None, None], names_now(mix, flange, chk))

# 11. Plumbing fixtures: never offered, selected or clicked
fresh()
lav = rfa("Lavatory", 0, 0, ("Plumbing Fixtures", -2001160))
v1, v2 = rfa("Outside Valve", 5), rfa("Outside Valve", 9)
press([("prefix", u"L1-X-")], select=[lav, v1, v2])
check("fixture left out", name(lav) is None and name(v2) == u"L1-X-02"
      and u"Plumbing Fixtures" not in asked["fields"][1]["options"], asked)
press([("category", rn.ANY_FAMILY), ("kind", rn.ALL), ("prefix", u"L1-Y-")], [lav, v1], choice=u"Overwrite This One")
check("fixture can't be clicked", name(lav) is None and refused == [lav.Id.Value] and name(v1) == u"L1-Y-01")
fresh()
rfa("Lavatory", 0, 0, ("Plumbing Fixtures", -2001160))
press()
check("only fixtures", shown[0][0] == "stop", shown)

# 12. An assembly stands for the parts in it
fresh()
a, b = fab("valve", "DCW", 5), fab("valve", "DCW", 0)
asm = F.AssemblyInstance(doc, [a, b])
press(L2, select=[asm])
check("assembly", names_now(b, a) == [u"L2-DCW-01", u"L2-DCW-02"], names_now(b, a))

# 13. Parts that can't be written: listed, the number goes to the next part
fresh()
a, b, c, d = [fab("valve", "DCW", x) for x in (0, 5, 10, 15)]
a._params[PMI].IsReadOnly = True
del b._params[PMI]
doc.IsWorkshared = True
F.WorksharingUtils.others = set([c.Id.Value])
press(L2, select=[a, b, c, d])
check("unwritable", name(d) == u"L2-DCW-01" and name(c) is None, names_now(a, c, d))
text = u" ".join(r["detail"] for r in shown[-1][2])
check("reasons", u"can't be edited" in text and u"has no PMI Item Number" in text and u"checked out" in text, text)
press(L2 + [("first", u"05")], [c, d], choice=u"Overwrite This One")
check("same in click mode", name(c) is None and name(d) == u"L2-DCW-05" and [x[0] for x in shown] == ["toast", "choice", "check"], shown)

# 13b. Revit keeps something else than what was written: the old value goes back
fresh()
a, b = fab("valve", "DCW", 0, 0, u"V-1"), fab("valve", "DCW", 5)
whole = a._params[PMI].Set
a._params[PMI].Set = lambda v: whole(v if v == u"V-1" else v[:4])
press(L2, [a, b], choice=u"Overwrite This One")
check("cut-off value taken out", names_now(a, b) == [u"V-1", u"L2-DCW-01"] and shown[-1][0] == "check",
      (names_now(a, b), shown))

# 13c. Revit refuses the whole batch: plain words, nothing changed
fresh()
a, b = fab("valve", "DCW"), fab("valve", "DCW", 5)
real_commit = F.Transaction.Commit
F.Transaction.Commit = lambda s: s.RollBack()
press(L2, select=[a, b])
F.Transaction.Commit = real_commit
check("batch refused", names_now(a, b) == [None, None] and shown[-1][:2] == ("stop", u"Nothing was changed"), shown)

# 14. One undo; a crash in the middle leaves nothing behind
fresh()
a, b = fab("valve", "DCW"), fab("valve", "DCW", 5)
t = F.TransactionGroup(doc, "outer")
t.Start()
press(L2, [a, b])
t.RollBack()
check("undo", names_now(a, b) == [None, None] and looks() == {})
press(L2, [a, ValueError("the view was closed"), b])
check("pick error keeps what's done", names_now(a, b) == [u"L2-DCW-01", None] and looks() == {}
      and shown[-1][2][0]["badge"] == u"Stopped early", shown)

# 15. Revit undoes one write: the count goes back and the next part gets that number
fresh()
a, b = fab("valve", "DCW"), fab("valve", "DCW", 5)
real_commit = F.Transaction.Commit


def bad_commit(self):
    if name(a) and not name(b):
        self.RollBack()
        return self._status
    return real_commit(self)


F.Transaction.Commit = bad_commit
press(L2, [a, b])
F.Transaction.Commit = real_commit
check("undone write", names_now(a, b) == [None, u"L2-DCW-01"] and shown[-1][0] == "check", (names_now(a, b), shown))

# 16. A view that can't be colored: numbering still works
fresh()
a, hot = fab("valve", "DCW"), fab("valve", "DHW", 5)
view.AreGraphicsOverridesAllowed = lambda: False
press([("service", u"DCW")] + L2, [hot, a])
del view.AreGraphicsOverridesAllowed
check("no colors", name(a) == u"L2-DCW-01" and name(hot) is None and looks() == {})
real_set = F.View.SetElementOverrides
F.View.SetElementOverrides = lambda s, i, o: 1 / 0
a._params[PMI].v = None
press(L2 + [("first", u"01")], [a])
F.View.SetElementOverrides = real_set
check("coloring fails", name(a) == u"L2-DCW-01" and shown[-1][0] == "toast", shown)

# 17. One part selected: click mode, starting with that part's kind and service
fresh()
a, hot = fab("valve", "DCW"), fab("valve", "DHW", 5)
press(L2, [a])
press([], [hot], select=[hot])
check("starts from the selected part", asked["first"]["service"] == u"DHW" and name(hot) == u"L2-DHW-01",
      (asked["first"], name(hot)))

# 18. Cancel, no view
press(L2, [a], cancel=True)
check("cancel", shown == [] and not bars)
doc.ActiveView = F.View(F.ElementId(7), None)
press()
check("a schedule is open", shown[0][0] == "stop", shown)
doc.ActiveView = view

shutil.rmtree(home)
for f in fails:
    print(u"FAIL " + f)
print(u"RENUMBER {} ({} checks)".format(u"FAIL" if fails else u"PASS", count[0]))
sys.exit(1 if fails else 0)
