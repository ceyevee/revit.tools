# -*- coding: utf-8 -*-
"""Renumber: the pure-Python half (names, counting, the service check, sorting, the window's logic).
No Revit or WPF here, so checks/sim/test_renumber.py can test it on IronPython and CPython.
The button is CI Tools.tab/Piping.panel/Renumber.pushbutton."""
import re

ALL = u"All"
UNDEFINED = u"Undefined"                        # a part whose service can't be found
ANY_FAMILY = u"Undefined (any .rfa)"            # any loaded family, whatever category it was saved as
DEFAULT_PARAM = u"PMI Item Number"
FAB_PIPEWORK = u"MEP Fabrication Pipework"
ALL_SERVICES = u"All (each on its own)"         # every service in one run, each with its own numbers
SERVICE_MARK = u"<Service>"                     # stands for each part's own service in the prefix
CLICK = u"Click in Order"
AUTO = u"Auto: "                                # Auto: Left to Right = every part in the view, no clicking
ORDERS = [u"Left to Right", u"Right to Left", u"Top to Bottom", u"Bottom to Top"]
LINE_TOL_FT = 2.0 / 12                          # parts closer than this count as being in one line
MINOR_TYPES = ("weld", "joint", "coupling")     # left out when Type is All
MINOR_WORDS = re.compile(r"\b(gaskets?|bolts?|cap screws?|studs?)\b", re.I)


# ---- names and numbers --------------------------------------------------------------------------
def to_int(text):
    """A whole number typed by the user, or None."""
    t = (text or u"").strip()
    return int(t) if re.match(r"^[0-9]{1,9}$", t) else None


def make_name(prefix, number, width):
    return u"{}{}".format(prefix, u"{}".format(number).zfill(width))


def number_in(name, prefix):
    """The number of a name made from this prefix (L2-DCW-07 -> 7), or None if it isn't one."""
    name = name or u""
    if not name.upper().startswith(prefix.upper()):
        return None
    return to_int(name[len(prefix):])


def used_numbers(names, prefix, leave_out=()):
    """names: {element id: name}. Returns {number: [ids that have it]} for this prefix."""
    out = {}
    for eid, name in names.items():
        if eid in leave_out:
            continue
        n = number_in(name, prefix)
        if n is not None:
            out.setdefault(n, []).append(eid)
    return out


def next_first(names, prefix, step, leave_out=()):
    """The first number to offer, as text: after the highest one used with this prefix, else 01."""
    used = used_numbers(names, prefix, leave_out)
    if not used:
        return u"01"
    top = max(used)
    width = max(len(names[i]) - len(prefix) for i in used[top])
    return u"{}".format(top + step).zfill(width)


def start_after(names, prefix, first, step, leave_out=()):
    """The first number of one service when all are numbered in one run: first, or after the highest one
    that service already has."""
    used = used_numbers(names, prefix, leave_out)
    return max(first, max(used) + step) if used else first


def clashes(used, first, step):
    """The used numbers a run starting at first would reach, in order."""
    return sorted(n for n in used if n >= first and (n - first) % step == 0)


# ---- the service in the prefix ------------------------------------------------------------------
def _bounded(text):
    return r"(?<![A-Z0-9])" + re.escape(text.upper()) + r"(?![A-Z0-9])"


def own_services(service):
    """A family part between two services reads "DCW / DHW": both count as its own."""
    if not service or service == UNDEFINED:
        return []
    return [s.strip().upper() for s in service.split(u" / ") if s.strip()]


def single(service):
    """True for one known service: not Undefined, not between two."""
    return len(own_services(service)) == 1


def prefix_for(prefix, service):
    """The prefix with the service filled in: L2-<Service>- on DHW is L2-DHW-."""
    return re.sub(re.escape(SERVICE_MARK), lambda m: service, prefix, flags=re.I)


def service_text(service):
    """What stands for this choice of service in the prefix."""
    if service in (None, UNDEFINED):
        return u""
    return SERVICE_MARK if service == ALL_SERVICES else service


