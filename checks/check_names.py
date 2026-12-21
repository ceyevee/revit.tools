"""Finds undefined names (typos, a missing import) in the CI Tools scripts with pyflakes, including
code that only runs in Revit and that no other check reaches (the plain-window fallbacks, Revit-only
branches). IronPython builtins (unicode, basestring, __revit__...) are allowed.
Also fails on dead code pyflakes can prove: unused imports and local variables assigned but never used.
Usage: python checks/check_names.py <script.py>...   (needs: pip install pyflakes)"""
import sys

from pyflakes import api, reporter as rep, messages

IRONPYTHON = {"unicode", "basestring", "long", "unichr", "xrange", "raw_input", "__revit__", "__shiftclick__",
              "__forceddebugmode__", "__ci_test__", "__file__"}


class Collect(rep.Reporter):
    def __init__(self):
        rep.Reporter.__init__(self, sys.stdout, sys.stderr)
        self.found = []

    def flake(self, m):
        if isinstance(m, messages.UndefinedName) and m.message_args[0] not in IRONPYTHON:
            self.found.append(str(m))
        elif isinstance(m, (messages.UnusedImport, messages.UnusedVariable)):
            self.found.append(str(m))


bad = 0
for path in sys.argv[1:]:
    r = Collect()
    api.checkPath(path, r)
    for f in r.found:
        print("ERROR " + f)
    bad += len(r.found)
print("NAMES {} ({} undefined or unused name(s))".format("PASS" if not bad else "FAIL", bad))
sys.exit(1 if bad else 0)
