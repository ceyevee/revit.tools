# -*- coding: utf-8 -*-
"""Tests for the CI Tools windows (lib/ci_ui_text.py and lib/ci_ui.py) without WPF or Revit.
ci_ui_text is tested directly. ci_ui is driven against stand-in WPF controls: every window is built,
its buttons are "clicked" by calling the handlers the code wired up, and the results are checked.
So Python mistakes (wrong names, a missing argument, a bad result) show up here, not in Revit.
Real WPF drawing can only be seen in Revit (Dev > UI Preview).
Usage: python checks/sim/test_ui.py   (prints UI PASS or the failures). Runs on CPython 3 and IronPython 2.7."""
from __future__ import print_function
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "..", "lib"))
import ci_ui_text as ut
import ci_ui

fails = []


def check(name, ok, info=""):
    if not ok:
        fails.append(u"{} {}".format(name, info))


# ---- ci_ui_text ----------------------------------------------------------------------------------
check("split", ut.split_message(u"Head\nline 2\nline 3") == (u"Head", u"line 2\nline 3"))
check("split body", ut.split_message(u"Head", u" Body ") == (u"Head", u"Body"))
check("split empty", ut.split_message(None) == (u"", u""))
check("footer build", ut.footer(u"build 22.6 (new windows)") == u"build 22.6")
check("footer none", ut.footer(None) == ut.VERSION)
check("kind", ut.kind("nope") == "info" and ut.kind("err") == "err")
check("accent", ut.accent(True) == ut.ORANGE and ut.accent(False) == ut.BLUE)
check("toast ok closes", ut.toast_seconds("ok") == ut.TOAST_SECONDS)
check("toast warn stays", ut.toast_seconds("warn") is None and ut.toast_seconds("err") is None)
check("toast forced", ut.toast_seconds("warn", 2) == 2 and ut.toast_seconds("ok", 0) is None)
check("match words", ut.matches(u"nib ball", u"Nibco T-585 Ball Valve"))
check("match all words", not ut.matches(u"nib gate", u"Nibco T-585 Ball Valve"))
check("match hint", ut.matches(u"steel", u"Weld (ID 12)", u"Carbon Steel"))
check("match empty", ut.matches(u"", u"x"))
ents = [(u"Weld (ID 12)", u"Butt weld", 12), (u"Weld Socket (ID 31)", u"Socket weld", 31)]
check("filter", [e[2] for e in ut.filter_items(ents, u"socket")] == [31])
check("filter skips hints", ut.filter_items(ents, u"butt") == [])
check("filter hints on request", [e[2] for e in ut.filter_items(ents, u"butt", hints=True)] == [12])
# Search only finds what the row SHOWS: try every word of every label and hint; each hit must show it.
sample = ents + [(u"Nibco T-585", u"CHWR (CU Soldered Nibco)", 1), (u"Valve 2", u"CHWR (CU Soldered Nibco)", 2)]
seen_words = set(u" ".join(a + u" " + b for a, b, _ in sample).lower().split())
hidden = [(w, e[0]) for w in sorted(seen_words) for e in ut.filter_items(sample, w) if w not in e[0].lower()]
check("every pick search hit shows the word in its row", not hidden, hidden[:5])
check("bar empty", ut.bar_parts(u"Click a valve", 0, None) == (u"Click a valve", u"", u""))
check("bar count", ut.bar_parts(u"Click", 3, u"Nibco")[1:] == (u"3", u"swapped \u00b7 last: Nibco"))
check("bar verb", ut.bar_parts(u"Click", 3, u"A-03", u"numbered")[2] == u"numbered \u00b7 last: A-03")
rows = ut.check_rows([{"kind": "err", "badge": "left open", "title": "A", "ids": [5, None]},
                      {"badge": "not swapped", "title": "B", "detail": "why", "ids": [6]},
                      {"kind": "err", "badge": "Left open", "title": "C"}])
check("rows clean", rows[0]["badge"] == u"LEFT OPEN" and rows[0]["ids"] == [5] and rows[1]["kind"] == "warn"
      and rows[2]["ids"] == [])
check("chips", ut.check_chips(rows) == [(u"2 left open", "err"), (u"1 not swapped", "warn")],
      ut.check_chips(rows))
