# -*- coding: utf-8 -*-
__title__ = "Inventory"
__doc__ = ("Writes a report of every loaded fabrication service and palette button, what is in your "
           "model (by service and eM_Service Type, with connector types), and a probe of every "
           "button and size condition: each part is placed, read and rolled back, so nothing is "
           "left in the model. Shows a progress bar; Cancel keeps what was probed so far.")

import os
import time
import datetime
from collections import defaultdict
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script

TITLE = "Inventory"
JOINT_PARAM = "eM_Service Type"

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
                button = service.GetButton(g, b)
            except Exception:
                continue
            buttons.append((sname, gname, button))
            flags = []
            if button.IsAHanger:
                flags.append(u"hanger")
            if button.IsExcluded:
                flags.append(u"excluded")
            if button.IsStraight:
                flags.append(u"straight")
            palette_lines.append(u"        {}{}  ({} size conditions)".format(
                button.Name, u" [" + u", ".join(flags) + u"]" if flags else u"", button.ConditionCount))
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

# ---- 3. probe every button and size condition (each one rolled back) ------------------
def probe_targets():
    out = []
    for sname, gname, button in buttons:
        if button.IsAHanger or button.IsExcluded:
            continue
        count = max(1, button.ConditionCount)
        for cond in range(count):
            out.append((sname, gname, button, cond))
    return out


def condition_text(button, cond):
    try:
        if button.ConditionCount < 2:
            return u""
        return u" (condition {}: {})".format(cond, button.GetConditionDescription(cond))
    except Exception:
        return u" (condition {})".format(cond)


def part_line(part):
    bits = []
    for label, getter in ((u"product", lambda: part.ProductLongDescription or part.ProductName),
                          (u"alias", lambda: part.Alias),
                          (u"CID", lambda: part.ItemCustomId),
                          (u"size", lambda: part.Size)):
        try:
            v = getter()
            if v not in (None, u"", ""):
                bits.append(u"{}: {}".format(label, u(v)))
        except Exception:
            pass
    return u"  | ".join(bits)


targets = probe_targets()
add(u"=== 3. BUTTON PROBE (every button and size condition, hangers and excluded skipped) ===")
add(u"{} button/condition combinations".format(len(targets)))
level_id = DB.ElementId.InvalidElementId
try:
    level_id = doc.ActiveView.GenLevel.Id
except Exception:
    try:
        level_id = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))[0].Id
    except Exception:
        pass

summary_types = defaultdict(lambda: defaultdict(int))   # service -> eM_Service Type -> count
summary_conns = defaultdict(lambda: defaultdict(int))   # service -> connector type -> count
probed = failed = 0
cancelled = False
started = time.time()
t = DB.Transaction(doc, "Inventory probe (rolled back)")
t.Start()
try:
    with forms.ProgressBar(title="Inventory probe {value} of {max_value}", cancellable=True) as pb:
        for i, (sname, gname, button, cond) in enumerate(targets):
            if pb.cancelled:
                cancelled = True
                break
            pb.update_progress(i + 1, len(targets))
            head = u"[{} > {} > {}{}]".format(sname, gname, button.Name, condition_text(button, cond))
            st = DB.SubTransaction(doc)
            st.Start()
            try:
                part = DB.FabricationPart.Create(doc, button, cond, level_id)
                conns = get_connectors(part)
                labels = [conn_label(c) for c in conns]
                stype = param_text(part, JOINT_PARAM) or u"(none)"
                add(u"{}  {}: {}  | shape: {}  | {} connectors".format(
                    head, JOINT_PARAM, stype, loc_kind(part), len(conns)))
                add(u"    connector types: {}".format(u" | ".join(labels)))
                info = part_line(part)
                if info:
                    add(u"    {}".format(info))
                add(u"    dimensions: {}".format(u", ".join(dim_names(part))))
                summary_types[sname][stype] += 1
                for lab in labels:
                    summary_conns[sname][lab] += 1
                probed += 1
            except Exception as ex:
                failed += 1
                add(u"{}  could not create: {}".format(head, u(ex).strip().split("\n")[0]))
            finally:
                st.RollBack()
finally:
    t.RollBack()
add(u"{} probed, {} could not be created, {:.0f} s{}".format(
    probed, failed, time.time() - started, u"  (CANCELLED: partial results)" if cancelled else u""))
add(u"")

# ---- 4. summary per service -------------------------------------------------------------
add(u"=== 4. SUMMARY PER SERVICE (from the probe) ===")
for sname in sorted(summary_types.keys()):
    add(u"service '{}'".format(sname))
    add(u"    {}: {}".format(JOINT_PARAM, u", ".join(
        u"{} x{}".format(k, v) for k, v in sorted(summary_types[sname].items()))))
    add(u"    connector types: {}".format(u", ".join(
        u"{} x{}".format(k, v) for k, v in sorted(summary_conns[sname].items(), key=lambda kv: -kv[1]))))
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
