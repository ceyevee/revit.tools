# -*- coding: utf-8 -*-
__title__ = "Place\nValve"
__doc__ = ("Select the OLD valve, then click. Asks you to click the side to attach to, and which valve "
           "(from any loaded fabrication service) to place. Deletes the old valve and the "
           "joints around it, places the new valve on the chosen side's neighbor and "
           "connects it. The other side is left open for you to reconnect.")

from System.Collections.Generic import List
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, DB, forms, script

# ---- Settings ---------------------------------------------------------------
TITLE = "Place Valve"
JOINT_PARAM = "eM_Service Type"   # parameter that marks an element as a joint
JOINT_VALUES = ["Joint", "Coupling"]   # values of that parameter that count as joints
MAX_JOINT_CHAIN = 5               # safety limit: joints passed through in a row
SIZE_TOL_FT = 0.002               # diameters closer than this (feet) count as the same size
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def is_joint(element):
    """True if the element's JOINT_PARAM is one of JOINT_VALUES (case-insensitive)."""
    try:
        p = element.LookupParameter(JOINT_PARAM)
        if p is None or not p.HasValue:
            return False
        val = p.AsString()
        if val is None:
            val = p.AsValueString()
        return val is not None and val.strip().lower() in [v.lower() for v in JOINT_VALUES]
    except Exception:
        return False


def get_connectors(element):
    """All connectors of an element, or [] if it has none."""
    cm = None
    try:
        cm = element.ConnectorManager
    except Exception:
        cm = None
    if cm is None:
        try:
            mep = element.MEPModel
            if mep is not None:
                cm = mep.ConnectorManager
        except Exception:
            cm = None
    if cm is None:
        return []
    return sorted([c for c in cm.Connectors], key=lambda c: c.Id)


def diameter(conn):
    """Connector diameter in feet (0 if it can't be read)."""
    try:
        return conn.Radius * 2.0
    except Exception:
        try:
            return conn.Width
        except Exception:
            return 0.0


def inches(feet):
    return round(feet * 12.0, 3)


def describe(element):
    cat = element.Category.Name if element.Category else "element"
    name = ""
    try:
        name = element.Name
    except Exception:
        pass
    return "{} {}".format(cat, name).strip()


def far_side(vconn):
    """Follow a valve connector outward through joints.
    Returns (neighbor, neighbor_connector, joints_on_the_way) or None."""
    joints = []
    cur = vconn
    for _ in range(MAX_JOINT_CHAIN + 1):
        nxt = None
        for ref in cur.AllRefs:
            try:
                if ref.ConnectorType == DB.ConnectorType.Logical:
                    continue
            except Exception:
                pass
            owner = ref.Owner
            if owner is None or isinstance(owner, DB.MEPSystem):
                continue
            if id_value(owner.Id) == id_value(cur.Owner.Id):
                continue
            nxt = ref
            break
        if nxt is None:
            return None
        owner = nxt.Owner
        if not is_joint(owner):
            return owner, nxt, joints
        joints.append(owner)
        others = [c for c in get_connectors(owner) if c.Id != nxt.Id and c.IsConnected]
        if not others:
            return None
        cur = others[0]
    return None


def pick_condition(button, dia_ft):
    """Index of the button condition whose size range contains dia_ft (feet, then inches)."""
    unrestricted = None
    try:
        count = button.ConditionCount
    except Exception:
        return 0
    for i in range(count):
        try:
            if button.IsUnrestrictedCondition(i) and unrestricted is None:
                unrestricted = i
        except Exception:
            pass
        try:
            lo = button.GetConditionLowerValue(i)
            hi = button.GetConditionUpperValue(i)
        except Exception:
            continue
        for d in (dia_ft, dia_ft * 12.0):
            if lo - 1e-6 <= d < hi + 1e-6:
                return i
    return unrestricted if unrestricted is not None else 0


def fit_size(part, conn_id, target_dia):
    """If the part's connector isn't the target size, try its product-list entries.
    Returns True if the size matches afterwards."""
    def current():
        for c in get_connectors(part):
            if c.Id == conn_id:
                return diameter(c)
        return 0.0

    if abs(current() - target_dia) <= SIZE_TOL_FT:
        return True
    try:
        if not part.IsProductList():
            return False
        original = part.ProductListEntry
        for i in range(part.GetProductListEntryCount()):
            try:
                part.ProductListEntry = i
                doc.Regenerate()
            except Exception:
                continue
            if abs(current() - target_dia) <= SIZE_TOL_FT:
                return True
        part.ProductListEntry = original
        doc.Regenerate()
    except Exception:
        pass
    return False