lines = ut.check_lines(rows, lambda ids: u"[link {}]".format(ids))
check("plain lines", lines[0] == u"- **Left open:** A [link [5]]" and u"(why)" in lines[1], lines)
check("place toast", ut.place((0, 0, 1000, 800), (300, 100), "bottom-right") == (684, 654))
check("place bar", ut.place((100, 50, 1100, 800), (400, 60), "top-center") == (400, 66))
check("place tiny", ut.place((0, 0, 100, 100), (300, 300), "bottom-right") == (0, 0))


# ---- stand-in WPF --------------------------------------------------------------------------------
class Items(list):
    def Clear(self):
        del self[:]

    def Add(self, x):
        self.append(x)

    def Remove(self, x):
        list.remove(self, x)


class Any(object):
    """Accepts any attribute, call or assignment; `x.Event += f` keeps f in x.handlers."""
    LISTS = ("Children", "Items", "ColumnDefinitions")

    def __init__(self, name="any"):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "handlers", [])

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        v = Items() if k in Any.LISTS else Any(self._name + "." + k)
        object.__setattr__(self, k, v)
        return v

    def __call__(self, *a, **k):
        return Any(self._name + "()")

    def __iadd__(self, f):
        self.handlers.append(f)
        return self

    def fire(self, *a):
        for f in list(self.handlers):
            f(*a)


class Ev(object):
    def __init__(self, key=None):
        self.Key = key
        self.Handled = False


class Ctl(Any):
    """A control made in code (Button(), TextBlock(), ...)."""


class Box(Any):
    """A text box or drop-down that fires its event when the code or the user changes it, as in WPF."""
    def __init__(self, name):
        Any.__init__(self, name)
        object.__setattr__(self, "Text", u"")
        object.__setattr__(self, "SelectedIndex", -1)

    def __setattr__(self, k, v):
        old = self.__dict__.get(k)
        object.__setattr__(self, k, v)
        if k in ("Text", "SelectedIndex") and v != old:
            (self.TextChanged if k == "Text" else self.SelectionChanged).fire(self, None)


class ListBox(Any):
    def __init__(self, name):
        Any.__init__(self, name)
        object.__setattr__(self, "SelectedIndex", -1)

    def ScrollIntoView(self, x):
        pass

    @property
    def SelectedItem(self):
        return self.Items[self.SelectedIndex] if 0 <= self.SelectedIndex < len(self.Items) else None


class Window(Any):
    def __init__(self, xaml, driver):
        Any.__init__(self, "Window")
        controls = {}
        for n in re.findall(r'x:Name="(\w+)"', xaml):
            controls[n] = ListBox(n) if n == "items" else Any(n)
            if n in ("search", "text_box"):
                object.__setattr__(controls[n], "Text", u"")
        object.__setattr__(self, "controls", controls)
        object.__setattr__(self, "keys", set(re.findall(r'x:Key="(\w+)"', xaml)))
        object.__setattr__(self, "closed", False)
        object.__setattr__(self, "shown", 0)
        object.__setattr__(self, "driver", driver)
        object.__setattr__(self, "ActualWidth", 300.0)
        object.__setattr__(self, "ActualHeight", 80.0)

    def FindName(self, n):
        return self.controls[n]                 # KeyError = the code asks for a control no window has

    def FindResource(self, k):
        assert k in self.keys, k
        return k

    def Close(self):
        object.__setattr__(self, "closed", True)

    def Show(self):
        object.__setattr__(self, "shown", self.shown + 1)

    def ShowDialog(self):
        self.Loaded.fire(self, None)
        self.driver(self)
        return True

    def UpdateLayout(self):
        pass


class NS(object):
    def __init__(self, name, **kw):
        self._name = name
        for k, v in kw.items():
            setattr(self, k, v)

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        v = Any(self._name + "." + k)
        setattr(self, k, v)
        return v


class Rect(object):
    Left, Top, Right, Bottom = 0.0, 0.0, 1600.0, 900.0


