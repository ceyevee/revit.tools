# -*- coding: utf-8 -*-
__title__ = "Inventory"
__doc__ = ("Writes a report of every loaded fabrication service, what is in your model (by service "
           "and eM_Service Type, with connector types), and optionally a probe of palette buttons "
           "that match words you type (nothing is left in the model).")

import os
import datetime
from collections import defaultdict
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script

TITLE = "Inventory"
JOINT_PARAM = "eM_Service Type"
MAX_PROBE = 200

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()


def id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def u(v):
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


config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    forms.alert("No fabrication configuration is loaded in this model.", title=TITLE, exitscript=True)


def conn_label(c):
    try:
        info = c.GetFabricationConnectorInfo()
        cid = info.BodyConnectorId
        return u"{}: {}".format(config.GetFabricationConnectorGroup(cid),
                                config.GetFabricationConnectorName(cid))
    except Exception:
        return u"?"


def loc_kind(part):
    try:
        loc = part.Location
        if isinstance(loc, DB.LocationCurve):
            return "line (straight)"
        return "point"
    except Exception:
        return "?"


def dim_names(part):
    try:
        return [u(d.Name) for d in part.GetDimensions()]
    except Exception:
        return []


keywords = forms.ask_for_string(
    default="",
    prompt="Leave blank and click OK for a read-only inventory (recommended).\n"
           "Optional: words to probe palette buttons (e.g. valve, coupling, flange).\n"
           "A probe places sample parts and rolls them back, so nothing is kept.",
    title=TITLE)
if keywords is None:
    script.exit()
words = [w.strip().lower() for w in keywords.split(",") if w.strip()]

lines = []
add = lines.append
add(u"SERVICE INVENTORY  {}".format(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
add(u"Revit {}  | model: {}".format(doc.Application.VersionNumber, doc.Title))
add(u"")

# ---- 1. services, palettes, buttons ------------------------------------------------
service_names = {}
buttons = []   # (service name, palette name, button)
add(u"=== 1. LOADED SERVICES ===")
for service in config.GetAllLoadedServices():
    sname = service.Name
    service_names[service.ServiceId] = sname
    try:
        pcount = service.PaletteCount
        pname = service.GetPaletteName
    except AttributeError:
        pcount = service.GroupCount
        pname = service.GetGroupName
    total = 0
    palette_lines = []
    for g in range(pcount):
        gname = pname(g)
        n = service.GetButtonCount(g)
        total += n
        palette_lines.append(u"    palette '{}': {} buttons".format(gname, n))
        for b in range(n):
            try:
                buttons.append((sname, gname, service.GetButton(g, b)))
            except Exception:
                pass
    add(u"service '{}' (id {}): {} palettes, {} buttons".format(sname, service.ServiceId, pcount, total))
    lines.extend(palette_lines)
add(u"")

# ---- 2. what is in the model ----------------------------------------------------------
add(u"=== 2. FABRICATION PARTS IN THE MODEL (by service and eM_Service Type) ===")
parts = list(DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart))
add(u"{} fabrication parts".format(len(parts)))
counts = defaultdict(int)
conn_sets = defaultdict(lambda: defaultdict(int))
kinds = {}
for p in parts:
    try:
        sname = service_names.get(p.ServiceId, u"service id {}".format(p.ServiceId))
    except Exception:
        sname = u"?"
    st = param_text(p, JOINT_PARAM) or u"(none)"
    key = (sname, st)
    counts[key] += 1
    labels = u" | ".join([conn_label(c) for c in get_connectors(p)])
    conn_sets[key][labels] += 1
    if key not in kinds:
        kinds[key] = (loc_kind(p), dim_names(p))
for key in sorted(counts.keys()):
    sname, st = key
    kind, dims = kinds[key]
    add(u"service '{}'  |  {}: {}  |  {} parts  |  shape: {}".format(sname, JOINT_PARAM, st, counts[key], kind))
    add(u"    dimensions: {}".format(u", ".join(dims)))
    top = sorted(conn_sets[key].items(), key=lambda kv: -kv[1])[:8]
    for labels, n in top:
        add(u"    {} x  connectors: {}".format(n, labels))
add(u"")

# ---- 3. probe buttons (created and rolled back) ----------------------------------------
if words:
    add(u"=== 3. BUTTON PROBE (words: {}) ===".format(", ".join(words)))
    chosen = [b for b in buttons
              if any(w in (b[1] + u" " + b[2].Name).lower() for w in words)
              and not b[2].IsAHanger]
    add(u"{} matching buttons{}".format(len(chosen),
                                         "" if len(chosen) <= MAX_PROBE else
                                         " (probing the first {})".format(MAX_PROBE)))
    chosen = chosen[:MAX_PROBE]
    level_id = DB.ElementId.InvalidElementId
    try:
        level_id = doc.ActiveView.GenLevel.Id
    except Exception:
        try:
            lv = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))[0]
            level_id = lv.Id
        except Exception:
            pass
    t = DB.Transaction(doc, "Inventory probe (rolled back)")
    t.Start()
    try:
        for sname, gname, button in chosen:
            try:
                cond = 0
                part = DB.FabricationPart.Create(doc, button, cond, level_id)
                conns = get_connectors(part)
                add(u"[{} > {} > {}]  {}: {}  | shape: {}  | {} connectors".format(
                    sname, gname, button.Name, JOINT_PARAM, param_text(part, JOINT_PARAM),
                    loc_kind(part), len(conns)))
                add(u"    connector types: {}".format(u" | ".join([conn_label(c) for c in conns])))
                add(u"    dimensions: {}".format(u", ".join(dim_names(part))))
            except Exception as ex:
                add(u"[{} > {} > {}]  could not create: {}".format(
                    sname, gname, button.Name, u(ex).strip().split("\n")[0]))
    finally:
        t.RollBack()
    add(u"")

folder = os.path.join(os.path.expanduser("~"), "Documents", "CI Tools Snapshots")
if not os.path.isdir(folder):
    os.makedirs(folder)
path = os.path.join(folder, "{} Inventory.txt".format(datetime.datetime.now().strftime("%Y%m%d %H%M%S")))
data = u"\r\n".join(lines)
f = open(path, "wb")
try:
    f.write(data.encode("utf-8"))
finally:
    f.close()

output.print_md("### Inventory saved")
output.print_md("`{}`".format(path))
forms.alert("Saved the inventory to:\n{}\n\nSend me the file.".format(path), title=TITLE)
