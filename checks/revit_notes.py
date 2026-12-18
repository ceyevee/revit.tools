"""What Chris must do in Revit to see this branch, found by comparing the ribbon with main.
Never fails: it prints notes for the PR's "Revit test" section and the handoff message.

Revit/pyRevit facts behind the notes (learned the hard way, 2026-12-18):
- A NEW ribbon item (button, pulldown, panel), even inside an existing pulldown, appears only after
  Revit is closed and reopened. pyRevit Update and Reload are not enough.
- A renamed/re-iconed item or a changed bundle.yaml layout needs pyRevit Reload after Update.
- Script-only changes: pyRevit Update is enough (each click reads the script again), except that a
  button with __persistentengine__ = True keeps its engine and lib/ modules: Reload after Update.
Usage: python3 checks/revit_notes.py [base ref, default origin/main]"""
import os
import subprocess
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAB = "CI Tools.tab"
ITEM = (".pushbutton", ".pulldown", ".panel", ".splitbutton", ".splitpushbutton", ".stack", ".urlbutton")


def git(*args):
    try:
        return subprocess.check_output(("git", "-C", root) + args, stderr=subprocess.DEVNULL).decode("utf-8")
    except Exception:
        return None


def items(paths):
    """Ribbon item folders (relative to the tab) in a list of file paths."""
    out = set()
    for p in paths:
        parts = p.split("/")
        for i, part in enumerate(parts):
            if part.endswith(ITEM):
                out.add("/".join(parts[1:i + 1]))
    return out


base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
if git("rev-parse", "--verify", "-q", base) is None:
    base = "main" if git("rev-parse", "--verify", "-q", "main") is not None else None
mb = git("merge-base", base, "HEAD") if base else None
if not mb:
    print("REVIT NOTES: no main branch to compare with (shallow clone?); skipped")
    sys.exit(0)
label, base = base, mb.strip()     # compare with where this branch left main, not main's newest commit

old = [p for p in git("ls-tree", "-r", "--name-only", base, "--", TAB).splitlines() if p]
new = [p for p in (git("ls-files", "--", TAB) or "").splitlines() if p]
new += [p for p in (git("ls-files", "--others", "--exclude-standard", "--", TAB) or "").splitlines() if p]
changed = set((git("diff", "--name-only", base, "--") or "").splitlines())
changed |= set((git("ls-files", "--others", "--exclude-standard") or "").splitlines())

added = sorted(items(new) - items(old))
removed = sorted(items(old) - items(new))
looks = sorted(p for p in changed if p.startswith(TAB) and (p.endswith("bundle.yaml") or p.endswith(".png")))
scripts = sorted(p for p in changed if p.endswith(".py") and (p.startswith(TAB) or p.startswith("lib/")))
persistent = []
for p in scripts:
    full = os.path.join(root, p)
    if p.startswith(TAB) and os.path.exists(full) and "__persistentengine__ = True" in open(full, encoding="utf-8").read():
        persistent.append(p)
lib_changed = any(p.startswith("lib/") for p in scripts)

notes = []
if added or removed:
    notes.append("RESTART REVIT: after pyRevit Update, close Revit and open it again (Reload is not enough). "
                 "New: {}. Removed: {}.".format(", ".join(added) or "none", ", ".join(removed) or "none"))
elif looks:
    notes.append("RELOAD: after pyRevit Update, click pyRevit > Reload (ribbon names/icons/layout changed: {})."
                 .format(", ".join(looks)))
elif lib_changed or persistent:
    notes.append("RELOAD: after pyRevit Update, click pyRevit > Reload (lib/ changed or a button keeps its "
                 "engine, so the old code stays loaded until Reload).")
elif scripts:
    notes.append("UPDATE: pyRevit Update is enough (script-only change).")
print("REVIT NOTES (vs {}):".format(label))
for n in notes or ["Nothing changes in Revit (no ribbon, script or lib changes)."]:
    print("  " + n)
