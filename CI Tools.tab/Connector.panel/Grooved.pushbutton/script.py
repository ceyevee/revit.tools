# -*- coding: utf-8 -*-
__title__ = "Grooved"
__doc__ = ("Select one or more fabrication pipes first. Changes each pipe's free end "
           "to the connector named in TARGET_NAME. Pipes with both ends free or both "
           "ends connected are skipped and left selected.")

__persistentengine__ = True     # pyRevit: keep the engine for the toast and the "Check these" window

from System.Collections.Generic import List
from pyrevit import revit, DB, script
import ci_ui
from ci_connect import describe

# ---- Settings ---------------------------------------------------------------
# Exact connector name as shown in the Edit Part > Connectors dropdown.
# For another connector type, copy this file and change only these two lines.
TARGET_NAME = "Grooved Ends: Grooved End"
TITLE = "Change Connector to Grooved End"
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
output = script.get_output()
ui = ci_ui.UI(__title__)


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def norm(text):
    """Lowercase and collapse whitespace so small spacing differences don't matter."""
    return " ".join(str(text).split()).lower()


def labels_for(config, connector_id):
    """Possible display names for a fabrication connector id: 'Group: Name' and 'Name'."""
    name = None
    group = None
    try:
        name = config.GetFabricationConnectorName(connector_id)
    except Exception:
        pass
    try:
        group = config.GetFabricationConnectorGroup(connector_id)
    except Exception:
        pass
    labels = []
    if group and name:
        labels.append("{}: {}".format(group, name))
    if name:
        labels.append(name)
    return labels


def display_label(config, connector_id):
    labels = labels_for(config, connector_id)
    return labels[0] if labels else "Connector ID {}".format(connector_id)


def fab_info(conn):
    """Fabrication connector info for a connector (fresh object each call)."""
    try:
        return conn.GetFabricationConnectorInfo()
    except Exception:
        pass
    try:
        return conn.GetMEPConnectorInfo()
    except Exception:
        return None


# ---- Selection --------------------------------------------------------------
sel_ids = list(uidoc.Selection.GetElementIds())
if not sel_ids:
    ui.stop("Select fabrication pipes first", "Then click {} again.".format(__title__))

elements = [doc.GetElement(i) for i in sel_ids]
elements = [e for e in elements if e is not None]

# ---- Find the target connector in the fabrication configuration -------------
config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
all_ids = list(config.GetAllFabricationConnectorDefinitions(
    DB.ConnectorDomainType.Undefined, DB.ConnectorProfileType.Invalid))

matches = [cid for cid in all_ids
           if any(norm(lab) == norm(TARGET_NAME) for lab in labels_for(config, cid))]

if not matches:
    group = TARGET_NAME.split(":")[0].strip()
    output.print_md("### Connectors in group '{}'".format(group))
    shown = 0
    for cid in all_ids:
        labs = labels_for(config, cid)
        if labs and norm(labs[0]).startswith(norm(group)):
            output.print_md("- ID {}: {}".format(cid, " | ".join(labs)))
            shown += 1
    if not shown:
        output.print_md("(no connector group starting with '{}' was found)".format(group))
    ui.stop("Couldn't find '{}' in the fabrication configuration".format(TARGET_NAME),
            "Nearby connector names are printed in the output window. "
            "Check the name in the script settings.", kind="err")

if len(matches) == 1:
    target_id = matches[0]
else:
    picked = ui.pick("Pick the end to use", sorted(matches, key=lambda cid: display_label(config, cid)),
                     "{} match '{}' in the config. It applies to all {} selected.".format(
                         len(matches), TARGET_NAME, len(elements)),
                     button="Apply to all", label=lambda cid: display_label(config, cid),
                     hint=lambda cid: "ID {}".format(cid))
    if picked is None:
        script.exit()
    target_id = picked

target_label = display_label(config, target_id)

# ---- Sort every selected element into: to change / skipped ------------------
to_change = []   # (element, connector, 1-based end number)
skipped = []     # (element, reason)
already = []     # elements that already have the target on the free end

for e in elements:
    if not isinstance(e, DB.FabricationPart):
        skipped.append((e, "not a fabrication part"))
        continue

    conns = sorted([c for c in e.ConnectorManager.Connectors], key=lambda c: c.Id)
    if len(conns) != 2:
        skipped.append((e, "not a two-ended part ({} connectors)".format(len(conns))))
        continue

    free = [(i, c) for i, c in enumerate(conns) if not c.IsConnected]
    if len(free) == 2:
        skipped.append((e, "both ends free - connect one side first"))
        continue
    if len(free) == 0:
        skipped.append((e, "both ends connected - disconnect one side first"))
        continue

    idx, conn = free[0]
    info = fab_info(conn)
    if info is None or not hasattr(info, "BodyConnectorId"):
        skipped.append((e, "couldn't read the connector info"))
        continue
    if info.BodyConnectorId == target_id:
        already.append(e)
        continue
    to_change.append((e, conn, idx + 1))

# ---- Apply everything in ONE transaction (one undo step) --------------------
changed = []
failed = []     # (element, reason)

if to_change:
    with revit.Transaction(TITLE):
        for e, conn, number in to_change:
            try:
                info = fab_info(conn)
                try:
                    info.IsBodyConnectorLocked = False   # setting the ID re-locks it
                except Exception:
                    pass
                info.BodyConnectorId = target_id
                if fab_info(conn).BodyConnectorId != target_id:
                    failed.append((e, "change did not take effect"))
                else:
                    changed.append(e)
            except Exception as ex:
                failed.append((e, "Revit refused: {}".format(str(ex).strip().split("\n")[0])))

# ---- Report -----------------------------------------------------------------
problems = skipped + failed

# Leave the pipes that need attention selected.
if problems:
    uidoc.Selection.SetElementIds(List[DB.ElementId]([e.Id for e, _ in problems]))

head = "{} changed to {}".format(len(changed), target_label)
more = "{} already set.".format(len(already)) if already else ""
if not problems:
    ui.toast(head, more, kind="ok")
else:
    rows = [{"kind": "warn", "badge": "Skipped", "title": describe(e),
             "detail": "{} Id {}.".format(reason[0].upper() + reason[1:], id_value(e.Id)), "ids": [id_value(e.Id)]}
            for e, reason in skipped]
    rows += [{"kind": "err", "badge": "Failed", "title": describe(e),
              "detail": "{} Id {}.".format(reason, id_value(e.Id)), "ids": [id_value(e.Id)]}
             for e, reason in failed]
    ui.check_list("{}, {} need a look".format(head, len(problems)), rows,
                  sub=(more + " " if more else "") + "They are selected now. Click a row to zoom to one.")
