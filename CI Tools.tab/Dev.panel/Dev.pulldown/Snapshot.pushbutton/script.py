# -*- coding: utf-8 -*-
__title__ = "Snapshot"
__doc__ = ("Records the selected parts and the parts connected to them (ids, lengths, connector "
           "positions and connections) to a text file. Run it before and after a manual change "
           "and compare the two files.")

import os
import datetime
from System.Collections.Generic import List
from pyrevit import revit, DB, script
import ci_ui

TITLE = "Snapshot"
JOINT_PARAM = "eM_Service Type"
HOPS = 4            # how many connections out from the selection to include
MAX_ELEMENTS = 60

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()
ui = ci_ui.UI(TITLE, dev=True)


def id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def inch(feet):
    return round(feet * 12.0, 3)


def get_connectors(element):
    cm = None
    try:
        cm = element.ConnectorManager
    except Exception:
        cm = None
    if cm is None:
        try:
            cm = element.MEPModel.ConnectorManager
        except Exception:
            cm = None
    if cm is None:
        return []
    return sorted([c for c in cm.Connectors], key=lambda c: c.Id)


def partners(conn):
    """Connectors physically connected to conn (not logical / system ones)."""
    res = []
    if not conn.IsConnected:
        return res
    for ref in conn.AllRefs:
        try:
            if ref.ConnectorType == DB.ConnectorType.Logical:
                continue
        except Exception:
            pass
        o = ref.Owner
        if o is None or isinstance(o, DB.MEPSystem):
            continue
        if id_value(o.Id) == id_value(conn.Owner.Id):
            continue
        res.append(ref)
    return res


def text(v):
    try:
        return unicode(v)
    except Exception:
        return str(v)


def param_text(el, name):
    try:
        p = el.LookupParameter(name)
        if p is None or not p.HasValue:
            return None
        v = p.AsString()
        return v if v is not None else p.AsValueString()
    except Exception:
        return None


config = None
try:
    config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
except Exception:
    config = None


def connector_label(c):
    """Fabrication connector type name of a connector, if readable."""
    try:
        info = c.GetFabricationConnectorInfo()
        cid = info.BodyConnectorId
        g = config.GetFabricationConnectorGroup(cid)
        n = config.GetFabricationConnectorName(cid)
        return u"{}: {}".format(g, n)
    except Exception:
        return None


def describe(el):
    lines = []
    cat = el.Category.Name if el.Category else "-"
    try:
        nm = el.Name
    except Exception:
        nm = "-"
    lines.append(u"ELEMENT {}  [{}]  {}".format(id_value(el.Id), cat, nm))
    try:
        lines.append(u"  pinned: {}".format(el.Pinned))
    except Exception:
        pass
    lines.append(u"  {}: {}".format(JOINT_PARAM, param_text(el, JOINT_PARAM)))
    try:
        lines.append(u"  service id: {}".format(el.ServiceId))
    except Exception:
        pass
    for label, attr in (("product list entry", "ProductListEntry"),
                        ("centerline length (in)", "CenterlineLength"),
                        ("overall length (in)", "Length")):
        try:
            v = getattr(el, attr)
            if "length" in label:
                v = inch(v)
            lines.append(u"  {}: {}".format(label, v))
        except Exception:
            pass
    try:
        for d in el.GetDimensions():
            try:
                lines.append(u"  dimension '{}': {} in".format(d.Name, inch(el.GetDimensionValue(d))))
            except Exception:
                pass
    except Exception:
        pass
    try:
        lines.append(u"  location: {}".format(
            el.Location.Point if hasattr(el.Location, "Point") else el.Location))
    except Exception:
        pass
    for c in get_connectors(el):
        z = c.CoordinateSystem.BasisZ
        try:
            size = inch(c.Radius * 2.0)
        except Exception:
            size = "?"
        to = []
        for r in partners(c):
            to.append(u"{}.{}".format(id_value(r.Owner.Id), r.Id))
        lines.append(u"  connector {}: ({}, {}, {}) in | dir ({}, {}, {}) | size {} in | type: {} | connected to: {}".format(
            c.Id, inch(c.Origin.X), inch(c.Origin.Y), inch(c.Origin.Z),
            round(z.X, 3), round(z.Y, 3), round(z.Z, 3), size,
            connector_label(c), ", ".join(to) if to else "nothing"))
    return lines


sel = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
sel = [e for e in sel if e is not None]
if not sel:
    ui.stop("Select the parts to record first",
            "For example the valve and its neighbors, then click Snapshot.")

label = ui.ask_text("Name this snapshot", "e.g. before, after threaded", default="before", button="Save")
if not label:
    script.exit()

# the selection plus parts connected to it, a few hops out
seen = {}
order = []
frontier = []
for e in sel:
    if id_value(e.Id) not in seen:
        seen[id_value(e.Id)] = 0
        order.append(e)
        frontier.append(e)
for hop in range(1, HOPS + 1):
    nxt = []
    for e in frontier:
        for c in get_connectors(e):
            for r in partners(c):
                o = r.Owner
                if id_value(o.Id) not in seen and len(order) < MAX_ELEMENTS:
                    seen[id_value(o.Id)] = hop
                    order.append(o)
                    nxt.append(o)
    frontier = nxt

lines = []
lines.append(u"SNAPSHOT '{}'  {}".format(label, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
lines.append(u"Revit {}  | model: {}".format(doc.Application.VersionNumber, doc.Title))
lines.append(u"Selected ids: {}".format(", ".join([str(id_value(e.Id)) for e in sel])))
lines.append(u"")
for e in order:
    lines.append(u"(hops from selection: {})".format(seen[id_value(e.Id)]))
    lines.extend(describe(e))
    lines.append(u"")

folder = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots")
if not os.path.isdir(folder):
    os.makedirs(folder)
safe = "".join([ch for ch in label if ch.isalnum() or ch in " -_"]).strip() or "snapshot"
path = os.path.join(folder, "{} {}.txt".format(datetime.datetime.now().strftime("%Y%m%d %H%M%S"), safe))

data = u"\r\n".join(lines)
f = open(path, "wb")
try:
    f.write(data.encode("utf-8"))
finally:
    f.close()

output.print_md("### Snapshot saved")
output.print_md("`{}`".format(path))
output.print_md("{} parts recorded.".format(len(order)))
if ui.message("Saved {} parts".format(len(order)), "{}\n\nSend me the before and after files.".format(path),
              kind="ok", buttons=["Open folder", "OK"]) == "Open folder":
    ui.open_path(os.path.dirname(path))
