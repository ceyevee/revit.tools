# -*- coding: utf-8 -*-
__title__ = "Renumber"
__doc__ = ("Numbers parts in the order you want, like L2-DCW-01. With nothing selected, click the parts in order; "
           "with parts selected first, or on Auto, they are numbered left to right or top to bottom. A part never "
           "gets another service's name, and one that already has a value is only overwritten if you say so. One undo.")

__persistentengine__ = True     # pyRevit: keep the engine for the toast, the bar and the "Check These" window

from System.Collections.Generic import List
import io
import json
import os
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from pyrevit import revit, DB, script
import ci_renumber as rn
import ci_ui
from ci_connect import describe, get_connectors, id_value, service_type

# ---- Settings ---------------------------------------------------------------
TITLE = "Renumber"
BUILD = "build 1.0"
ABBR_PARAM = "eM_Service Abbreviation"      # the service, exactly (e.g. "DCW")
LOCKED_PARAMS = "eM_"                       # parameters that start with this are never offered to write to
MAX_WALK = 25                               # family parts passed through to find a connected fab part
GRAY = (190, 190, 190)                      # parts on other services while you pick
GREEN = (46, 139, 87)                       # parts numbered in this run
# -----------------------------------------------------------------------------

uidoc = revit.uidoc
doc = revit.doc
view = doc.ActiveView
ui = ci_ui.UI(TITLE, build=BUILD)


def first_line(ex):
    return u"{}".format(ex).strip().split(u"\n")[0]


# ---- Reading parts ----------------------------------------------------------
def is_category(e, builtin):
    try:
        return e.Category.Id == DB.ElementId(builtin)
    except Exception:
        return False


def short_name(service_name):
    """"Plumbing - Water: DCW (CU Soldered)" -> "DCW". All of it, so two services never read the same."""
    return service_name.split(u":")[-1].split(u"(")[0].strip().upper()


def own_service(e):
    """The service written on the part itself (DCW), or ''."""
    v = u""
    try:
        p = e.LookupParameter(ABBR_PARAM)
        v = (p.AsString() or u"") if p is not None else u""
    except Exception:
        v = u""
    if not v.strip() and isinstance(e, DB.FabricationPart):
        try:
            v = e.ServiceAbbreviation or u""
        except Exception:
            v = u""
        if not v.strip():
            try:
                v = short_name(e.ServiceName or u"")
            except Exception:
                v = u""
    return v.strip().upper()


def neighbors(e):
    """The elements connected to e."""
    out = []
    for c in get_connectors(e):
        try:
            refs = list(c.AllRefs) if c.IsConnected else []
        except Exception:
            refs = []
        for r in refs:
            try:
                if r.ConnectorType == DB.ConnectorType.Logical:
                    continue
            except Exception:
                pass
            o = r.Owner
            if o is not None and not isinstance(o, DB.MEPSystem) and id_value(o.Id) != id_value(e.Id):
                out.append(o)
    return out


def passes_through(e):
    """A family with one pipe through it, like a flange or a valve: the same service on both sides."""
    return not (isinstance(e, DB.FabricationPart) or len(list(get_connectors(e))) > 2
                or is_category(e, DB.BuiltInCategory.OST_MechanicalEquipment)
                or is_category(e, DB.BuiltInCategory.OST_PlumbingFixtures))


def service_of(e):
    """The part's service. An outside family has none of its own: it takes the service of the fab pipe it
    is connected to, also through other family parts (flanges). The nearest pipe counts, and the search never
    passes equipment, fixtures or a family with a third port (a mixing valve): another service can start there.
    Between two services it is both ("DCW / DHW"). rn.UNDEFINED when nothing is found."""
    own = own_service(e)
    if own or isinstance(e, DB.FabricationPart):
        return own or rn.UNDEFINED
    found, seen, ring = set(), set([id_value(e.Id)]), [e]
    while ring and not found and len(seen) <= MAX_WALK:
        further = []
        for part in ring:
            for o in neighbors(part):
                n = id_value(o.Id)
                if n in seen:
                    continue
                seen.add(n)
                s = own_service(o)
                if s:
                    found.add(s)
                elif passes_through(o):
                    further.append(o)
        ring = further
    return u" / ".join(sorted(found)) or rn.UNDEFINED


