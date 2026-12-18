
from pyrevit import revit, DB, script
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
    print("Selected {} Assembly Instances.".format(assembly_ids.Count))
else:
    print("No Assembly Instances found in this view.")