# ---- 1. The old valve -------------------------------------------------------
sel_ids = list(uidoc.Selection.GetElementIds())
if len(sel_ids) != 1:
    forms.alert("Select ONE valve (the one you're replacing) first.", title=TITLE, exitscript=True)

old = doc.GetElement(sel_ids[0])
old_conns = get_connectors(old)
if len(old_conns) != 2:
    forms.alert("The selected element has {} connectors. This tool needs a two-ended "
                "valve.".format(len(old_conns)), title=TITLE, exitscript=True)

sides = []   # (label, neighbor, neighbor_conn, joints)
for i, vc in enumerate(old_conns):
    found = far_side(vc) if vc.IsConnected else None
    if found is None:
        continue
    neighbor, nconn, joints = found
    label = "Side {}: {} ({} in){}".format(
        i + 1, describe(neighbor), inches(diameter(nconn)),
        "" if neighbor.Pinned else "  [NOT PINNED]")
    sides.append((label, neighbor, nconn, joints, vc))

if not sides:
    forms.alert("The valve has nothing connected on either side, so there is nothing to "
                "attach the new valve to.", title=TITLE, exitscript=True)

# ---- 2. Which side to attach to ---------------------------------------------
class SideFilter(ISelectionFilter):
    """Only lets you click the old valve, its joints, or the elements next to them."""
    def __init__(self, allowed):
        self.allowed = allowed

    def AllowElement(self, e):
        return id_value(e.Id) in self.allowed

    def AllowReference(self, r, p):
        return False


def side_for_click(element, point):
    """Which side did the click belong to? Returns an entry of `sides` or None."""
    eid = id_value(element.Id)
    for s in sides:
        _, nb, _, joints, _ = s
        if eid == id_value(nb.Id) or any(eid == id_value(j.Id) for j in joints):
            return s
    if eid == id_value(old.Id):
        best, best_d = None, None
        for s in sides:
            d = s[4].Origin.DistanceTo(point)
            if best is None or d < best_d:
                best, best_d = s, d
        return best
    return None


if len(sides) == 1:
    chosen = sides[0]
else:
    allowed = set([id_value(old.Id)])
    for s in sides:
        allowed.add(id_value(s[1].Id))
        for j in s[3]:
            allowed.add(id_value(j.Id))

    chosen = None
    while chosen is None:
        try:
            ref = uidoc.Selection.PickObject(
                ObjectType.Element, SideFilter(allowed),
                "Click the old valve near the end you want to attach to, "
                "or click the pipe/fitting/joint on that side")
        except OperationCanceledException:
            script.exit()
        chosen = side_for_click(doc.GetElement(ref.ElementId), ref.GlobalPoint)

_, neighbor, nconn, _, _ = chosen
if not neighbor.Pinned:
    if not forms.alert("The element you're attaching to is not pinned, and replacing the "
                       "valve could delete it.\n\nContinue anyway?",
                       title=TITLE, yes=True, no=True):
        script.exit()

neighbor_id = neighbor.Id
neighbor_conn_id = nconn.Id
target_dia = diameter(nconn)

# ---- 3. Which new valve (any loaded service) --------------------------------
config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
if config is None:
    forms.alert("No fabrication configuration is loaded in this model.", title=TITLE, exitscript=True)

grouped = {}      # service name -> [labels]
lookup = {}       # label -> button
for service in config.GetAllLoadedServices():
    sname = service.Name
    try:
        palette_count = service.PaletteCount          # Revit 2021+
        get_palette_name = service.GetPaletteName
    except AttributeError:
        palette_count = service.GroupCount            # older Revit versions
        get_palette_name = service.GetGroupName
    for g in range(palette_count):
        gname = get_palette_name(g)
        for b in range(service.GetButtonCount(g)):
            try:
                button = service.GetButton(g, b)
                if button.IsAHanger or button.IsStraight:
                    continue
            except Exception:
                continue
            label = "{} | {} > {}".format(sname, gname, button.Name)
            if label in lookup:
                continue
            lookup[label] = button
            grouped.setdefault(sname, []).append(label)

if not lookup:
    forms.alert("No fabrication service buttons are loaded.", title=TITLE, exitscript=True)

for k in grouped:
    grouped[k].sort()

