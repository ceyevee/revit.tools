# -*- coding: utf-8 -*-
__title__ = "UI Preview"
__persistentengine__ = True     # pyRevit: keep the engine for the toasts, the bar and the Check These window
__doc__ = ("Shows every CI Tools window with sample text (message boxes, choice, list, text box, form, toasts, "
           "the click-mode bar and the Check These list), so you can see them in Revit. "
           "Changes nothing in the model.")

import os
import tempfile
import time
from Autodesk.Revit.UI.Selection import ObjectType
from pyrevit import revit, DB
import ci_ui
from ci_connect import describe, id_value

TITLE = "UI Preview"
uidoc = revit.uidoc
doc = revit.doc
me = ci_ui.UI(TITLE, dev=True)                              # this button's own questions (Dev look)
demo = ci_ui.UI("Swap Valve", build="build 22.6 (preview)")  # sample windows, as a work tool shows them
picked = []                                                  # element ids clicked in the click-mode demo


def messages():
    demo.message(u"4 valves swapped", u"CHWR \u00b7 Nibco T-585-70 Ball Valve\nAll connected, PMI values copied.",
                 kind="ok")
    demo.message(u"3 swapped, 1 needs a look", u"1 connection was left open. It's listed in the Check These "
                 u"window, with a link to zoom to it.", kind="warn", buttons=[u"Open report", u"OK"])
    demo.message(u"Couldn't connect the new valve", u"Revit refused the connect: the ends are 1/8\" apart.",
                 kind="err")
    ci_ui.UI("Grooved").message(u"Select fabrication pipes first", u"Then click Grooved again.")
    me.message(u"Dev tools look like this", u"Orange badge and button. Everything else is the same.", kind="ok")


def questions():
    got = ci_ui.UI("Zoom Selection").choice(u"2 of 7 selected aren't visible here", [
        (u"Zoom to the 5 visible", u"Stay in this view"),
        (u"Open Selection Box view", u"3D view cropped to all 7 selected")])
    valves = [(u"Nibco T-585-70 Ball Valve", u"CHWR (CU Soldered Nibco) \u00b7 Valves"),
              (u"Nibco S-585-70 Ball Valve", u"CHWR (CU Soldered Nibco) \u00b7 Valves"),
              (u"Apollo 77-200 Full Port Ball Valve", u"CHWR (CU Soldered Nibco) \u00b7 Valves"),
              (u"LD-2000 Butterfly Valve", u"CHWR (CU Solder Nibco x BW Weld Bend) \u00b7 Valves"),
              (u"Milwaukee ML233E Butterfly Valve (LUG)", u"CHWR (CU Solder Nibco x BW Weld Bend) \u00b7 Valves"),
              (u"Milwaukee BA-400 Ball Valve (FPT)", u"DCW (CU Soldered Nibco) \u00b7 Valves"),
              (u"Nibco PC-585-70 Ball Valve (Press)", u"CHWR (CU Viega ProPress) \u00b7 Valves"),
              (u"Nibco GD-4765 Butterfly Valve (GRV)", u"CHWR (CS Grooved Victaulic) \u00b7 Valves"),
              (u"Nibco T-480-Y Check Valve", u"CHWR (CS Grooved Victaulic) \u00b7 Valves")]
    item = ci_ui.UI("Weld").pick(u"Pick a valve", valves, u"Type to search (try: nibco ball). Up/Down and "
                                 u"Enter work too.", button=u"Apply", label=lambda v: v[0], hint=lambda v: v[1])
    text = me.ask_text(u"Name this snapshot", u"e.g. before, after threaded", default=u"before", button=u"Save")
    me.message(u"You picked", u"Choice: {}\nList: {}\nText: {}".format(got, item[0] if item else None, text),
               kind="info")


def form():
    def change(v, key):
        ok = bool(v["prefix"].strip()) and v["first"].isdigit()
        up = {"ok": ok, "note": u"Next: {}{}".format(v["prefix"], v["first"]) if ok
              else u"Type a prefix and a whole number."}
        if key == "service":
            up["values"] = {"prefix": v["service"] + u"-"}
        return up
    got = ci_ui.UI("Renumber").form(u"What do you want to number? (sample)", [
        {"key": "service", "label": u"Service", "value": u"DCW", "options": [u"DCW", u"DHW", u"CHWS"]},
        {"key": "prefix", "label": u"Prefix", "value": u"DCW-", "options": None},
        {"key": "first", "label": u"First number", "value": u"01", "options": None},
        {"key": "step", "label": u"Step", "value": u"1", "options": None, "beside": True}], change, focus="prefix")
    me.message(u"The form gave back", u"\n".join(u"{}: {}".format(k, got[k]) for k in sorted(got)) if got
               else u"Nothing: it was cancelled", kind="info")


