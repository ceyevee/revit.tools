# -*- coding: utf-8 -*-
"""For buttons that build families. Every new family gets purge_unused in its own family document, before it is saved
or loaded into anything (Chris, 2026-12-23)."""


def purge_unused(doc, change, keep=()):
    """Purge Unused in the family editor: deletes everything Revit's own window would list, again and again until the
    list is empty, since deleting one thing can free the next.
    change(doc, name) opens a transaction and raises when Revit refuses it. keep: ids that must stay.
    Returns (number deleted, number Revit wouldn't delete), or None before Revit 2024, which has no call for it."""
    if not doc.IsFamilyDocument:
        raise ValueError("Purge Unused only runs in the family editor")
    if not hasattr(doc, "GetUnusedElements"):
        return None
    from System.Collections.Generic import HashSet
    from pyrevit import DB
    skip, refused = set(i.Value for i in keep), set()

    def unused():
        return [i for i in doc.GetUnusedElements(HashSet[DB.ElementId]()) if i.Value not in skip and i.Value not in refused]

    def wipe(ids):
        """Deletes them together. When Revit refuses, each half on its own, down to the one it won't let go."""
        try:
            with change(doc, "Purge unused"):
                for i in ids:
                    if doc.GetElement(i) is not None:        # it may have gone with an earlier one
                        doc.Delete(i)
            return len(ids)
        except Exception:
            if len(ids) == 1:
                refused.add(ids[0].Value)
                return 0
            half = len(ids) // 2
            return wipe(ids[:half]) + wipe(ids[half:])

    deleted = 0
    for _ in range(20):
        ids = unused()
        if not ids:
            break
        deleted += wipe(ids)
    return deleted, len(refused)
