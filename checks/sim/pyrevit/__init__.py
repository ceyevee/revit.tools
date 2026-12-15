from __future__ import print_function
import types
import fabsim as F


class _NS(object):
    def __init__(s, **kw):
        s.__dict__.update(kw)


DB = types.ModuleType("DB")
for k in dir(F):
    if not k.startswith("_"):
        setattr(DB, k, getattr(F, k))
DB.Fabrication = _NS()

_doc = F.Doc()


class _Sel(object):
    def __init__(s): s.ids = []
    def GetElementIds(s): return list(s.ids)
    def SetElementIds(s, ids): s.ids = list(ids)
    def PickObject(s, *a): raise Exception("sim: PickObject would wait for a click")


class _UIDoc(object):
    def __init__(s): s.Selection = _Sel(); s.Document = _doc
    def RefreshActiveView(s): pass


class _RevitTxn(object):
    def __init__(s, name="", doc=None): s.t = F.Transaction(_doc, name)
    def __enter__(s): s.t.Start(); return s.t
    def __exit__(s, et, ev, tb):
        if et is None: s.t.Commit()
        else: s.t.RollBack()
        return False


revit = _NS(doc=_doc, uidoc=_UIDoc(), Transaction=_RevitTxn)

ALERTS = []


def _alert(msg, title="", exitscript=False, **k):
    ALERTS.append(msg)
    print("ALERT:", msg)
    if exitscript:
        raise SystemExit(msg)


class _PB(object):
    def __init__(s, **k): s.cancelled = False
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def update_progress(s, i, n): pass


class _SFL(object):
    @staticmethod
    def show(*a, **k): raise Exception("sim: SelectFromList would wait for the user")


class _WPF(object):
    def __init__(s, *a, **k): raise Exception("sim: no WPF")


forms = _NS(alert=_alert, toast=lambda *a, **k: None, ProgressBar=_PB,
                              SelectFromList=_SFL, WPFWindow=_WPF,
                              CommandSwitchWindow=_NS(show=lambda *a, **k: "Done"))


class _Out(object):
    def print_md(s, m): print(m)


def _exit():
    raise SystemExit("script.exit()")


script = _NS(get_output=lambda: _Out(), exit=_exit)
