# -*- coding: utf-8 -*-
__title__ = "Inventory"
__doc__ = ("Writes a report (.txt and .json) of every loaded fabrication service and palette button, "
           "what is in your model, and a probe of every button except hangers: each part is placed, "
           "read and rolled back, so nothing is left in the model. Shows a progress bar; Cancel keeps "
           "what was probed so far.")

import os
import json
import time
import datetime
from collections import defaultdict
from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script
import ci_ui

TITLE = "Inventory"
JOINT_PARAM = "eM_Service Type"

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()
ui = ci_ui.UI(TITLE, dev=True)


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
    ui.stop("No fabrication configuration is loaded in this model", kind="err")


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
services_json = []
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
            if button.IsStraight:
                flags.append(u"straight")
            palette_lines.append(u"        {}{}  ({} size conditions)".format(
                button.Name, u" [" + u", ".join(flags) + u"]" if flags else u"", button.ConditionCount))
    abbr = sysname = u""
    try:
        abbr = service.Abbreviation or u""
        sysname = service.FabricationSystemName or u""
    except Exception:
        pass
    add(u"service '{}' (id {}, abbreviation '{}', system '{}'): {} palettes, {} buttons".format(
        sname, service.ServiceId, abbr, sysname, pcount, total))
    services_json.append({"name": sname, "id": service.ServiceId, "abbreviation": abbr,
                          "system": sysname, "palettes": [pname(g) for g in range(pcount)]})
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

# ---- 3. probe every button (size condition 0; hangers and excluded skipped) --------------
def safe(getter, default=None):
    try:
        v = getter()
        return default if v is None else v
    except Exception:
        return default


def config_name(fn, value):
    """Name lookup on the fabrication config, e.g. config.GetMaterialName(part.Material)."""
    try:
        return u(fn(value))
    except Exception:
        return None


def ancillaries(part):
    out = []
    for a in safe(lambda: list(part.GetPartAncillaryUsage()), []):
        aid = safe(lambda: a.AncillaryId)
        out.append({"name": config_name(config.GetAncillaryName, aid) if aid is not None else None,
                    "type": u(safe(lambda: a.Type, u"")),
                    "usage": u(safe(lambda: a.UsageType, u"")),
                    "quantity": safe(lambda: a.Quantity),
                    "product_code": safe(lambda: a.ProductCode)})
    return out


def product_list(part):
    if not safe(lambda: part.IsProductList, False):
        return []
    n = safe(lambda: part.GetProductListEntryCount(), 0)
    return [u(safe(lambda i=i: part.GetProductListEntryName(i), u"?")) for i in range(n)]


def read_part(part):
    conns = get_connectors(part)
    return {
        "em_service_type": param_text(part, JOINT_PARAM),
        "service_type": config_name(config.GetServiceTypeName, safe(lambda: part.ServiceType)),
        "shape": loc_kind(part),
        "connectors": [conn_label(c) for c in conns],
        "product_name": u(safe(lambda: part.ProductName, u"")),
        "product_description": u(safe(lambda: part.ProductLongDescription, u"")),
        "alias": u(safe(lambda: part.Alias, u"")),
        "cid": safe(lambda: part.ItemCustomId),
        "size": u(safe(lambda: part.Size, u"")),
        "material": config_name(config.GetMaterialName, safe(lambda: part.Material)),
        "specification": config_name(config.GetSpecificationName, safe(lambda: part.Specification)),
        "insulation_specification": config_name(config.GetInsulationSpecificationName,
                                                safe(lambda: part.InsulationSpecification)),
        "ancillaries": ancillaries(part),
        "product_list_sizes": product_list(part),
        "dimensions": dim_names(part),
    }


# IsExcluded is not used to filter: on Chris's config it is True for every button, even ones he uses.
targets = [b for b in buttons if not b[2].IsAHanger]
add(u"=== 3. BUTTON PROBE (every button except hangers, first size condition) ===")
add(u"{} buttons to probe".format(len(targets)))
level_id = DB.ElementId.InvalidElementId
try:
    level_id = doc.ActiveView.GenLevel.Id
except Exception:
    try:
        level_id = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))[0].Id
    except Exception:
        pass

probes_json = []
summary_types = defaultdict(lambda: defaultdict(int))   # service -> eM_Service Type -> count
summary_conns = defaultdict(lambda: defaultdict(int))   # service -> connector type -> count
probed = failed = 0
cancelled = False
started = time.time()
t = DB.Transaction(doc, "Inventory probe (rolled back)")
t.Start()
try:
    with forms.ProgressBar(title="Inventory probe {value} of {max_value}", cancellable=True) as pb:
        for i, (sname, gname, button) in enumerate(targets):
            if pb.cancelled:
                cancelled = True
                break
            pb.update_progress(i + 1, len(targets))
            rec = {"service": sname, "palette": gname, "button": button.Name}
            st = DB.SubTransaction(doc)
            st.Start()
            try:
                part = DB.FabricationPart.Create(doc, button, 0, level_id)
                rec.update(read_part(part))
                probed += 1
            except Exception as ex:
                rec["error"] = u(ex).strip().split("\n")[0]
                failed += 1
            finally:
                st.RollBack()
            probes_json.append(rec)
finally:
    t.RollBack()

for rec in probes_json:
    head = u"[{} > {} > {}]".format(rec["service"], rec["palette"], rec["button"])
    if "error" in rec:
        add(u"{}  could not create: {}".format(head, rec["error"]))
        continue
    stype = rec["em_service_type"] or u"(none)"
    add(u"{}  {}: {}  | service type: {}  | shape: {}  | {} connectors".format(
        head, JOINT_PARAM, stype, rec["service_type"], rec["shape"], len(rec["connectors"])))
    add(u"    connector types: {}".format(u" | ".join(rec["connectors"])))
    add(u"    product: {}  | alias: {}  | CID: {}  | size: {}".format(
        rec["product_description"] or rec["product_name"], rec["alias"], rec["cid"], rec["size"]))
    add(u"    material: {}  | specification: {}  | insulation spec: {}".format(
        rec["material"], rec["specification"], rec["insulation_specification"]))
    if rec["ancillaries"]:
        add(u"    ancillaries: {}".format(u", ".join(
            u"{} x{}".format(a["name"], a["quantity"]) for a in rec["ancillaries"])))
    if rec["product_list_sizes"]:
        add(u"    product list sizes ({}): {}".format(
            len(rec["product_list_sizes"]), u", ".join(rec["product_list_sizes"])))
    add(u"    dimensions: {}".format(u", ".join(rec["dimensions"])))
    summary_types[rec["service"]][stype] += 1
    for lab in rec["connectors"]:
        summary_conns[rec["service"]][lab] += 1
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

json_path = path[:-4] + ".json"
f = open(json_path, "wb")
try:
    f.write(json.dumps({"revit": doc.Application.VersionNumber, "model": doc.Title,
                        "cancelled": cancelled, "services": services_json, "probes": probes_json},
                       indent=1, ensure_ascii=False).encode("utf-8"))
finally:
    f.close()

output.print_md("### Inventory saved")
output.print_md("`{}`".format(path))
output.print_md("`{}`".format(json_path))
if ui.message("Inventory saved", "{}\n{}\n\nSend me both files.".format(path, json_path),
              kind="ok", buttons=["Open folder", "OK"]) == "Open folder":
    ui.open_path(os.path.dirname(path))