class FakeW(object):
    def __init__(self, driver=None, broken=False):
        self.driver = driver or (lambda w: None)
        self.broken = broken
        self.windows = []
        self.hooks = []
        self.opened = []
        self.esc = 0
        self.System = NS("System")
        self.win = NS("win", SystemParameters=NS("SP", WorkArea=Rect()))
        self.ctl = NS("ctl", Button=lambda: Ctl("Button"), TextBlock=lambda: Ctl("TextBlock"),
                      StackPanel=lambda: Ctl("StackPanel"), ListBoxItem=lambda: Ctl("ListBoxItem"),
                      TextBox=lambda: Box("TextBox"), ComboBox=lambda: Box("ComboBox"),
                      Border=lambda: Ctl("Border"), Grid=Grid, ColumnDefinition=lambda: Ctl("Col"))
        self.media, self.anim, self.inp = NS("media"), NS("anim"), NS("inp")
        self.threading = NS("threading", DispatcherTimer=Timer)
        self.interop = NS("interop", HwndSourceHook=self._hook)
        self.diag, self.markup = NS("diag"), NS("markup")

    def _hook(self, f):
        self.hooks.append(f)
        return f

    def brush(self, hexc):
        return hexc

    def load(self, xaml):
        if self.broken:
            raise Exception("XamlParseException: test")
        w = Window(xaml, self.driver)
        self.windows.append(w)
        return w

    def send_esc(self, hwnd=None):
        self.esc += 1
        self.esc_to = hwnd

    def open_path(self, p):
        self.opened.append(p)


class Timer(Any):
    def __init__(self):
        Any.__init__(self, "Timer")
        object.__setattr__(self, "running", False)

    def Start(self):
        object.__setattr__(self, "running", True)

    def Stop(self):
        object.__setattr__(self, "running", False)


class Grid(Ctl):
    def __init__(self, name="Grid"):
        Ctl.__init__(self, name)

    @staticmethod
    def SetColumn(el, i):
        object.__setattr__(el, "col", i)


def use(w):
    del ci_ui._W[:]
    ci_ui._W.append(w)
    ci_ui._live.clear()


def buttons(win, panel="buttons"):
    return dict((b.Content, b) for b in win.FindName(panel).Children)


def click(win, label, panel="buttons"):
    buttons(win, panel)[label].Click.fire(None, None)


class FakeForms(object):
    def __init__(self):
        self.calls = []

    def alert(self, msg, title="", options=None, cancel=False, **k):
        self.calls.append(("alert", msg, options))
        return options[-1] if options else True

    def toast(self, msg, title=""):
        self.calls.append(("toast", msg))

    def ask_for_string(self, default="", prompt="", title=""):
        self.calls.append(("ask", prompt))
        return u"typed"

    class SelectFromList(object):
        last = []

        @staticmethod
        def show(labels, **k):
            FakeForms.SelectFromList.last = list(labels)
            return labels[-1]


# ---- ci_ui windows -------------------------------------------------------------------------------
check("no WPF at import", ci_ui._W == [])
ui = ci_ui.UI("Swap Valve", build=u"build 22.6 (x)")

# message: OK, the main button, Esc
W = FakeW(lambda w: click(w, u"OK"))
use(W)
check("message OK", ui.message(u"4 valves swapped\nAll connected.", kind="ok") == u"OK")
w = W.windows[-1]
check("message head/body", w.FindName("head").Text == u"4 valves swapped"
      and w.FindName("body").Text == u"All connected.")
check("message icon", w.FindName("icon").Background == ut.GREEN and w.FindName("icon_text").Text == u"\u2713")
check("message footer", w.FindName("build_text").Text == u"build 22.6")
check("message title", w.FindName("title_text").Text == u"Swap Valve")
check("message primary", buttons(w)[u"OK"].IsDefault is True and buttons(w)[u"OK"].Background == ut.BLUE)
check("message closed", w.closed)

W = FakeW(lambda w: click(w, u"Open report"))
use(W)
check("message 2 buttons", ui.message(u"Head", u"Body", "warn", [u"Open report", u"OK"]) == u"Open report")
check("main button is last", buttons(W.windows[-1])[u"OK"].IsDefault is True
      and not getattr(buttons(W.windows[-1])[u"Open report"], "IsDefault", None) is True)


def esc(w):
    w.PreviewKeyDown.fire(w, Ev(W.inp.Key.Escape))