class Part(object):
    """One part that could be numbered. What takes time to read is read when first asked for."""
    def __init__(self, e):
        self.e, self.id = e, id_value(e.Id)
        self.cat = e.Category.Name
        self.rfa = isinstance(e, DB.FamilyInstance)
        self._kind = self._minor = self._service = None

    @property
    def kind(self):
        if self._kind is None:
            try:
                self._kind = (e_family(self.e) if self.rfa else service_type(doc, self.e)) or u"Other"
            except Exception:
                self._kind = u"Other"
        return self._kind

    @property
    def minor(self):
        if self._minor is None:
            self._minor = rn.is_minor(u"" if self.rfa else self.kind, describe(self.e))
        return self._minor

    @property
    def service(self):
        if self._service is None:
            self._service = service_of(self.e)
        return self._service


def e_family(e):
    return e.Symbol.FamilyName


def numberable(e):
    """Fab parts and loaded model families, but never plumbing fixtures (their Type Mark numbers them)."""
    if e is None or not isinstance(e, (DB.FabricationPart, DB.FamilyInstance)) or e.Category is None:
        return False
    try:
        if e.Category.CategoryType != DB.CategoryType.Model:
            return False
    except Exception:
        return False
    return not is_category(e, DB.BuiltInCategory.OST_PlumbingFixtures)


def selected_parts():
    """The selected parts, with an assembly standing for the parts in it."""
    out, seen = [], set()
    for eid in uidoc.Selection.GetElementIds():
        e = doc.GetElement(eid)
        members = [doc.GetElement(i) for i in e.GetMemberIds()] if isinstance(e, DB.AssemblyInstance) else [e]
        for m in members:
            if numberable(m) and id_value(m.Id) not in seen:
                seen.add(id_value(m.Id))
                out.append(Part(m))
    return out


def model_elements():
    for cls in (DB.FabricationPart, DB.FamilyInstance):
        for e in DB.FilteredElementCollector(doc).OfClass(cls):
            yield e


def text_params(parts):
    """Names of the text parameters these parts have that can be edited."""
    names, seen = set(), {}
    for p in parts:
        k = (p.cat, p.kind)
        seen[k] = seen.get(k, 0) + 1
        if seen[k] > 10:                    # ten of each kind show every parameter there is
            continue
        for q in p.e.Parameters:
            try:
                if q.StorageType == DB.StorageType.String and not q.IsReadOnly:
                    names.add(q.Definition.Name)
            except Exception:
                pass
    return sorted(n for n in names if not n.startswith(LOCKED_PARAMS))


_names = {}


def names_of(param):
    """{element id: value} of this parameter for every fab part and family in the model."""
    if param not in _names:
        found = {}
        for e in model_elements():
            try:
                q = e.LookupParameter(param)
                v = q.AsString() if q is not None else None
            except Exception:
                v = None
            if v:
                found[id_value(e.Id)] = v
        _names[param] = found
    return _names[param]


def known_services():
    """Every service abbreviation of the project: the loaded services and the parts in the model."""
    found = set()
    try:
        config = DB.FabricationConfiguration.GetFabricationConfiguration(doc)
        for s in config.GetAllLoadedServices():
            found.add(short_name(s.Name))
            try:
                found.add((s.Abbreviation or u"").strip().upper())
            except Exception:
                pass
    except Exception:
        pass                                # no fab configuration in this model
    for e in DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart):
        found.add(own_service(e))
    return sorted(s for s in found if s)


# ---- Last run's choices, per project -------------------------------------------------------------
def saved_path():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "CI Tools", "Renumber last.json")


