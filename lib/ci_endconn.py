# -*- coding: utf-8 -*-
"""Change the free end connector of selected fabrication pipes (the Connector panel buttons).

Each button (Grooved, Weld, ...) is a few lines that call run() with its own connector name, so a fix
here reaches every connector button. To add a connector type: copy a button folder, give it its own
title and icon, and change the connector name (exact text from Edit Part > Connectors).
Revit API code: needs pyRevit and Revit, so tests must not import it outside the simulator."""
from System.Collections.Generic import List
from pyrevit import revit, DB, script
import ci_ui
from ci_connect import describe, id_value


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


def run(button, target_name, undo_name):
    """button: the ribbon title (window titles); target_name: "Group: Name" of the connector to set;
    undo_name: the name of the one undo step."""
    uidoc = revit.uidoc
    doc = revit.doc
    output = script.get_output()
    ui = ci_ui.UI(button)

    # ---- Selection --------------------------------------------------------------
    sel_ids = list(uidoc.Selection.GetElementIds())
    if not sel_ids:
        ui.stop("Select fabrication pipes first", "Then click {} again.".format(button))

    elements = [doc.GetElement(i) for i in sel_ids]
    elements = [e for e in elements if e is not None]

    # ---- Find the target connector in the fabrication configuration -------------
    config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
    all_ids = list(config.GetAllFabricationConnectorDefinitions(
        DB.ConnectorDomainType.Undefined, DB.ConnectorProfileType.Invalid))

    matches = [cid for cid in all_ids
               if any(norm(lab) == norm(target_name) for lab in labels_for(config, cid))]

    if not matches:
        group = target_name.split(":")[0].strip()
        output.print_md("### Connectors in group '{}'".format(group))
        shown = 0
        for cid in all_ids:
            labs = labels_for(config, cid)
            if labs and norm(labs[0]).startswith(norm(group)):
                output.print_md("- ID {}: {}".format(cid, " | ".join(labs)))
                shown += 1
        if not shown:
            output.print_md("(no connector group starting with '{}' was found)".format(group))
        ui.stop("Couldn't find '{}' in the fabrication configuration".format(target_name),
                "Nearby connector names are printed in the output window. "
                "Check the connector name in the button's script.", kind="err")

    if len(matches) == 1:
        target_id = matches[0]
    else:
        picked = ui.pick("Pick the end to use", sorted(matches, key=lambda cid: display_label(config, cid)),
                         "{} match '{}' in the config. It applies to all {} selected.".format(
                             len(matches), target_name, len(elements)),
                         button="Apply to all", label=lambda cid: display_label(config, cid),
                         hint=lambda cid: "ID {}".format(cid))
        if picked is None:
            script.exit()
        target_id = picked

    target_label = display_label(config, target_id)

    # ---- Sort every selected element into: to change / skipped ------------------
    to_change = []   # (element, free connector)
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

        free = [c for c in conns if not c.IsConnected]
        if len(free) == 2:
            skipped.append((e, "both ends free - connect one side first"))
            continue
        if len(free) == 0:
            skipped.append((e, "both ends connected - disconnect one side first"))
            continue

        conn = free[0]
        info = fab_info(conn)
        if info is None or not hasattr(info, "BodyConnectorId"):
            skipped.append((e, "couldn't read the connector info"))
            continue
        if info.BodyConnectorId == target_id:
            already.append(e)
            continue
        to_change.append((e, conn))

    # ---- Apply everything in ONE transaction (one undo step) --------------------
    changed = []
    failed = []     # (element, reason)

    if to_change:
        with revit.Transaction(undo_name):
            for e, conn in to_change:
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