def toasts():
    demo.toast(u"Swapped", u"Nibco T-585-70 Ball Valve", kind="ok")
    me.message(u"A green toast is at the bottom right of Revit",
               u"It closes itself in 4 seconds. Click OK for one that stays.", kind="info")
    demo.toast(u"Swapped, but a side was left open", u"Nibco T-585-70 Ball Valve\nIt's listed when you finish.",
               kind="err")
    me.message(u"The red toast stays until you click it", u"Problem toasts wait for you; done toasts don't.",
               kind="info")


def click_mode():
    bar = demo.click_bar(u"Click any element")
    count = 0
    try:
        while True:
            try:
                ref = uidoc.Selection.PickObject(ObjectType.Element, u"Click any element  -  Esc or Done when done")
            except Exception:
                break                   # Esc, or Done on the bar
            e = doc.GetElement(ref.ElementId)
            if e is None:
                continue
            count += 1
            picked.append(id_value(e.Id))
            bar.update(count, describe(e))
    finally:
        bar.close()
    me.message(u"Click mode ended after {} click(s)".format(count),
               u"Did the bar show at the top of the view and count your clicks? Did Done end it "
               u"(as well as Esc)? Nothing in the model was changed.", kind="info")


def work_bar():
    bar = me.work_bar(u"Starting a long job")
    try:
        for n in range(1, 6):
            bar.step(u"Step {} of 5 (sample)".format(n), n * 20)
            time.sleep(0.8)
    finally:
        bar.close()


def check_list():
    ids = list(picked[-3:])
    if len(ids) < 2:
        seen = DB.FilteredElementCollector(doc, doc.ActiveView.Id).WhereElementIsNotElementType()
        for e in seen:
            if e.Category is not None and e.get_BoundingBox(doc.ActiveView) is not None:
                ids.append(id_value(e.Id))
            if len(ids) >= 3:
                break
    rows = []
    if ids:
        rows.append({"kind": "err", "badge": u"Left open", "title": u"Valve to 150# cap screw set (sample)",
                     "detail": u"Revit refused the connect: ends 1/8\" apart. Id {}.".format(ids[0]), "ids": [ids[0]]})
    if len(ids) > 1:
        rows.append({"kind": "warn", "badge": u"Not swapped", "title": u"ML233E Butterfly Valve (LUG) (sample)",
                     "detail": u"Its side port is connected. Id {}.".format(ids[1]), "ids": ids[1:]})
    rows.append({"kind": "warn", "badge": u"Not swapped", "title": u"A valve that was deleted (sample)",
                 "detail": u"No Zoom button: it's gone.", "ids": []})
    report = os.path.join(tempfile.gettempdir(), u"CI Tools UI Preview report.txt")
    f = open(report, "w")
    try:
        f.write("CI Tools UI Preview: a sample report file.\n")
    finally:
        f.close()
    demo.check_list(u"{} items to check".format(len(rows)), rows, report=report)
    me.toast(u"The Check These window stays open", u"Click a row to select and zoom; move it anywhere. "
             u"Close it when done.", kind="info")


STEPS = [
    (u"Message boxes", u"Done, needs a look, error, info, and the Dev look", messages),
    (u"Choice, list and text", u"Option buttons, a searchable list, a text box", questions),
    (u"Form", u"Drop-downs and text boxes with a live preview, as in Renumber", form),
    (u"Toasts", u"One that closes itself, one that stays", toasts),
    (u"Click mode", u"The bar at the top of the view; click any elements, Esc or Done ends", click_mode),
    (u"Work bar", u"What a long job shows while Revit is busy, about 4 seconds", work_bar),
    (u"Check These list", u"Rows that select and zoom to elements in this view", check_list),
]
EVERYTHING = u"Everything, in order"

while True:
    choice = me.choice(u"Which windows do you want to see?",
                       [(EVERYTHING, u"About a minute, one after another")] + [(s[0], s[1]) for s in STEPS],
                       kind="ask")
    if choice is None:
        break
    for label, _hint, run in STEPS:
        if choice in (EVERYTHING, label):
            try:
                run()
            except SystemExit:
                raise
            except Exception as ex:
                me.errors.append(u"{}: {}".format(label, ex))
    errors = me.errors + demo.errors
    if errors:
        me.message(u"Some windows fell back to the plain pyRevit look",
                   u"Send me this list:\n" + u"\n".join(errors[:12]), kind="err")
        del me.errors[:]
        del demo.errors[:]
    if choice == u"Check These list" or choice == EVERYTHING:
        break                           # leave the Check These window open to try
