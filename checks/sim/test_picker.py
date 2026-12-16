"""Tests for lib/ci_valvepicker.py (Swap Valve's valve list logic). Runs on IronPython 2.7 and CPython 3.
Usage: python checks/sim/test_picker.py   (prints PICKER PASS or the failures)"""
from __future__ import print_function
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import ci_valvepicker as vp

E = vp.Entry
HS = u"Mechanical Piping: HHWS (CU Soldered Nibco)"
HP = u"Mechanical Piping: HHWS (CU Viega ProPress)"
HB = u"Mechanical Piping: HHWS (CU Solder Nibco x BW Weld Bend)"
HR = u"Mechanical Piping: HHWR (CU Soldered Nibco)"
DC = u"Plumbing - Water: DCW (CU Soldered Nibco)"
cat = vp.Catalog([
    E(HS, u"Valves", u"Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", 2, 0),
    E(HS, u"Valves", u"Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)", 2, 1),
    E(HS, u"Fittings", u"600 Reducing Coupling CxC", 1, 0),
    E(HS, u"Balancing", u"Circuit Setter", 3, 0),
    E(HS, u"Balancing Valves", u"Circuit Setter", 4, 0),
    E(HP, u"Valves", u"Viega No.2973 Ball Valve (PxP)", 2, 0),
    E(HB, u"Valves", u"S-585-70 Ball Valve", 2, 0),
    E(HR, u"Valves", u"Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", 2, 0),
    E(DC, u"Valves", u"Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)", 2, 0),
])
fails = []
count = [0]


def check(name, ok, got=None):
    count[0] += 1
    if not ok:
        fails.append(u"{}  (got: {})".format(name, got))


def texts(rows):
    return [r[0] for r in rows]


def entries(rows):
    return [r[1] for r in rows if r[1] is not None]


check("system_of", [vp.system_of(x) for x in (HS, DC, u"Z-Existing", u"", None)] == [u"HHWS", u"DCW", u"Z-EXISTING", u"", u""],
      [vp.system_of(x) for x in (HS, DC, u"Z-Existing", u"", None)])
check("valve word", [e.is_valve for e in cat.entries] == [True, True, False, False, True, True, True, True, True],
      [e.is_valve for e in cat.entries])
check("same system services: own first, then by name, other systems left out",
      cat.same_system_services(HS) == [HS, HB, HP], cat.same_system_services(HS))

# no recent: this service's valves only, sorted, no header
r = vp.rows(cat, [], HS, u"HHWS")
check("service valves only", [e.name for e in entries(r)] == [
    u"Circuit Setter", u"Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)",
    u"Milwaukee Bronze 2-Piece Ball Valve UPBA450 (CxC)"], texts(r))
check("no header for one service", all(e is not None for _, e in r), texts(r))
r = vp.rows(cat, [], HS, u"HHWS", valves_only=False)
check("every part when asked", len(entries(r)) == 5, texts(r))
check("texts unique", len(set(texts(r))) == len(r), texts(r))

# recent list: same system only, newest first, unloaded ones dropped
recent = []
for e in (cat.entries[5], cat.entries[8], cat.entries[0], cat.entries[7]):
    recent = vp.add_recent(recent, e)
recent.insert(1, {"service": u"Gone service", "palette": u"Valves", "name": u"Old valve"})
r = vp.rows(cat, recent, HS, u"HHWS")
check("recent header first", r[0] == (vp.HEADER_RECENT, None), texts(r)[:2])
rec = [e for t, e in r if t.startswith(vp.RECENT_MARK)]
check("recent: same system, newest first, DCW and HHWR left out",
      [x.key for x in rec] == [cat.entries[0].key, cat.entries[5].key], texts(r))
r_all = vp.rows(cat, recent, vp.ALL_SERVICES, u"HHWS")
check("all services: every loaded recent, then every service with headers",
      len([e for t, e in r_all if t.startswith(vp.RECENT_MARK)]) == 4 and
      sum(1 for t, e in r_all if e is None) == 1 + 5, texts(r_all))