W = FakeW(esc)
use(W)
check("message Esc", ui.message(u"Head") is None and W.windows[-1].closed)

W = FakeW(lambda w: w.FindName("b_close").Click.fire(None, None))
use(W)
check("message close box", ui.message(u"Head") is None)

# dev = orange
W = FakeW(lambda w: click(w, u"Save"))
use(W)
dui = ci_ui.UI("Snapshot", dev=True)
check("ask_text", dui.ask_text(u"Name this snapshot", default=u"before", button=u"Save") == u"before")
w = W.windows[-1]
check("dev badge", w.FindName("badge").Background == ut.ORANGE)
check("dev button", buttons(w)[u"Save"].Background == ut.ORANGE)
check("dev footer", w.FindName("build_text").Text == ut.VERSION)


def type_then_save(w):
    w.FindName("text_box").Text = u"after"
    click(w, u"Save")


W = FakeW(type_then_save)
use(W)
check("ask_text typed", dui.ask_text(u"Name", button=u"Save") == u"after")
W = FakeW(lambda w: click(w, u"Cancel"))
use(W)
check("ask_text cancel", dui.ask_text(u"Name", button=u"Save") is None)

# choice
W = FakeW(lambda w: w.FindName("choices").Children[1].Click.fire(None, None))
use(W)
got = ui.choice(u"2 of 7 aren't visible", [(u"Zoom to the 5 visible", u"Stay in this view"),
                                           (u"Open Selection Box view", u"3D view")])
check("choice second", got == u"Open Selection Box view", got)
first = W.windows[-1].FindName("choices").Children[0]
check("choice first is default", first.IsDefault is True and first.Background == ut.SELECT)
check("choice hint", first.Content.Children[1].Text == u"Stay in this view")
W = FakeW(lambda w: click(w, u"Cancel"))
use(W)
check("choice cancel", ui.choice(u"Q", [u"A", u"B"]) is None)

# pick: search, arrows, Enter/OK, double-click
items = [u"Valve {}".format(i) for i in range(10)] + [u"Nibco ball"]


def search_nibco(w):
    w.FindName("search").Text = u"nibco"
    w.FindName("search").TextChanged.fire(None, None)
    click(w, u"Place")


W = FakeW(search_nibco)
use(W)
check("pick search", ui.pick(u"Pick", items, button=u"Place") == u"Nibco ball")
check("pick count", W.windows[-1].FindName("count_text").Text == u"1 of 11")
svc = [(u"Valve {}".format(i), u"CHWR (CU Soldered Nibco)") for i in range(8)] + [(u"Nibco T-585", u"CHWR")]


def search_svc(w):
    w.FindName("search").Text = u"nibco"
    w.FindName("search").TextChanged.fire(None, None)
    check("pick ignores the service line", w.FindName("count_text").Text == u"1 of 9", w.FindName("count_text").Text)
    click(w, u"OK")


W = FakeW(search_svc)
use(W)
check("pick name only", ui.pick(u"Pick", svc, label=lambda v: v[0], hint=lambda v: v[1]) == svc[-1])


def arrow_down(w):
    w.FindName("search").PreviewKeyDown.fire(None, Ev(W.inp.Key.Down))
    w.FindName("search").PreviewKeyDown.fire(None, Ev(W.inp.Key.Down))
    w.FindName("search").PreviewKeyDown.fire(None, Ev(W.inp.Key.Up))
    click(w, u"OK")


W = FakeW(arrow_down)
use(W)
check("pick arrows", ui.pick(u"Pick", items) == u"Valve 1")


def dbl(w):
    w.FindName("items").SelectedIndex = 1
    w.FindName("items").MouseDoubleClick.fire(None, None)


W = FakeW(dbl)
use(W)
got = ui.pick(u"Pick", [(12, u"Weld"), (31, u"Socket")], label=lambda x: x[1], hint=lambda x: u"ID {}".format(x[0]))
check("pick double-click + label/hint", got == (31, u"Socket"), got)
lst = W.windows[-1].FindName("items")
check("pick hint line", lst.Items[0].Content.Children[1].Text == u"ID 12")
W = FakeW(lambda w: click(w, u"Cancel"))
use(W)
check("pick cancel", ui.pick(u"Pick", items) is None)
W = FakeW(lambda w: (w.FindName("search").__setattr__("Text", u"zzz"),
                     w.FindName("search").TextChanged.fire(None, None), click(w, u"OK")))