def wrong_service(prefix, service, known):
    """The service the prefix names that isn't the one being numbered, or None if the prefix is fine.
    Custom text (CW for DCW) is fine; another real service (DHW), also glued to other letters
    (L2DHW, VDHW), is not. With no service (Undefined) there is nothing to check against."""
    own = own_services(service)
    if not own:
        return None
    text = (prefix or u"").upper()
    for s in own:
        text = re.sub(_bounded(s), u" ", text)
    others = sorted(set(k.strip().upper() for k in known if k and k.strip()) - set(own), key=lambda k: (-len(k), k))
    named = text != (prefix or u"").upper()     # the part's own service is in there
    for k in others:
        # a service of one letter (V) only counts when it stands where the own service should be
        if re.search(_bounded(k), text) and (len(k) > 1 or not named):
            return k
    others = [k for k in others if len(k) > 1]

    def glued(letters):
        return [k for k in others if letters == k or (len(k) > 2 and (letters.startswith(k) or letters.endswith(k)))]
    for run in re.findall(r"[A-Z]+", text):
        inside = [s for s in own if s in run]
        for s in inside:                        # VDCW: fine. DCWDHW, VDHWR (on DHW): not
            longer = [k for k in glued(run) if s in k]
            rest = [k for piece in run.split(s) for k in glued(piece)]
            if longer or rest:
                return (longer or rest)[0]
        if not inside and glued(run):
            return glued(run)[0]
    return None


def change_service(prefix, old, new):
    """The prefix after picking another service: the old service's text becomes the new one's, and
    what was typed around it (the level) stays."""
    prefix = prefix or u""
    old, new = service_text(old), service_text(new)
    if old and re.search(_bounded(old), prefix, re.I):
        if new:
            return re.sub(_bounded(old), lambda m: new, prefix, count=1, flags=re.I)
        return re.sub(_bounded(old) + r"[^A-Za-z0-9]?", u"", prefix, count=1, flags=re.I)
    if not new:
        return prefix if not old else level_part(prefix)
    return (level_part(prefix) if old else prefix) + new + u"-"


def level_part(prefix):
    """What comes before the service: 'L2-CW-' -> 'L2-'; 'CW-' -> ''."""
    m = re.match(r"^([A-Za-z0-9]+[^A-Za-z0-9<])[A-Za-z0-9<]", prefix)
    return m.group(1) if m else u""


# ---- order --------------------------------------------------------------------------------------
def sort_parts(items, order, tol=LINE_TOL_FT):
    """items: [(x, y, item)], x to the right and y up on the screen. Parts nearly in line (within tol)
    count as one line: a row is then read left to right, a column top to bottom."""
    order = order.replace(AUTO, u"")
    across = order in (ORDERS[0], ORDERS[1])
    sign = 1 if order in (ORDERS[0], ORDERS[3]) else -1
    rows = [((x if across else y) * sign, -y if across else x, i, item) for i, (x, y, item) in enumerate(items)]
    rows.sort(key=lambda r: r[:3])
    out, line, start = [], [], None
    for r in rows:
        if start is None or r[0] - start > tol:
            out += sorted(line, key=lambda q: q[1:3])
            line, start = [], r[0]
        line.append(r)
    out += sorted(line, key=lambda q: q[1:3])
    return [r[3] for r in out]


# ---- which parts --------------------------------------------------------------------------------
# A part here is any object with: id, cat (category name), kind (Valve, or a family name), rfa (True for
# a loaded family), minor (weld, joint, coupling, gasket, bolts), service (e.g. DCW, or Undefined).
def is_minor(kind, description):
    return (kind or u"").strip().lower() in MINOR_TYPES or bool(MINOR_WORDS.search(description or u""))


def in_category(part, category):
    return part.rfa if category == ANY_FAMILY else part.cat == category


def in_scope(part, category, kind):
    """Of the chosen category and type (any service)."""
    if not in_category(part, category):
        return False
    return not part.minor if kind == ALL else part.kind == kind


def pick(options, *wanted):
    """The first of wanted that is an option, else the first option."""
    for w in wanted:
        if w in options:
            return w
    return options[0] if options else None


