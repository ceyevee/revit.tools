# -*- coding: utf-8 -*-
__title__ = "Zoom to\nSelection"
__doc__ = ("Zooms the active view to the selected element(s). If some or all of "
           "them are not visible in the view, offers to open a Selection Box view.")

from pyrevit import revit, DB, UI, forms, script, HOST_APP

# ---- Settings ---------------------------------------------------------------
MARGIN = 0.15       # extra space around the selection, as a fraction of its size
MIN_SIZE_FT = 3.0   # smallest zoom window (feet) so tiny elements don't zoom in absurdly
TITLE = "Zoom to Selection"
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
view = doc.ActiveView


def id_value(eid):
    """ElementId -> int, works on Revit 2023 (IntegerValue) and 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def get_uiview():
    for uv in uidoc.GetOpenUIViews():
        if uv.ViewId.Equals(view.Id):
            return uv
    return None


def open_selection_box():
    """Run Revit's built-in Selection Box command (it executes after this script ends)."""
    cmd_id = None
    try:
        cmd_id = UI.RevitCommandId.LookupPostableCommandId(UI.PostableCommand.SelectionBox)
    except Exception:
        pass
    uiapp = HOST_APP.uiapp
    if cmd_id is not None and uiapp.CanPostCommand(cmd_id):
        uiapp.PostCommand(cmd_id)
    else:
        forms.alert("Revit can't run Selection Box right now.\n\n"
                    "Your selection is unchanged, so you can use Modify > Selection Box manually.",
                    title=TITLE)


def zoom_to(elements):
    uiview = get_uiview()
    if uiview is None:
        forms.alert("Couldn't find the active view window.", title=TITLE)
        return

    right = view.RightDirection
    up = view.UpDirection
    us, vs = [], []

    for e in elements:
        bb = e.get_BoundingBox(view)
        if bb is None:
            bb = e.get_BoundingBox(None)
        if bb is None:
            continue
        t = bb.Transform
        for x in (bb.Min.X, bb.Max.X):
            for y in (bb.Min.Y, bb.Max.Y):
                for z in (bb.Min.Z, bb.Max.Z):
                    p = t.OfPoint(DB.XYZ(x, y, z))
                    us.append(p.DotProduct(right))
                    vs.append(p.DotProduct(up))

    if not us:
        forms.alert("The selected elements have no geometry to zoom to.", title=TITLE)
        return

    def pad(lo, hi):
        size = hi - lo
        if size < MIN_SIZE_FT:
            mid = (lo + hi) / 2.0
            lo, hi = mid - MIN_SIZE_FT / 2.0, mid + MIN_SIZE_FT / 2.0
            size = MIN_SIZE_FT
        m = size * MARGIN
        return lo - m, hi + m

    umin, umax = pad(min(us), max(us))
    vmin, vmax = pad(min(vs), max(vs))

    c1 = right.Multiply(umin).Add(up.Multiply(vmin))
    c2 = right.Multiply(umax).Add(up.Multiply(vmax))
    uiview.ZoomAndCenterRectangle(c1, c2)


# ---- Main -------------------------------------------------------------------
if isinstance(view, (DB.ViewSchedule, DB.ViewSheet)):
    forms.alert("Zoom to Selection works in model views, not schedules or sheets.",
                title=TITLE, exitscript=True)

selected_ids = list(uidoc.Selection.GetElementIds())
if not selected_ids:
    forms.alert("Select one or more elements first.", title=TITLE, exitscript=True)

elements = [doc.GetElement(i) for i in selected_ids]
elements = [e for e in elements if e is not None]

# Which selected elements are actually visible in the active view?
visible_ids = set(id_value(e.Id) for e in
                  DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType())
visible = [e for e in elements if id_value(e.Id) in visible_ids]
hidden_count = len(elements) - len(visible)

if hidden_count == 0:
    zoom_to(visible)
else:
    if visible:
        msg = "{} of {} selected elements are not visible in this view.".format(
            hidden_count, len(elements))
        options = ["Open Selection Box view", "Zoom to visible only"]
    else:
        msg = "None of the {} selected element(s) are visible in this view.".format(
            len(elements))
        options = ["Open Selection Box view"]

    choice = forms.alert(msg, title=TITLE, options=options, cancel=True)

    if choice == "Open Selection Box view":
        open_selection_box()
    elif choice == "Zoom to visible only":
        zoom_to(visible)
    # anything else = cancelled
