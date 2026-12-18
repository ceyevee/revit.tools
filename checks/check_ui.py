"""Every CI Tools window goes through lib/ci_ui.py, so all tools keep the one look Chris approved
(2026-12-18). Fails when a button script calls a plain pyRevit window or prints straight to the output
window instead. Allowed: a line marked  # plain-ok  (a deliberate fallback, e.g. Swap Valve's old list).
Usage: python checks/check_ui.py <script.py>..."""
import re
import sys

PLAIN = re.compile(r"\bforms\.(alert|toast|ask_for_string|ask_for_one_item|CommandSwitchWindow|SelectFromList)\b"
                   r"|^\s*print\s*\(")
bad = 0
for path in sys.argv[1:]:
    if "CI Tools.tab" not in path.replace("\\", "/"):
        continue
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        if PLAIN.search(line) and "# plain-ok" not in line:
            print("ERROR {}:{}: use lib/ci_ui.py (ui.message / ui.toast / ui.pick / ...) instead: {}".format(
                path, n, line.strip()))
            bad += 1
print("UI RULE {} ({} plain window call(s))".format("PASS" if not bad else "FAIL", bad))
sys.exit(1 if bad else 0)
