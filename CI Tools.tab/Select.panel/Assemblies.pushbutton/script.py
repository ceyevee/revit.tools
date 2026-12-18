
__persistentengine__ = True     # pyRevit: keep the engine for the toast

from pyrevit import revit, DB, script
import ci_ui
from System.Collections.Generic import List

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView

# Collect all Assembly Instances visible in the active view
assemblies = (
    DB.FilteredElementCollector(doc, view.Id)
    .OfClass(DB.AssemblyInstance)
    .WhereElementIsNotElementType()
    .ToElements()
)

# Build selection list
assembly_ids = List[DB.ElementId]()

for assembly in assemblies:
    assembly_ids.Add(assembly.Id)

# Select assembly wrappers only
if assembly_ids.Count > 0:
    uidoc.Selection.SetElementIds(assembly_ids)
    ci_ui.UI("Assemblies").toast("Selected {} assemblies".format(assembly_ids.Count), kind="ok")
else:
    ci_ui.UI("Assemblies").message("No assemblies in this view", kind="info")
