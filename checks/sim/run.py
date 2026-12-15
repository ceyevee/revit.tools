"""Runs a CI Tools button against the fab simulator (fabsim.py) and fails if its test cases fail.
Usage: PYTHONPATH=checks/sim python3 checks/sim/run.py <script.py> [--shift] [--expect N]
--shift runs it as a Shift+click; --expect N also fails unless exactly N cases ran.
The simulator is NOT Revit. It catches script errors and logic slips before Chris tests in Revit."""
from __future__ import print_function
import sys, re, runpy
try:
    import builtins
    builtins.unicode = str      # CPython 3: the scripts are IronPython 2.7 code
except ImportError:
    pass                        # IronPython 2.7 already has unicode
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import pyrevit

shift = "--shift" in sys.argv
expect = int(sys.argv[sys.argv.index("--expect") + 1]) if "--expect" in sys.argv else None
try:
    runpy.run_path(sys.argv[1], init_globals={"__shiftclick__": shift}, run_name="__main__")
except SystemExit as ex:
    print("script stopped:", ex)
left = len(pyrevit._doc._els) + len(pyrevit._doc._tags)
handlers = len(pyrevit._doc.Application.FailuresProcessing.handlers)
last = pyrevit.ALERTS[-1] if pyrevit.ALERTS else ""
m = re.search(r"(\d+) of (\d+) cases passed", last)
ok = m is not None and m.group(1) == m.group(2) and int(m.group(2)) > 0 and left == 0 and handlers == 0
if expect is not None and (m is None or int(m.group(2)) != expect):
    print("expected {} cases".format(expect))
    ok = False
print("elements left in model: {} | warning handlers left: {}".format(left, handlers))
print("SIM PASS" if ok else "SIM FAIL")
if not ok:
    for a in pyrevit.ALERTS:
        print(a)
sys.exit(0 if ok else 1)
