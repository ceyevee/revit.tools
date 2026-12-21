# -*- coding: utf-8 -*-
"""Smoke test for Swap Valve's new-valve window code (PickerWindow) without WPF: the window class is
run against stand-in controls, so Python mistakes in building rows, search, counts and Place show up
here instead of in Revit. WPF layout itself can only be seen in Revit.
Usage: python checks/sim/test_window.py   (prints WINDOW PASS or the failures)"""
from __future__ import print_function
import io
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..", "..")
sys.path.insert(0, os.path.join(root, "lib"))
import ci_valvepicker as vp
import ci_ui

SCRIPT = os.path.join(root, "CI Tools.tab", "Piping.panel", "Swap Valve.pushbutton", "script.py")
src = io.open(SCRIPT, encoding="utf-8").read().replace(u"\r\n", u"\n")
part = src[src.index(u"def size_text("):src.index(u"def classic_pick(")]


class Any(object):
    """Accepts any attribute, call or assignment (a WPF object or namespace stand-in)."""
    def __init__(self, name="any"):
        object.__setattr__(self, "_name", name)

    def __getattr__(self, k):
        v = Any(self._name + "." + k)
        object.__setattr__(self, k, v)
        return v

    def __call__(self, *a, **k):
        return Any(self._name + "()")


class Items(list):
    def Clear(self):
        del self[:]

    def Add(self, x):
        self.append(x)


class Panel(Any):
    def __init__(self, name):
        Any.__init__(self, name)
        object.__setattr__(self, "Children", Items())


class ListBox(Any):
    def __init__(self):
        Any.__init__(self, "l_items")
        object.__setattr__(self, "Items", Items())
        object.__setattr__(self, "SelectedIndex", -1)

    def ScrollIntoView(self, x):
        pass


class FakeWPF(object):
    def __init__(self, xaml, literal_string=False):
        self.schedule_head = Any("schedule_head")
        self.t_info = Any("t_info")
        self.p_chips = Panel("p_chips")
        self.c_service = Any("c_service")
        self.c_service.SelectedIndex = -1
        self.t_search = Any("t_search")
        self.t_search.Text = u""
        self.t_hint = Any("t_hint")
        self.t_count = Any("t_count")
        self.c_all = Any("c_all")
        self.c_all.IsChecked = False
        self.l_items = ListBox()
        self.closed = False

    def FindResource(self, key):
        return Any(key)

    def Close(self):
        self.closed = True


def first_line(ex):
    return u"{}".format(ex).splitlines()[0] if u"{}".format(ex) else u""


ns = {"PICKER_XAML": u"", "vp": vp, "forms": Any("forms"), "Windows": Any("Windows"), "Controls": Any("Controls"),
      "Media": Any("Media"), "first_line": first_line, "_u": lambda v: u"{}".format(v)}
class FakeGrid(Panel):
    def __init__(self):
        Panel.__init__(self, "grid")
        self.ColumnDefinitions = Items()

    @staticmethod
    def SetColumn(cell, index):
        cell.col = index


ns["ci_ui"] = ci_ui
ns["Controls"].Grid = FakeGrid
ns["Controls"].StackPanel = lambda: Panel("stack")
ns["forms"].WPFWindow = FakeWPF
exec(compile(part, SCRIPT, "exec"), ns)
PickerWindow = ns["PickerWindow"]
size_text = ns["size_text"]

fails = []
count = [0]


def check(name, ok, got=None):
    count[0] += 1
    if not ok:
        fails.append(u"{}  (got: {})".format(name, got))


check("size text", [size_text(x) for x in (4.0, 2.5, 0.75, 0, None)] == [u'4"', u'2.5"', u'0.75"', u"", u""],
      [size_text(x) for x in (4.0, 2.5, 0.75, 0, None)])

E = vp.Entry
S1 = u"Mechanical Piping: CHWR (CU Solder Nibco x BW Weld Bend)"
S2 = u"Mechanical Piping: CHWR (CU Viega ProPress)"
S3 = u"Mechanical Piping: CHWR (CS Grooved Victaulic)"
OT = u"Mechanical Piping: HHWS (CU Soldered Nibco)"