# search
r = vp.rows(cat, recent, HS, u"HHWS", u"fpt upba")
check("search: every word must match", [e.name for e in entries(r)] == [
    u"Milwaukee Bronze 2-Piece Ball Valve UPBA400 (FPT)"], texts(r))
r = vp.rows(cat, recent, HS, u"HHWS", u"PROPRESS")
check("search: matches service name, any case, recent included",
      [e.key for e in entries(r)] == [cat.entries[5].key], texts(r))
r = vp.rows(cat, recent, HS, u"HHWS", u"nothing like this")
check("search: no match, empty list", r == [], texts(r))

# add_recent: dedupe, move to front, limit
rr = []
for i in range(15):
    rr = vp.add_recent(rr, E(HS, u"Valves", u"V{}".format(i)))
rr = vp.add_recent(rr, E(HS, u"Valves", u"V7"))
check("recent limit 10", len(rr) == vp.RECENT_MAX, len(rr))
check("re-used valve moves to the front, once", [d["name"] for d in rr][:3] == [u"V7", u"V14", u"V13"] and
      [d["name"] for d in rr].count(u"V7") == 1, [d["name"] for d in rr])

# save / load / last valve (Shift+click)
path = os.path.join(tempfile.mkdtemp(), u"sub", u"recent.json")
check("save", vp.save_recent(recent, path), path)
back = vp.load_recent(path)
check("load round trip", [d["name"] for d in back] == [d["name"] for d in recent], back)
mixed = [cat.entries[7].to_json(), cat.entries[8].to_json(), cat.entries[5].to_json(), cat.entries[0].to_json()]
first = [r for r in vp.rows(cat, mixed, HS, u"HHWS") if r[1] is not None][0]
check("the window highlights the newest valve of this system (Enter repeats it)",
      first[1].key == cat.entries[5].key, first[0])
bad = os.path.join(tempfile.mkdtemp(), u"bad.json")
open(bad, "w").write("not json")
check("bad file loads as empty", vp.load_recent(bad) == [])
check("missing file loads as empty", vp.load_recent(bad + u"x") == [])

# systems: whole first word, short names as Revit parts show them, lazily read services
check("system of a short name", vp.system_of(u"CHWR (CU Solder Nibco x BW Weld Bend)") == u"CHWR")
check("system with no space before (", vp.system_of(u"Plumbing: DHWR(CU)") == u"DHWR", vp.system_of(u"Plumbing: DHWR(CU)"))
check("short name", vp.short_name(HS) == u"HHWS (CU Soldered Nibco)", vp.short_name(HS))
DW = u"Plumbing - Water: DHW (CU Soldered Nibco)"
DR = u"Plumbing - Water: DHWR (CU Soldered Nibco)"
lazy = vp.Catalog([E(DW, u"Valves", u"Ball Valve", 1, 0)], services=[HS, HP, DR, DW, HR])
check("all service names known before their buttons are read", lazy.services == [HS, HP, DR, DW, HR], lazy.services)
check("DHW never lists DHWR", lazy.services_of(u"DHW") == [DW], lazy.services_of(u"DHW"))
check("DHWR never lists DHW", lazy.services_of(u"dhwr") == [DR], lazy.services_of(u"dhwr"))
check("a part's short service name finds its full name, first in the list",
      lazy.same_system_services(u"HHWS (CU Viega ProPress)") == [HP, HS], lazy.same_system_services(u"HHWS (CU Viega ProPress)"))
check("the abbreviation decides the system",
      lazy.same_system_services(u"DHW (CU Soldered Nibco)", u"DHW") == [DW], lazy.same_system_services(u"DHW (CU Soldered Nibco)", u"DHW"))
lazy.add([E(HS, u"Valves", u"V1", 2, 0), E(DW, u"Valves", u"Ball Valve", 1, 0)])
check("adding entries later skips duplicates", len(lazy.entries) == 2 and lazy.services == [HS, HP, DR, DW, HR],
      (len(lazy.entries), lazy.services))

if fails:
    print("PICKER FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("PICKER PASS ({} checks)".format(count[0]))