class Setup(object):
    """The Renumber window's logic: what each box offers, and what changes when one is changed.
    parts: every part that could be numbered (in the view, or the selected ones).
    params_of(parts): names of the text parameters those parts have and Revit lets you edit.
    names_of(param): {element id: value} of that parameter in the whole model.
    known: every service abbreviation in the project. last: the previous run's choices.
    batch: the parts were preselected. If not, the first box offers clicking them or Auto (all in the view)."""
    def __init__(self, parts, params_of, names_of, known, last=None, batch=False):
        self.parts, self.params_of, self.names_of = parts, params_of, names_of
        self.known, self.last, self.batch = known, last or {}, batch
        self.service = None                 # the service the prefix was made for
        self.was_clicking = False
        self.wanted = self.last.get("param") or DEFAULT_PARAM   # what to write to, as last picked
        self.offered = None                 # the first number the window came up with itself

    def categories(self):
        cats = sorted(set(p.cat for p in self.parts))
        return cats + ([ANY_FAMILY] if [p for p in self.parts if p.rfa] else [])

    def kinds(self, category):
        return [ALL] + sorted(set(p.kind for p in self.parts if in_category(p, category) and p.kind))

    def scope(self, v):
        return [p for p in self.parts if in_scope(p, v["category"], v["kind"])]

    def targets(self, v):
        """The parts this run is for."""
        if v["service"] == ALL_SERVICES:
            return [p for p in self.scope(v) if single(p.service)]
        return [p for p in self.scope(v) if p.service == v["service"]]

    def clicking(self, v):
        return not self.batch and v["order"] == CLICK

    def own_numbers(self, v):
        """Ids whose present numbers don't count when offering the first one: the parts of the run, when
        every one of them has a value already (then the run is a do-over). Otherwise nothing."""
        if self.clicking(v):
            return set()
        names, ids = self.names_of(v["param"]), set(p.id for p in self.targets(v))
        return ids if all((names.get(i) or u"").strip() for i in ids) else set()

    def fields(self):
        """The window's boxes, filled in for the first time."""
        v = {}
        up = self.change(v, None)
        rows = [("order", u"Order" if self.batch else u"Mode"), ("category", u"Category"), ("kind", u"Type"), ("param", u"Write to"), ("service", u"Service"),
                ("prefix", u"Prefix"), ("first", u"First number"), ("step", u"Step")]
        return [{"key": k, "label": label, "options": up["options"].get(k), "value": up["values"].get(k),
                 "beside": k == "step"} for k, label in rows]

    def change(self, values, key):
        """Called when a box changes (key), or with None at the start. Returns what to update:
        options, values, note (the preview or what's wrong), ok (can start)."""
        v, last = dict(values), self.last
        options, new = {}, {}

        def put(k, value):
            v[k] = new[k] = value

        if key is None:
            options["category"] = self.categories()
            put("category", pick(options["category"], last.get("category"), FAB_PIPEWORK))
            put("step", last.get("step") or u"1")
            put("prefix", last.get("prefix") or u"")
            self.service = last.get("service") if last.get("prefix") else None
            options["order"] = ORDERS if self.batch else [CLICK] + [AUTO + o for o in ORDERS]
            put("order", pick(options["order"], last.get("order")))
        if key in (None, "category"):
            options["kind"] = self.kinds(v["category"])
            put("kind", pick(options["kind"], v.get("kind"), last.get("kind"), u"Valve"))
        if key in (None, "category", "kind"):
            scope = self.scope(v)
            options["param"] = self.params_of(scope)
            # never fall back to some other parameter silently: without these two, the user picks
            put("param", ([p for p in (self.wanted, DEFAULT_PARAM) if p in options["param"]] or [None])[0])
        if key == "param":
            self.wanted = v["param"]
        if key in (None, "category", "kind", "order"):
            found = set(p.service for p in self.scope(v))
            real = sorted(found - set([UNDEFINED]))
            every = [ALL_SERVICES] if not self.clicking(v) and [s for s in real if single(s)] else []
            options["service"] = every + real + ([UNDEFINED] if UNDEFINED in found else [])
            if key == "order" and every and self.was_clicking:
                put("service", ALL_SERVICES)    # Auto starts with every service; one can still be picked
            else:
                before = last.get("service") if self.clicking(v) or last.get("order") != CLICK else None
                put("service", pick(options["service"], v.get("service"), before, *(every if len(real) > 1 else real)))
            self.was_clicking = self.clicking(v)
        if v["service"] != self.service and v["service"] is not None:
            put("prefix", change_service(v["prefix"], self.service, v["service"]))
            self.service = v["service"]
        if key not in ("first", "step") and v["param"]:
            if v["service"] == ALL_SERVICES:
                put("first", u"01")             # and each service goes on after its own highest number
            else:
                put("first", next_first(self.names_of(v["param"]), v["prefix"], to_int(v["step"]) or 1,
                                        self.own_numbers(v)))
            self.offered = v["first"]
        v.setdefault("first", u"01")
        new.setdefault("first", v["first"])
        wrong = self.problem(v)
        return {"options": options, "values": new, "ok": wrong is None, "note": wrong or self.preview(v)}

    def problem(self, v):
        """Why the run can't start, or None."""
        n = len(self.targets(v))
        if not n:
            return u"There is nothing of this type to number."
        if not v["param"]:
            return (u"These parts have no {}. Pick what to write to.".format(self.wanted)
                    if self.params_of(self.scope(v)) else u"These parts have no text parameter that can be edited.")
        if v["service"] == ALL_SERVICES:
            if SERVICE_MARK.lower() not in v["prefix"].lower():
                return u"Keep {} in the prefix: each part's own service goes there.".format(SERVICE_MARK)
            for service in sorted(set(p.service for p in self.targets(v))):
                other = wrong_service(prefix_for(v["prefix"], service), service, self.known)
                if other:
                    return u"{} can't be in the prefix: {} parts would get it too.".format(other, service)
        else:
            if SERVICE_MARK.lower() in v["prefix"].lower():
                return u"{} only works with Service set to {}.".format(SERVICE_MARK, ALL_SERVICES)
            other = wrong_service(v["prefix"], v["service"], self.known)
            if other:
                return u"{} is a different service. Only {} parts can be numbered.".format(other, v["service"])
        if not v["prefix"].strip():
            return u"Type a prefix."
        if v["prefix"][-1:].isdigit():
            return u"End the prefix with a dash or a letter, so its digits don't run into the number."
        if to_int(v["first"]) is None:
            return u"The first number must be a whole number, like 01."
        if not to_int(v["step"]):
            return u"The step must be 1 or more."
        return None

    def starts(self, v, leave_out):
        """The first name of each service in the run."""
        names, first, step = self.names_of(v["param"]), to_int(v["first"]), to_int(v["step"])
        out = []
        for service in sorted(set(p.service for p in self.targets(v))):
            prefix = prefix_for(v["prefix"], service)
            n = start_after(names, prefix, first, step, leave_out) if v["service"] == ALL_SERVICES else first
            out.append(make_name(prefix, n, len(v["first"].strip())))
        return u", ".join(out[:4]) + (u" and {} more".format(len(out) - 4) if len(out) > 4 else u"")

    def start_over(self, v):
        """The choices when every part of the run gets a new number: unless the user typed a first number,
        their present ones don't count."""
        if v["service"] == ALL_SERVICES or v["first"] != self.offered:
            return v
        first = next_first(self.names_of(v["param"]), v["prefix"], to_int(v["step"]), set(p.id for p in self.targets(v)))
        return dict(v, first=first)

    def preview(self, v):
        first, step, width = to_int(v["first"]), to_int(v["step"]), len(v["first"].strip())
        n = len(self.targets(v))
        if v["service"] == ALL_SERVICES:
            line = u"Starts at " + self.starts(v, self.own_numbers(v))
        else:
            line = u", ".join(make_name(v["prefix"], first + i * step, width)
                              for i in range(3 if self.clicking(v) else min(3, n)))
        return u"{}\n{} part{} {}".format(line, n, u"" if n == 1 else u"s",
                                          u"selected" if self.batch else u"in this view")


class Counter(object):
    """Hands out the names of a run. used: {number: [ids]} already in the model; when keep is True those
    numbers are skipped (and remembered in skipped)."""
    def __init__(self, prefix, first, step, used, keep=True):
        self.prefix, self.step, self.width = prefix, to_int(step), len(first.strip())
        self.n, self.used, self.keep = to_int(first), used, keep
        self.skipped = []
        self._settle()

    def _settle(self):
        while self.keep and self.n in self.used:
            self.skipped.append(self.n)
            self.n += self.step

    def name(self, n=None):
        return make_name(self.prefix, self.n if n is None else n, self.width)

    def advance(self):
        self.n += self.step
        self._settle()

    def back_to(self, n):
        """After a number was taken back: hand it out again."""
        self.n = n
        self.skipped = [k for k in self.skipped if k < n]


def leftovers(names, prefix, mine):
    """{number: [ids]} of parts outside this run (mine: the ids it numbered) that hold a number it gave out."""
    given = set(number_in(names.get(i), prefix) for i in mine)
    return dict((n, ids) for n, ids in used_numbers(names, prefix, mine).items() if n in given)