class VL(object):
    def __init__(self):
        self.catalog = vp.Catalog([
            E(S1, u"Valves", u"LD-2000 Butterfly Valve", 2, 0),
            E(S1, u"Valves", u"Nibco T-585-70 Ball Valve", 2, 1),
            E(S1, u"Fittings", u"Elbow", 1, 0),
            E(S2, u"Valves", u"Nibco PC-585-70 Ball Valve (Press)", 2, 0),
            E(S3, u"Valves", u"VIC-300 Butterfly Valve Lever Lock", 2, 0),
            E(OT, u"Valves", u"Nibco T-585-70 Ball Valve", 2, 0),
        ])
        self.all_read = False

    def read_all(self):
        self.all_read = True


vl = VL()
choices = vl.catalog.same_system_services(u"CHWR (CU Solder Nibco x BW Weld Bend)", u"CHWR")
recent = vp.add_recent([], vl.catalog.entries[4])
info = {"title": u"MILWAUKEE BUTTERFLY VALVE  ·  4\"", "chips": [(u"CHWR", True), (u"CHWR (CU ...)", False), (u"", False)]}
w = PickerWindow(vl, recent, choices, u"CHWR", info)


def names(win):
    return [r[1].name for r in win.rows if r[1] is not None]


check("fixed headings", [c.Text for c in w.schedule_head.Child.Children] ==
      [u"Model", u"Manufacturer", u"Type", u"Service", u"Palette"])
check("recent label", w.l_items.Items[0].Content.Children[0].Text == u"Recently Used")
for idx, (_, entry) in enumerate(w.rows):
    if entry is not None:
        cells = w.l_items.Items[idx].Content.Children
        check("schedule order", [c.col for c in cells] == list(range(5)))
        check("row identity", tuple(c.Text for c in cells) == vp.schedule_cells(entry))
check("heading text", w.t_info.Text == info["title"], w.t_info.Text)
check("empty chips left out", len(w.p_chips.Children) == 2, len(w.p_chips.Children))
check("dropdown shows short names, own service first, All services last",
      list(w.c_service.ItemsSource) == [vp.short_name(S1), vp.short_name(S3), vp.short_name(S2), vp.ALL_SERVICES],
      list(w.c_service.ItemsSource))
check("opens: recent, then own service only", names(w) == [u"VIC-300 Butterfly Valve Lever Lock",
                                                              u"LD-2000 Butterfly Valve", u"Nibco T-585-70 Ball Valve"], names(w))
check("one list row per row (headers included)", len(w.l_items.Items) == len(w.rows) == 5, (len(w.l_items.Items), len(w.rows)))
check("first valve highlighted (Enter repeats the last valve)", w.l_items.SelectedIndex == 1, w.l_items.SelectedIndex)
check("count", w.t_count.Text == u"2 valves", w.t_count.Text)

w.t_search.Text = u"nibco"
w.on_change(None, None)
check("typing 'nibco' finds Nibco valves in every CHWR service, not HHWS",
      names(w) == [u"Nibco T-585-70 Ball Valve", u"Nibco PC-585-70 Ball Valve (Press)"] and
      [r[1].service for r in w.rows if r[1] is not None] == [S1, S2], [r[0] for r in w.rows])
check("count while typing", w.t_count.Text == u"2 of 4 valves", w.t_count.Text)
check("hint hidden while typing", w.t_hint.Visibility is ns["Windows"].Visibility.Collapsed, w.t_hint.Visibility)

w.on_place(None, None)
check("Place returns the highlighted valve and closes",
      w.chosen is not None and w.chosen.name == u"Nibco T-585-70 Ball Valve" and w.closed, w.chosen)

w2 = PickerWindow(vl, [], choices, u"CHWR", info)
w2.l_items.SelectedIndex = 0
w2.on_place(None, None)
check("Place on a header does nothing", w2.chosen is None and not w2.closed, w2.chosen)
w2.c_service.SelectedIndex = 3
w2.on_change(None, None)
check("All services reads every service and lists them", vl.all_read and u"HHWS" in u" ".join(r[0] for r in w2.rows),
      [r[0] for r in w2.rows])
w2.c_all.IsChecked = True
w2.c_service.SelectedIndex = 0
w2.t_search.Text = u""
w2.on_change(None, None)
check("Every part shows fittings too", u"Elbow" in names(w2) and w2.t_count.Text == u"3 parts", (names(w2), w2.t_count.Text))

if fails:
    print("WINDOW FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("WINDOW PASS ({} checks)".format(count[0]))