use(W)
check("pick no match", ui.pick(u"Pick", items) is None)

# form: drop-downs and text boxes that drive each other, a live note, the button off while it's wrong
seen = []


def change(v, key):
    seen.append((key, dict(v)))
    up = {"ok": bool(v["name"]), "note": u"Next: " + v["name"] if v["name"] else u"Type a name"}
    if key == "kind":
        up["options"] = {"size": [u"8", u"10"]}
        up["values"] = {"size": u"10", "name": v["kind"] + u"-"}
    return up


FIELDS = [{"key": "kind", "label": u"Kind", "value": u"A", "options": [u"A", u"B"]},
          {"key": "size", "label": u"Size", "value": u"2", "options": [u"1", u"2"]},
          {"key": "name", "label": u"Name", "value": u"", "options": None},
          {"key": "step", "label": u"Step", "value": u"1", "options": None, "beside": True}]


def form_boxes(w):
    return [b for line in w.FindName("fields").Children for b in line.Children if isinstance(b, Box)]


def fill(w):
    kind, size, name_box, step = form_boxes(w)
    check("form starts blocked", buttons(w)[u"Go"].IsEnabled is False and w.FindName("note").Text == u"Type a name"
          and w.FindName("note").Foreground == ut.RED)
    kind.SelectedIndex = 1
    check("form boxes follow", size.Items == [u"8", u"10"] and size.SelectedIndex == 1 and name_box.Text == u"B-",
          (size.Items, size.SelectedIndex, name_box.Text))
    check("form asks once per change", [k for k, v in seen] == ["", "kind"], [k for k, v in seen])
    name_box.Text = u"B-7"
    check("form note", w.FindName("note").Text == u"Next: B-7" and buttons(w)[u"Go"].IsEnabled is True
          and w.FindName("note").Foreground == ut.BLUE)
    step.Text = u"5"
    click(w, u"Go")


W = FakeW(fill)
use(W)
got = ui.form(u"What?", FIELDS, change, button=u"Go", focus="name")
check("form result", got == {"kind": u"B", "size": u"10", "name": u"B-7", "step": u"5"}, (got, ui.errors))
check("form lines", len(W.windows[-1].FindName("fields").Children) == 3)
W = FakeW(esc)
use(W)
check("form Esc", ui.form(u"What?", FIELDS, change) is None)
W = FakeW(lambda w: click(w, u"Go"))
use(W)
check("form can't go while wrong", ui.form(u"What?", FIELDS, change, button=u"Go") is None)
check("form had no errors", ui.errors == [], ui.errors)

# toast: closes itself; warnings stay; a new one replaces the old
W = FakeW()
use(W)
check("toast shown", ui.toast(u"Swapped", u"Nibco", kind="ok") is True)
t1 = W.windows[-1]
check("toast visible", t1.shown == 1 and (t1.Left, t1.Top) != (-30000, -30000), (t1.Left, t1.Top))
check("toast edge", t1.FindName("edge").BorderBrush == ut.GREEN)
timer = ci_ui._live["toast_timer"]
check("toast timer runs", timer.running)
timer.Tick.fire(None, None)
check("toast timer closes", t1.closed)
ui.toast(u"Left open", kind="err")
t2 = W.windows[-1]
check("err toast stays", "toast_timer" not in ci_ui._live or ci_ui._live["toast_timer"] is timer)
ui.toast(u"Next")
check("new toast replaces", t2.closed and ci_ui._live["toast"] is W.windows[-1])
W.windows[-1].MouseLeftButtonUp.fire(None, None)
check("toast click closes", W.windows[-1].closed)

# click bar
W = FakeW()
use(W)
bar = ui.click_bar(u"Click a valve")
check("bar is real", isinstance(bar, ci_ui.ClickBar), ui.errors)
bw = W.windows[-1]
check("bar text", bw.FindName("bar_prompt").Text == u"Click a valve" and bw.FindName("bar_tool").Text == u"Swap Valve")
bar.update(3, u"Nibco T-585")
check("bar count", bw.FindName("bar_count").Text == u"3" and u"Nibco T-585" in bw.FindName("bar_last").Text)


