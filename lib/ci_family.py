# -*- coding: utf-8 -*-
"""For buttons that build families. Every new family gets purge_unused in its own family document, before it is saved
or loaded into anything (Chris, 2026-12-23)."""

PASSES = 2          # Purge Unused is always run at least twice in each family: Autodesk misses things the first time (Chris)


def describe(DB, element):
    """Class, category and name, for the report. Any of them can be missing."""
    out = [type(element).__name__]
    for get in (lambda: element.Category.Name, lambda: DB.Element.Name.GetValue(element), lambda: element.Name):
        try:
            text = get()
        except Exception:        # IronPython can't read Name on every type, so there are two ways
            continue
        if text and text not in out:
            out.append(text)
    return u" / ".join(out)


def purge_unused(doc, change, keep=(), why=str):
    """Purge Unused in the family editor. A pass deletes everything Revit's own window would list, again and again
    until nothing on the list goes, since deleting one thing can free the next. The next pass starts over with
    everything, also what Revit refused before. At least PASSES passes, and more while a pass still removes something.
    change(doc, name) opens a transaction and raises when Revit refuses it. keep: ids that must stay. why(exception)
    gives the reason as text.
    Returns ([number deleted in each pass], [(what, reason) Revit still refused in the last pass]), or None before
    Revit 2024, which has no call for it."""
    if not doc.IsFamilyDocument:
        raise ValueError("Purge Unused only runs in the family editor")
    if not hasattr(doc, "GetUnusedElements"):
        return None
    from System.Collections.Generic import HashSet, List
    from pyrevit import DB
    skip = set(i.Value for i in keep)

    def wipe(ids, refused):
        """Deletes them together. When Revit refuses, each half on its own, down to the one it won't let go."""
        ids = [i for i in ids if doc.GetElement(i) is not None]      # some went with an earlier one
        if not ids:
            return 0
        try:
            with change(doc, "Purge unused"):
                doc.Delete(List[DB.ElementId](ids))
            left = [i for i in ids if doc.GetElement(i) is not None]
            for i in left:
                refused[i.Value] = (describe(DB, doc.GetElement(i)), u"still there after deleting it")
            return len(ids) - len(left)
        except Exception as ex:
            if len(ids) == 1:
                refused[ids[0].Value] = (describe(DB, doc.GetElement(ids[0])), why(ex))
                return 0
            half = len(ids) // 2
            return wipe(ids[:half], refused) + wipe(ids[half:], refused)

    counts, refused = [], {}
    while len(counts) < PASSES or counts[-1] and len(counts) < 10:
        gone, refused = 0, {}
        for _ in range(20):
            ids = [i for i in doc.GetUnusedElements(HashSet[DB.ElementId]())
                   if i.Value not in skip and i.Value not in refused]
            if not ids:
                break
            gone += wipe(ids, refused)
        counts.append(gone)
    return counts, sorted(refused.values())