def load_all():
    try:
        with io.open(saved_path(), encoding="utf-8") as f:
            data = json.loads(f.read())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_last(choices):
    try:
        data = load_all()
        data[doc.Title] = choices
        folder = os.path.dirname(saved_path())
        if not os.path.isdir(folder):
            os.makedirs(folder)
        with io.open(saved_path(), "wb") as f:
            f.write(json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass                                # only a convenience


# ---- Writing ------------------------------------------------------------------------------------
class Txn(object):
    """A Revit transaction: rolled back if anything fails inside, and an error if Revit undoes it."""
    def __init__(self, name):
        self.t = DB.Transaction(doc, name)

    def __enter__(self):
        self.t.Start()

    def __exit__(self, et, ev, tb):
        if et is not None:
            if self.t.HasStarted() and not self.t.HasEnded():
                self.t.RollBack()
            return False
        self.t.Commit()
        if self.t.GetStatus() != DB.TransactionStatus.Committed:
            raise Exception("Revit undid the change")
        return False


def owned_by_other(eid):
    try:
        return bool(doc.IsWorkshared) and (DB.WorksharingUtils.GetCheckoutStatus(doc, eid)
                                           == DB.CheckoutStatus.OwnedByOtherUser)
    except Exception:
        return False


class CantWrite(Exception):
    pass


def writable(e, param, service, over=True):
    """The parameter to write, after checking the part once more. Raises CantWrite with the reason.
    This is the last guard: whatever was clicked or selected, a part on another service stops here, and so
    does one that already has a value, unless over says the user agreed to replace it."""
    now = service_of(e)
    if now != service:
        raise CantWrite(u"It is on {}, not {}.".format(now, service))
    p = e.LookupParameter(param)
    if p is None:
        raise CantWrite(u"It has no {} parameter.".format(param))
    if p.IsReadOnly:
        raise CantWrite(u"{} can't be edited on this part.".format(param))
    if owned_by_other(e.Id):
        raise CantWrite(u"Someone else has it checked out.")
    if not over and (p.AsString() or u"").strip():
        raise CantWrite(u"It already has {} and was left alone.".format(p.AsString()))
    return p


def set_text(p, value):
    was = p.AsString() or u""
    if value == was:
        return
    if not p.Set(value) or (p.AsString() or u"") != value:
        if (p.AsString() or u"") != was:
            p.Set(was)                      # never leave a half-right value behind
        raise CantWrite(u"Revit didn't accept the new value.")


# ---- Graying out while you pick ------------------------------------------------------------------
class Shades(object):
    """Colors parts in the active view and puts every one back exactly as it was. Never stops the run:
    where the view can't be changed, the service lock still works, only without the gray."""
    def __init__(self):
        self.before = {}
        self.ok = False
        try:
            self.ok = view.AreGraphicsOverridesAllowed() and not owned_by_other(view.Id)
            self.solid = self._solid_fill()
        except Exception:
            self.ok = False

    def _solid_fill(self):
        for f in DB.FilteredElementCollector(doc).OfClass(DB.FillPatternElement):
            if f.GetFillPattern().IsSolidFill:
                return f.Id
        return None

    def look(self, rgb, faded):
        g = DB.OverrideGraphicSettings()
        color = DB.Color(*rgb)
        g.SetProjectionLineColor(color)
        if self.solid is not None:
            g.SetSurfaceForegroundPatternId(self.solid)
            g.SetSurfaceForegroundPatternColor(color)
        if faded:
            g.SetHalftone(True)
            g.SetSurfaceTransparency(60)
        return g

    def paint(self, eid, rgb, faded=False):
        if not self.ok:
            return
        n = id_value(eid)
        if n not in self.before:
            self.before[n] = (eid, view.GetElementOverrides(eid))
        view.SetElementOverrides(eid, self.look(rgb, faded))

    def put_back(self, only=None):
        for n in [only] if only is not None else list(self.before):
            if n in self.before:
                eid, was = self.before[n]
                if doc.GetElement(eid) is not None:
                    view.SetElementOverrides(eid, was)
                del self.before[n]


# ---- The run --------------------------------------------------------------------------------------
def many(n, what=u"part"):
    return u"{} {}{}".format(n, what, u"" if n == 1 else u"s")


class Run(object):
    """What is numbered in one go. Each service has its own book: its service, the counter that hands out
    its names, and the parts it numbered as (part, number, old value)."""
    def __init__(self, choices, targets, others):
        self.choices, self.targets, self.others = choices, targets, others
        self.param = choices["param"]
        self.names = names_of(self.param)
        self.books = []
        self.kept = 0                       # parts left alone because they already had a value
        self.rows = []                      # for the Check These window

    def open_book(self, service, first=None, leave_out=(), keep=True):
        v = self.choices
        prefix = rn.prefix_for(v["prefix"], service)
        used = rn.used_numbers(self.names, prefix, leave_out)
        width = len(v["first"].strip())
        counter = rn.Counter(prefix, u"{}".format(first or v["first"]).strip().zfill(width), v["step"], used, keep)
        self.books.append((service, counter, []))

    @property
    def service(self):
        return self.books[-1][0]

    @property
    def counter(self):
        return self.books[-1][1]

    @property
    def done(self):
        return self.books[-1][2]

    def value(self, part):
        """What the part has now, read from the model."""
        p = part.e.LookupParameter(self.param)
        return ((p.AsString() or u"") if p is not None else u"").strip()

    def problem(self, part, reason):
        self.rows.append({"kind": "err", "badge": u"Not numbered", "title": describe(part.e),
                          "detail": u"{} Id {}.".format(reason, part.id), "ids": [part.id]})

    def write(self, part, over):
        """Gives the part the next number. Inside a transaction. True if it was written.
        over: the user agreed to replace what it has."""
        try:
            p = writable(part.e, self.param, self.service, over)
            old, name = p.AsString() or u"", self.counter.name()
            set_text(p, name)
        except Exception as ex:
            self.problem(part, first_line(ex))
            return False
        self.names[part.id] = name
        self.free(part)
        self.done.append((part, self.counter.n, old))
        self.counter.advance()
        return True

    def free(self, part):
        """The number the part had before can be given out again."""
        used = self.counter.used
        self.counter.used = dict((n, [i for i in used[n] if i != part.id]) for n in used if used[n] != [part.id])

    def take_back(self):
        """The last number, undone. Inside a transaction."""
        part, n, old = self.done[-1]
        set_text(writable(part.e, self.param, self.service), old)
        self.done.pop()
        self.names[part.id] = old
        self.counter.used = rn.used_numbers(self.names, self.counter.prefix, [d[0].id for d in self.done])
        self.counter.back_to(n)

    def state(self, part):
        """Where the run stands before part is clicked, for go_back."""
        return list(self.done), self.names.get(part.id), self.counter.n, list(self.counter.skipped), self.counter.used

    def go_back(self, part, state):
        self.done[:], was, self.counter.n, self.counter.skipped, self.counter.used = state
        self.names[part.id] = was

    def numbered(self):
        return [d[0] for _, _, done in self.books for d in done]

    def finish(self):
        """What to look at, or one toast when all is well."""
        for _, counter, done in self.books:
            for n, ids in sorted(rn.leftovers(self.names, counter.prefix, [d[0].id for d in done]).items()):
                here = [i for i in ids if doc.GetElement(DB.ElementId(i)) is not None]
                if here:
                    self.rows.append({"kind": "err", "badge": u"Duplicate", "title": counter.name(n),
                                      "detail": u"Also on {} that kept it.".format(many(len(here), u"other part")),
                                      "ids": here})
        total = len(self.numbered())
        spans = []
        for service, counter, done in self.books:
            if done:
                first, last = counter.name(done[0][1]), counter.name(done[-1][1])
                spans.append(first if len(done) == 1 else u"{} to {}".format(first, last))
        head = u"{} numbered".format(many(total)) if total else u"Nothing was numbered"
        body = u"{} in {}".format(u"\n".join(spans), self.param) if spans else u""
        if self.kept:
            body += (u"\n" if body else u"") + u"{} kept what {} had".format(
                many(self.kept), u"it" if self.kept == 1 else u"they")
        if self.rows:
            ui.check_list(u"{}, {} to check".format(head, len(self.rows)), self.rows,
                          sub=(body.replace(u"\n", u", ") + u". " if body else u"")
                          + u"Click a row to select and zoom.")
        elif total or self.kept:
            ui.toast(head, body, kind="ok" if total else "info")


def screen_point(e):
    """(x to the right, y up) of the part's middle as seen in the active view."""
    box = e.get_BoundingBox(None)
    if box is not None:
        mid = box.Min.Add(box.Max).Multiply(0.5)
    else:
        ends = [c.Origin for c in get_connectors(e)]
        mid = ends[0] if ends else e.Location.Point
    return mid.DotProduct(view.RightDirection), mid.DotProduct(view.UpDirection)


def ask_filled(run, setup):
    """Selection and Auto: when parts already have a value, keep those or replace them?
    True = replace, False = keep, None = cancelled."""
    filled = [p for p in run.targets if run.value(p)]
    if not filled:
        return False
    some = u", ".join(run.value(p) for p in filled[:6]) + (
        u" and {} more".format(len(filled) - 6) if len(filled) > 6 else u"")
    rest = len(run.targets) - len(filled)
    keep = u"Keep Them"
    got = ui.choice(u"{} of {} already {} a {}".format(len(filled), many(len(run.targets)),
                                                       u"has" if len(filled) == 1 else u"have", run.param),
                    [(keep, u"Number only the {} that {} empty".format(rest, u"is" if rest == 1 else u"are") if rest
                      else u"All of them have one, so nothing changes"),
                     (u"Overwrite Them", u"All {} get a new number, starting at {}. One Undo brings the old ones "
                                         u"back".format(len(run.targets), setup.starts(
                                             setup.start_over(run.choices), set(p.id for p in run.targets))))],
                    body=some)
    return None if got is None else got != keep


def number_all(run, over):
    """Selection and Auto: every part at once, each service with its own numbers."""
    v = run.choices
    every = v["service"] == rn.ALL_SERVICES
    todo = []
    for part in run.targets:
        if not over and run.value(part):
            run.kept += 1
        else:
            todo.append(part)
    renumbered = set(p.id for p in todo)
    with Txn(TITLE):
        for service in sorted(set(p.service for p in todo)):
            items = []
            for part in todo:
                if part.service != service:
                    continue
                try:
                    items.append(screen_point(part.e) + (part,))
                except Exception as ex:
                    run.problem(part, u"Couldn't find where it is ({}).".format(first_line(ex)))
            first = rn.start_after(run.names, rn.prefix_for(v["prefix"], service), rn.to_int(v["first"]),
                                   rn.to_int(v["step"]), renumbered) if every else None
            run.open_book(service, first, leave_out=renumbered)
            for part in rn.sort_parts(items, v["order"]):
                run.write(part, over)
            for n in run.counter.skipped:
                if run.done and n < run.done[-1][1]:
                    run.rows.append({"kind": "warn", "badge": u"Skipped", "title": run.counter.name(n),
                                     "detail": u"Another part already has it, so it went to the next free number.",
                                     "ids": run.counter.used[n]})
    away = {}
    for p in run.others:
        away.setdefault(p.service, []).append(p.id)
    for s in sorted(away):
        run.rows.append({"kind": "warn", "badge": u"Service",
                         "title": u"{} on {}".format(many(len(away[s])), s),
                         "detail": u"Left alone: no single service to number {} by.".format(
                             u"it" if len(away[s]) == 1 else u"them") if every
                         else u"Left alone: this run was for {}.".format(v["service"]), "ids": away[s]})


class NextPart(ISelectionFilter):
    """Only parts of the chosen kind on the chosen service. Of the parts already numbered, only the last."""
    def __init__(self, run):
        self.run, self.known = run, {}

    def part(self, e):
        n = id_value(e.Id)
        if n not in self.known:
            self.known[n] = Part(e) if numberable(e) else None
        return self.known[n]

    def AllowElement(self, e):
        try:
            p, v = self.part(e), self.run.choices
            if p is None or not rn.in_scope(p, v["category"], v["kind"]) or p.service != v["service"]:
                return False
            mine = [d[0].id for d in self.run.done]
            return p.id not in mine or p.id == mine[-1]
        except Exception:
            return False

    def AllowReference(self, r, p):
        return False


def refresh():
    try:
        uidoc.RefreshActiveView()
    except Exception:
        pass


def number_clicks(run):
    """Click mode: one part per click, until Esc or Done."""
    shades = Shades()

    def shade(work):
        """Colors never stop a run."""
        before = dict(shades.before)
        try:
            with Txn("{}: view colors".format(TITLE)):
                work()
        except Exception:
            shades.ok, shades.before = False, before

    shade(lambda: [shades.paint(p.e.Id, GRAY, True) for p in run.others])
    refresh()
    over = False                            # True once the user agreed to replace every value from then on
    one, rest, leave = u"Overwrite This One", u"Overwrite From Now On", u"Keep It"
    allow = NextPart(run)
    bar = ui.click_bar(u"Next: " + run.counter.name(), verb=u"numbered")
    try:
        while True:
            prompt = u"Click the part to number {}  -  click the last one again to undo it  -  Esc when done"
            try:
                ref = uidoc.Selection.PickObject(ObjectType.Element, allow, prompt.format(run.counter.name()))
            except OperationCanceledException:
                break                       # Esc, or Done on the bar
            except Exception as ex:         # Revit ended the pick: keep what is done and say so
                run.rows.append({"kind": "err", "badge": u"Stopped early", "title": u"Revit ended the picking",
                                 "detail": u"{} Numbers already given are kept.".format(first_line(ex)), "ids": []})
                break
            part = allow.part(doc.GetElement(ref.ElementId))
            again = run.done and run.done[-1][0].id == part.id
            has = u"" if again else run.value(part)
            agreed = over or has == run.counter.name()      # it has this very number already
            if has and not agreed:
                got = ui.choice(u"This part already has {}".format(has), [
                    (leave, u"Go on with the next click"), (one, u"It becomes {}".format(run.counter.name())),
                    (rest, u"This one and every other one you click in this run, without asking")],
                    body=describe(part.e))
                if got not in (one, rest):
                    continue                # kept, or the question was closed
                agreed, over = True, got == rest
            count, before = len(run.done), run.state(part)
            try:
                with Txn(TITLE):
                    if again:
                        run.take_back()
                    else:
                        run.write(part, agreed)
            except Exception as ex:
                run.go_back(part, before)   # the change was undone, so the count goes back too
                run.problem(part, first_line(ex))
            if len(run.done) < count:
                shade(lambda: shades.put_back(part.id))
            elif len(run.done) > count:
                shade(lambda: shades.paint(part.e.Id, GREEN))
            elif run.rows:
                ui.toast(u"Not numbered", run.rows[-1]["detail"], kind="err")
            bar.update(len(run.done), run.names[run.done[-1][0].id] if run.done else None,
                       u"Next: " + run.counter.name())
            refresh()
    finally:
        bar.close()
        if shades.before:
            shades.ok = True
            shade(shades.put_back)
            if not shades.ok:
                run.rows.append({"kind": "warn", "badge": u"View colors", "title": u"Some parts are still colored",
                                 "detail": u"Revit didn't let the view colors be put back. One Undo removes them, "
                                           u"and the numbers.", "ids": [n for n in shades.before]})


def ask_redo(run):
    """Click mode, when parts already have the numbers it would hand out: keep them or number them over?
    True = keep, False = over, None = cancelled."""
    v = run.choices
    used = rn.used_numbers(run.names, v["prefix"])
    hit = rn.clashes(used, rn.to_int(v["first"]), rn.to_int(v["step"]))
    if not hit:
        return True
    width = len(v["first"].strip())
    names = [rn.make_name(v["prefix"], n, width) for n in hit]
    keep, over = u"Keep Them", u"Number Them Over"
    got = ui.choice(u"{} of these numbers {} already used".format(len(hit), u"is" if len(hit) == 1 else u"are"), [
        (keep, u"Skip those numbers and use the next free one"),
        (over, u"Start at {} anyway. Parts you don't click keep their number and are listed at the end".format(
            rn.make_name(v["prefix"], rn.to_int(v["first"]), width)))],
        body=u", ".join(names[:6]) + (u" and {} more".format(len(names) - 6) if len(names) > 6 else u""))
    return None if got is None else got == keep


def main():
    if not isinstance(view, (DB.ViewPlan, DB.ViewSection, DB.View3D)):
        ui.stop(u"Open a plan, section or 3D view first", u"Then click Renumber again.")
    parts = selected_parts()
    batch = len(parts) > 1
    last = dict(load_all().get(doc.Title) or {})
    if not batch:
        if parts:                           # one part selected: start with its kind and service
            last.update(category=parts[0].cat, kind=parts[0].kind, order=rn.CLICK)
            if last.get("prefix"):
                last["prefix"] = rn.change_service(last["prefix"], last.get("service"), parts[0].service)
            last["service"] = parts[0].service
        parts = [Part(e) for e in DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType()
                 if numberable(e)]
    if not parts:
        ui.stop(u"There is nothing to number in this view", u"It numbers fabrication parts and loaded families. "
                u"Plumbing fixtures are left out: their Type Mark numbers them.")

    setup = rn.Setup(parts, text_params, names_of, known_services(), last, batch)
    v = ui.form(u"Number {} selected parts".format(len(parts)) if batch else u"What do you want to number?",
                setup.fields(), setup.change, focus="prefix")
    if v is None:
        script.exit()
    scope, targets, clicking = setup.scope(v), setup.targets(v), setup.clicking(v)
    chosen = set(p.id for p in targets)
    others = [p for p in scope if p.id not in chosen]
    if not (batch or clicking or v["service"] == rn.ALL_SERVICES):
        others = []                         # Auto on one service: the rest of the view was never asked for
    run = Run(v, targets, others)
    answer = ask_redo(run) if clicking else ask_filled(run, setup)
    if answer is None:
        script.exit()
    if clicking:
        run.open_book(v["service"], keep=answer)
    elif answer:
        run.choices = v = setup.start_over(v)
    save_last(dict((k, v[k]) for k in v if k != "first"))

    group = DB.TransactionGroup(doc, u"{} {}".format(TITLE, v["prefix"].replace(rn.SERVICE_MARK, u"").strip(u"-_. ")))
    group.Start()
    try:
        if clicking:
            number_clicks(run)
        else:
            number_all(run, answer)
    except Exception as ex:
        group.RollBack()                    # an error leaves the model and the view as they were
        ui.stop(u"Nothing was changed", u"Revit refused the numbers, so all of them were taken back: {}".format(
            first_line(ex)), kind="err")
    if run.numbered():
        group.Assimilate()                  # one undo for the whole run
    else:
        group.RollBack()
    if not clicking:
        uidoc.Selection.SetElementIds(List[DB.ElementId]([p.e.Id for p in run.numbered()]))
    run.finish()


main()