class Ref(object):
    Value = False


ref = Ref()
W.hooks[0](0, 0x21, 0, 0, ref)
check("bar no-activate hook", ref.Value is True)
ref2 = Ref()
W.hooks[0](0, 0x0200, 0, 0, ref2)
check("bar hook leaves other messages", ref2.Value is False)
bw.FindName("bar_done").Click.fire(None, None)
check("bar Done presses Esc", W.esc == 1 and bar.done)
check("Done says it's finishing", bw.FindName("bar_prompt").Text == u"Finishing...")
check("Done sends Esc to Revit's window", W.esc_to is not None)
bar.close()
check("bar close", bw.closed and "bar" not in ci_ui._live)

# work bar: a long job's progress, nothing to click
W = FakeW()
use(W)
bar = ui.work_bar(u"Starting")
bw = W.windows[-1]
check("work bar is real", isinstance(bar, ci_ui.WorkBar), ui.errors)
check("work bar has no Esc or Done", bw.FindName("bar_done").Visibility is W.win.Visibility.Collapsed
      and bw.FindName("bar_esc").Visibility is W.win.Visibility.Collapsed)
bar.step(u"Bending the U", 41.7)
check("work bar text", bw.FindName("bar_prompt").Text == u"Bending the U" and bw.FindName("bar_count").Text == u"41%")
bar.step(u"Done", 130)
check("work bar stops at 100", bw.FindName("bar_count").Text == u"100%")
bar.close()
check("work bar close", bw.closed and "bar" not in ci_ui._live)

# check list (modeless, rows zoom through the external event)
zoom = {}


class FakeEvent(object):
    def Raise(self):
        zoom["raised"] = list(handler.ids)


class Handler(object):
    ids = []


handler = Handler()
real_zoom = ci_ui._zoom_event
ci_ui._zoom_event = lambda: (handler, FakeEvent())
W = FakeW()
use(W)
ok = ui.check_list(u"2 items to check", [{"kind": "err", "badge": "Left open", "title": "Valve to cap screw set",
                                          "detail": "1/8 in apart", "ids": [101, 102]},
                                         {"kind": "warn", "badge": "Not swapped", "title": "ML233E", "ids": [7]}],
                   report=u"C:\\Users\\me\\Documents\\CI Tools Snapshots\\SwapValve 1.txt")
cw = W.windows[-1]
check("check list shown", ok and cw.shown == 1 and not cw.closed, ui.errors)
check("check title", cw.FindName("c_title").Text == u"Swap Valve: Check These")
check("check footer", cw.FindName("c_build").Text == u"build 22.6 \u00b7 report: SwapValve 1.txt",
      cw.FindName("c_build").Text)
check("check chips", [ch.Child.Text for ch in cw.FindName("c_chips").Children] == [u"1 left open", u"1 not swapped"])
rows_ui = cw.FindName("c_rows").Children
check("check rows", len(rows_ui) == 2)
rows_ui[1].MouseLeftButtonUp.fire(None, None)
check("row click zooms", zoom.get("raised") == [7] and rows_ui[1].Background == ut.SELECT
      and rows_ui[0].Background == "#FFFFFF")
zb = [ch for ch in rows_ui[0].Child.Children if getattr(ch, "col", None) == 2][0]
zb.Click.fire(None, None)
check("zoom button", zoom.get("raised") == [101, 102])
click(cw, u"Open report", "c_buttons")
check("open report", W.opened == [u"C:\\Users\\me\\Documents\\CI Tools Snapshots\\SwapValve 1.txt"])
click(cw, u"Close", "c_buttons")
check("check close", cw.closed)
ci_ui._zoom_event = real_zoom

# fallbacks: our window can't open -> the plain pyRevit one, and the error is kept
ff = FakeForms()
real_forms = ci_ui._forms
ci_ui._forms = lambda: ff
use(FakeW(broken=True))
fb = ci_ui.UI("Grooved", build=u"build 3")
check("fallback message", fb.message(u"Select pipes first") == u"OK" and ff.calls[-1][0] == "alert"
      and u"[build 3]" in ff.calls[-1][1])
