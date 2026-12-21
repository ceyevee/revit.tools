# -*- coding: utf-8 -*-
"""Runs the Connector panel buttons (Grooved, Weld -> lib/ci_endconn.py) against the fab simulator.
Builds two-pipe runs, selects pipes, clicks the real button script and checks which end changed, what
was skipped, what stays selected and what the summary says. The simulator is NOT Revit.
Usage: python checks/sim/test_endconn.py   (prints ENDCONN PASS or the failures). Runs on CPython 3
(with checks/sim/cpython on the path) and IronPython 2.7."""
from __future__ import print_function
import os
import runpy
import sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..", "..")
sys.path.insert(0, os.path.join(root, "lib"))
try:
    import builtins
    builtins.unicode = str      # CPython 3: the scripts are IronPython 2.7 code
    sys.path.insert(0, os.path.join(here, "cpython"))     # a fake .NET System module
except ImportError:
    pass                        # IronPython 2.7: the real System namespace, like pyRevit
import pyrevit
import fabsim as F
import ci_ui

doc = pyrevit._doc
sel = pyrevit.revit.uidoc.Selection
BUTTONS = os.path.join(root, "CI Tools.tab", "Connector.panel")
GROOVED, WELD = 1, 15        # fabsim connector ids for "Grooved Ends: Grooved End", "Weld Ends: Bevel End 37.5"

shown = []                   # (window kind, text) the button showed


def record(kind):
    def show(self, msg, *a, **k):
        shown.append((kind, msg))
        if kind == "stop":
            raise SystemExit(msg)
    return show


ci_ui.UI.toast = record("toast")
ci_ui.UI.check_list = record("check")
ci_ui.UI.stop = record("stop")

fails = []


def check(name, ok, info=""):
    if not ok:
        fails.append(u"{} {}".format(name, info))


# a copper soldered pipe (both ends "Solder/Ftg"), so Grooved and Weld are real changes
pipe_btn = [b for s in doc._cfg._services for pal in s._pal for b in pal[1]
            if b._kind == "straight" and b._ends == (4, 4)][0]
cap_btn = [b for s in doc._cfg._services for pal in s._pal for b in pal[1] if b._kind == "cap"][0]


def pipe(x=0.0):
    p = F.FabricationPart(doc, pipe_btn, 1.0 / 12)
    p._translate(F.XYZ(x, 0, 0))
    return p


def run_pair():
    """Pipe a (end 0 free) joined at its end 1 to pipe b (end 1 free)."""
    a, b = pipe(), pipe(21.0)
    a._conns[1].ConnectTo(b._conns[0])
    return a, b


def click(button, ids):
    del shown[:]
    sel.SetElementIds([e.Id for e in ids])
    try:
        runpy.run_path(os.path.join(BUTTONS, button + ".pushbutton", "script.py"), run_name="__main__")
    except SystemExit:
        pass


# 1. Grooved: free end changes, joined end doesn't, one summary toast, selection untouched
a, b = run_pair()
before = a._conns[1]._body
click("Grooved", [a])
check("grooved free end", a._conns[0]._body == GROOVED, a._conns[0]._body)
check("grooved joined end kept", a._conns[1]._body == before)
check("grooved toast", shown == [("toast", "1 changed to Grooved Ends: Grooved End")], shown)

# 2. Clicking again: already set, nothing changes, still a clean toast
click("Grooved", [a])
check("already set", shown == [("toast", "0 changed to Grooved Ends: Grooved End")], shown)

# 3. Weld on both pipes of a run: both free ends change
a, b = run_pair()
click("Weld", [a, b])
check("weld a", a._conns[0]._body == WELD, a._conns[0]._body)
check("weld b", b._conns[1]._body == WELD, b._conns[1]._body)
check("weld toast", shown == [("toast", "2 changed to Weld Ends: Bevel End 37.5")], shown)

# 4. Skips: both ends free, both ends connected, a one-ended part. Skipped parts stay selected.
a, b = run_pair()
lone = pipe(100.0)
c = pipe(42.0)
b._conns[1].ConnectTo(c._conns[0])            # b now has both ends connected
cap = F.FabricationPart(doc, cap_btn, 1.0 / 12)
click("Grooved", [a, lone, b, cap])
check("skip changes only a", a._conns[0]._body == GROOVED and lone._conns[0]._body != GROOVED)
check("skip list", len(shown) == 1 and shown[0][0] == "check"
      and shown[0][1] == "1 changed to Grooved Ends: Grooved End, 3 need a look", shown)
left = set(i.Value for i in sel.GetElementIds())
check("skipped stay selected", left == set([lone.Id.Value, b.Id.Value, cap.Id.Value]), left)

# 5. Nothing selected: stops with a message, changes nothing
click("Weld", [])
check("nothing selected", shown == [("stop", "Select fabrication pipes first")], shown)

# 6. One undo: rolling the transaction back restores the end
a, b = run_pair()
t = F.Transaction(doc, "outer")
t.Start()
click("Weld", [a])
t.RollBack()
check("undo restores end", a._conns[0]._body != WELD, a._conns[0]._body)

for f in fails:
    print("FAIL " + f)
print("ENDCONN {} (6 cases)".format("FAIL" if fails else "PASS"))
sys.exit(1 if fails else 0)
