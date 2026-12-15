"""Runs a CI Tools button against the fab simulator (fabsim.py) and fails if its test cases fail.
Usage: PYTHONPATH=checks/sim python3 checks/sim/run.py <script.py>
The simulator is NOT Revit. It catches script errors and logic slips before Chris tests in Revit."""
import sys, re, runpy, builtins
builtins.unicode = str
import pyrevit

try:
    runpy.run_path(sys.argv[1], run_name="__main__")
except SystemExit as ex:
    print("script stopped:", ex)
left = len(pyrevit._doc._els)
handlers = len(pyrevit._doc.Application.FailuresProcessing.handlers)
last = pyrevit.ALERTS[-1] if pyrevit.ALERTS else ""
m = re.search(r"(\d+) of (\d+) cases passed", last)
ok = m is not None and m.group(1) == m.group(2) and int(m.group(2)) > 0 and left == 0 and handlers == 0
print("elements left in model: {} | warning handlers left: {}".format(left, handlers))
print("SIM PASS" if ok else "SIM FAIL")
if not ok:
    for a in pyrevit.ALERTS:
        print(a)
sys.exit(0 if ok else 1)