check("fallback options", fb.message(u"Q", buttons=[u"A", u"B"]) == u"B" and ff.calls[-1][2] == [u"A", u"B"])
check("fallback choice", fb.choice(u"Q", [(u"A", u"h"), (u"B", u"")]) == u"B")
check("fallback pick", fb.pick(u"Pick", [3, 4], label=lambda x: u"n{}".format(x)) == 4
      and FakeForms.SelectFromList.last == [u"n3", u"n4"])
check("fallback text", fb.ask_text(u"Name") == u"typed")
got = fb.form(u"What?", FIELDS, change)
check("fallback form", got == {"kind": u"B", "size": u"10", "name": u"typed", "step": u"typed"}, got)
check("fallback toast", fb.toast(u"Done", u"x") is False and ff.calls[-1] == ("toast", u"Done\nx"))
check("fallback bar", isinstance(fb.click_bar(u"Click"), ci_ui._NoBar))
nobar = fb.work_bar(u"Work")
nobar.step(u"x", 5)
check("fallback work bar", isinstance(nobar, ci_ui._NoBar))
check("errors kept", len(fb.errors) >= 6 and u"XamlParseException" in fb.errors[0], fb.errors)
ci_ui._forms = real_forms

try:
    use(FakeW(lambda w: click(w, u"OK")))
    ui.stop(u"Bye")
    check("stop exits", False)
except SystemExit:
    pass

# ---- fake Win32 desktop: does Done's Esc really reach Revit? ------------------------------------
# Keys go to the FOREGROUND window. 22.6 pressed Esc while our bar could be in front, so click mode
# never ended in Revit (the stand-in above only counted the call). Here the real _Wpf.send_esc runs
# against fake_win32 with the bar in front, and the key must land on Revit's main window.
import fake_win32
REVIT, BAR = 1001, 2002


class FakeApp(object):
    class uiapp(object):
        MainWindowHandle = fake_win32.IntPtr(REVIT)


class RealEscW(FakeW):
    def send_esc(self, hwnd=None):
        self.esc += 1
        self.esc_to = hwnd
        return ci_ui._Wpf.__dict__["send_esc"](self, hwnd)      # the real code, not a stand-in


real_ctypes = sys.modules.get("ctypes")
real_revit = ci_ui._revit
try:
    desk = fake_win32.Desktop({REVIT: "Revit", BAR: "CI Tools bar"}, foreground=BAR)
    sys.modules["ctypes"] = desk.ctypes()
    ci_ui._revit = lambda: FakeApp
    W = RealEscW()
    W.diag = NS("diag", Process=NS("Process", GetCurrentProcess=lambda: NS("p", MainWindowHandle=fake_win32.IntPtr(BAR))))
    use(W)
    bar = ui.click_bar(u"Click a valve")
    W.windows[-1].FindName("bar_done").Click.fire(None, None)
    check("Done: Esc lands on Revit, not on our bar", desk.keys == [(0x1B, REVIT)],
          [(k, desk.name(h)) for k, h in desk.keys])
    check("Done: Revit is in front afterwards", desk.foreground == REVIT, desk.name(desk.foreground))
    bar.close()

    # The 22.6 mistake, replayed: asking the process for "its" window can hand back our own bar.
    desk2 = fake_win32.Desktop({REVIT: "Revit", BAR: "CI Tools bar"}, foreground=BAR)
    sys.modules["ctypes"] = desk2.ctypes()
    ci_ui._revit = lambda: None
    ci_ui._Wpf.__dict__["send_esc"](W, ci_ui._revit_hwnd())
    check("model catches the 22.6 bug (Esc to the bar)", desk2.keys == [(0x1B, BAR)],
          [(k, desk2.name(h)) for k, h in desk2.keys])
finally:
    ci_ui._revit = real_revit
    if real_ctypes is None:
        sys.modules.pop("ctypes", None)
    else:
        sys.modules["ctypes"] = real_ctypes

if fails:
    for f in fails:
        print(u"FAIL " + f)
    print(u"UI FAIL ({} failures)".format(len(fails)))
    sys.exit(1)
print(u"UI PASS")