# Default service: the one the selected (old) valve is in (match its ServiceId).
default_service = None
try:
    valve_service_id = old.ServiceId
    for service in config.GetAllLoadedServices():
        if service.ServiceId == valve_service_id and service.Name in grouped:
            default_service = service.Name
            break
except Exception:
    default_service = None
if default_service is None:
    try:
        forms.toast("Couldn't read the selected valve's service - showing all services.",
                    title=TITLE)
    except Exception:
        pass

OTHER = u"<< Choose a different service >>"
picked_label = None
if default_service is not None:
    picked_label = forms.SelectFromList.show(
        [OTHER] + grouped[default_service],
        title="Place Valve - {}".format(default_service),
        button_name="Place", multiselect=False)
    if not picked_label:
        script.exit()
    if picked_label == OTHER:
        picked_label = None

if picked_label is None:
    picked_label = forms.SelectFromList.show(
        grouped, title="Place Valve - choose the new valve",
        group_selector_title="Service", button_name="Place", multiselect=False)
    if not picked_label:
        script.exit()


button = lookup[picked_label]
condition = pick_condition(button, target_dia)

# ---- 4. Do it, in one undo step ---------------------------------------------
all_joint_ids = []
for _, _, _, joints, _ in sides:
    for j in joints:
        all_joint_ids.append(j.Id)

level_id = DB.ElementId.InvalidElementId
try:
    level_id = old.LevelId
except Exception:
    pass
if level_id is None or level_id == DB.ElementId.InvalidElementId:
    try:
        level_id = doc.ActiveView.GenLevel.Id
    except Exception:
        pass

notes = []
new_part = None

try:
    with revit.Transaction(TITLE):
        # delete the old valve and the joints around it (the neighbors stay)
        to_delete = List[DB.ElementId]()
        to_delete.Add(old.Id)
        for jid in all_joint_ids:
            to_delete.Add(jid)
        doc.Delete(to_delete)

        # place the new valve
        new_part = DB.FabricationPart.Create(doc, button, condition, level_id)
        new_conns = get_connectors(new_part)
        if not new_conns:
            raise Exception("The new valve has no connectors.")
        mover = new_conns[0]

        # match the size of what we're attaching to
        if not fit_size(new_part, mover.Id, target_dia):
            notes.append("Size: couldn't match the {} in neighbor automatically "
                         "(new valve connector is {} in).".format(
                             inches(target_dia),
                             inches(diameter(get_connectors(new_part)[0]))))
        new_conns = get_connectors(new_part)
        mover = new_conns[0]

        # re-fetch the neighbor's now-free connector
        nb = doc.GetElement(neighbor_id)
        fixed = [c for c in get_connectors(nb) if c.Id == neighbor_conn_id]
        if not fixed:
            raise Exception("Couldn't find the neighbor's connector after deleting the valve.")
        fixed = fixed[0]

        # align the new valve to it
        aligned = False
        try:
            just = None
            for nm in ("Middle", "Center"):
                if hasattr(DB.FabricationPartJustification, nm):
                    just = getattr(DB.FabricationPartJustification, nm)
                    break
            if just is not None:
                aligned = DB.FabricationPart.AlignPartByConnectorToConnector(
                    doc, mover, fixed, 0.0, 0.0, just)
        except Exception:
            aligned = False
        if not aligned:
            aligned = DB.FabricationPart.AlignPartByConnectors(doc, mover, fixed, 0.0)
        if not aligned:
            raise Exception("Revit couldn't align the new valve to the neighbor.")

        # connect (adds a joint if the content needs one)
        connected = False
        try:
            connected = DB.FabricationPart.ConnectAndCouple(doc, mover, fixed)
        except Exception:
            connected = False
        if not connected:
            try:
                mover.ConnectTo(fixed)
                connected = True
            except Exception:
                connected = False
        if not connected:
            notes.append("Placed and aligned, but couldn't connect - connect it by hand.")
except Exception as ex:
    forms.alert("Nothing was changed.\n\nRevit reported:\n{}".format(str(ex).strip().split("\n")[0]),
                title=TITLE, exitscript=True)

# ---- 5. Leave the new valve selected and report ------------------------------
try:
    uidoc.Selection.SetElementIds(List[DB.ElementId]([new_part.Id]))
except Exception:
    pass

msg = "Placed: {}\nRemoved the old valve and {} joint(s).".format(
    picked_label.split(" | ")[-1], len(all_joint_ids))
msg += "\nThe other side is open - reconnect it and adjust the orientation."
if notes:
    msg += "\n\n" + "\n".join(notes)
forms.alert(msg, title=TITLE)
