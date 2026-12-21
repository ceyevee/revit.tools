# -*- coding: utf-8 -*-
"""Valve list logic for Swap Valve's picker window: catalog, recent valves, same-system filter, search.
Pure Python (no Revit, no WPF), so the cloud checks can test it on IronPython 2.7 and CPython 3.
The Swap Valve script fills the catalog from the fab config and draws the window."""
import io
import json
import os
import re

RECENT_MAX = 10
VALVE_WORD = "valve"            # palette or button name contains this -> it's a valve
ALL_SERVICES = u"<< All services (any system) >>"
RECENT_MARK = u"★ "        # star in front of recent valves
HEADER_RECENT = u"── Recent ──"
HEADER_SERVICE = u"── {} ──"


def _u(v):
    try:
        return unicode(v)
    except NameError:
        return str(v)


def system_of(service_name):
    """'Mechanical Piping: HHWS (CU Soldered Nibco)' -> 'HHWS'. '' if it can't be told.
    The whole first word, so 'DHWR (...)' is DHWR and never DHW: compare systems with ==."""
    t = _u(service_name or u"")
    if u":" in t:
        t = t.split(u":", 1)[1]
    t = t.replace(u"(", u" ").strip()
    return t.split()[0].strip().upper() if t else u""


def short_name(service_name):
    """'Mechanical Piping: HHWS (CU Soldered Nibco)' -> 'HHWS (CU Soldered Nibco)' (what a part's
    ServiceName shows in Revit)."""
    t = _u(service_name or u"")
    return t.split(u":", 1)[1].strip() if u":" in t else t.strip()


def same_service(a, b):
    """True when two service names are the same service, full ('Group: name') or short."""
    return bool(a) and bool(b) and short_name(a) == short_name(b)


class Entry(object):
    """One fab button the picker can show."""
    def __init__(self, service, palette, name, palette_index=-1, button_index=-1, button=None):
        self.service = _u(service)
        self.palette = _u(palette)
        self.name = _u(name)
        self.palette_index = palette_index
        self.button_index = button_index
        self.button = button
        self.system = system_of(service)
        self.is_valve = VALVE_WORD in (self.palette + u" " + self.name).lower()

    @property
    def key(self):
        return (self.service, self.palette, self.name)

    @property
    def label(self):
        """Same text as the old list: 'service | palette > name'."""
        return u"{} | {} > {}".format(self.service, self.palette, self.name)

    def to_json(self):
        return {"service": self.service, "palette": self.palette, "name": self.name,
                "pi": self.palette_index, "bi": self.button_index}


class Catalog(object):
    """The buttons the window can show. services: every loaded service name (in config order),
    even ones whose buttons aren't read yet; read_systems() reads them a system at a time."""
    def __init__(self, entries, services=None):
        self.entries = []
        self.by_key = {}
        self.services = [_u(x) for x in services] if services is not None else []
        self.add(entries)

    def add(self, entries):
        for e in entries:
            if e.key in self.by_key:
                continue
            self.by_key[e.key] = e
            self.entries.append(e)
            if e.service not in self.services:
                self.services.append(e.service)

    def find(self, saved):
        """The entry a saved recent item points to, or None if it isn't loaded in this model."""
        try:
            return self.by_key.get((_u(saved["service"]), _u(saved["palette"]), _u(saved["name"])))
        except Exception:
            return None

    def services_of(self, system):
        """Every service of this system (exact system word, so DHW never lists DHWR)."""
        system = _u(system or u"").strip().upper()
        return [x for x in self.services if system and system_of(x) == system]

    def same_system_services(self, service, system=None):
        """Services of the same system as `service`, that one first, then by name. `service` may be
        the short name a part shows; system (e.g. from eM_Service Abbreviation) wins when given."""
        full = None
        for x in self.services:
            if same_service(x, service):
                full = x
                break
        sysname = _u(system or u"").strip().upper() or system_of(service)
        others = sorted(x for x in self.services_of(sysname) if x != full)
        return ([full] if full is not None else []) + others


def matches(entry, query):
    """True when every word of the query is in the valve's name or palette (any case).
    Never the service name: 'Nibco' must find Nibco valves, not every valve of a Nibco service."""
    words = [w for w in _u(query or u"").lower().split() if w]
    if not words:
        return True
    hay = u" ".join([entry.name, entry.palette]).lower()
    return all(w in hay for w in words)


def rows(catalog, recent, service_choice, current_system, query=u"", valves_only=True, search_services=None):
    """What the list shows, top to bottom: [(text, entry or None for a header)].
    recent: list of saved dicts, newest first. service_choice: a service name or ALL_SERVICES.
    Recent valves show when they are in the same system (all of them with ALL_SERVICES).
    While something is typed, every service in search_services (the window's service list) is
    searched too, the chosen one first. Every service gets a header."""
    out = []
    seen = set()
    rec = []
    for saved in recent or []:
        e = catalog.find(saved)
        if e is None or e.key in seen:
            continue
        if service_choice != ALL_SERVICES and current_system and e.system != current_system:
            continue
        if not matches(e, query):
            continue
        seen.add(e.key)
        rec.append(e)
    if rec:
        out.append((HEADER_RECENT, None))
        for e in rec:
            out.append((u"{}{}    ({})".format(RECENT_MARK, e.name, short_name(e.service)), e))
    for svc, part in service_groups(catalog, service_choice, query, valves_only, search_services):
        out.append((HEADER_SERVICE.format(short_name(svc)), None))
        for e in part:
            out.append((u"{}    [{}]".format(e.name, e.palette), e))
    # the list control needs unique texts
    used = {}
    final = []
    for text, e in out:
        n = used.get(text, 0) + 1
        used[text] = n
        final.append((text if n == 1 else u"{}  ({})".format(text, n), e))
    return final


def searched_services(catalog, service_choice, query=u"", search_services=None):
    """The services the list draws from: every service for ALL_SERVICES; the chosen one when
    nothing is typed; the chosen one first, then the rest of search_services, while typing."""
    if service_choice == ALL_SERVICES:
        return list(catalog.services)
    services = [service_choice] if service_choice in catalog.services else []
    if _u(query or u"").strip():
        for svc in search_services or []:
            if svc != ALL_SERVICES and svc in catalog.services and svc not in services:
                services.append(svc)
    return services


def service_groups(catalog, service_choice, query=u"", valves_only=True, search_services=None):
    """[(service, [entries sorted by name])] for the services searched, empty ones left out."""
    groups = []
    for svc in searched_services(catalog, service_choice, query, search_services):
        part = [e for e in catalog.entries
                if e.service == svc and (e.is_valve or not valves_only) and matches(e, query)]
        if part:
            part.sort(key=lambda e: (e.name.lower(), e.palette.lower()))
            groups.append((svc, part))
    return groups


def count_text(catalog, service_choice, query=u"", valves_only=True, search_services=None):
    """'7 valves', or '5 of 21 valves' while something is typed (21 = all in the services searched)."""
    word = u"valves" if valves_only else u"parts"
    shown = sum(len(p) for _, p in service_groups(catalog, service_choice, query, valves_only, search_services))
    if not _u(query or u"").strip():
        return u"{} {}".format(shown, word)
    services = searched_services(catalog, service_choice, query, search_services)
    total = sum(1 for e in catalog.entries if e.service in services and (e.is_valve or not valves_only))
    return u"{} of {} {}".format(shown, total, word)


SCHEDULE_TITLES = (u"Model", u"Manufacturer", u"Type", u"Service", u"Palette")
SCHEDULE_WIDTHS = (13, 17, 31, 27, 12)
# Only split known standalone catalog tokens. Never derive a brand from a service name.
_BRANDS = (u"Nibco", u"Milwaukee", u"Apollo", u"Aquanomix", u"Viega")
_MODEL = re.compile(r"^(?:ML[0-9]{3}[A-Z]?|UPBA[0-9]{3}|BA-[0-9]{3}|LD-[0-9]{4}|"
                    r"AX2WV|77-200|(?:PC|T|S)-585-70|GD-4765|T-480-Y|VIC-300|No[.]2973)$", re.I)


def schedule_cells(entry):
    """Display only. Preserve ambiguous text, sizes, end types and the original catalog key."""
    name = entry.name
    words = name.split()
    dash = u"\u2014"
    brand = model = dash
    if words and words[0].lower() in [b.lower() for b in _BRANDS]:
        brand = words.pop(0)
    models = [w for w in words if _MODEL.match(w)]
    if len(models) == 1:
        model = models[0]
        words.remove(model)
    kind = u" ".join(words) if model != dash or brand != dash else name
    return (model, brand, kind or name, short_name(entry.service), entry.palette or dash)


def layout(row_list):
    """The window's view of rows(): a list of dicts, one per row, same order and length.
    header: {"kind": "header", "title", "count"}; valve: {"kind": "item", "name", "sub", "entry", "recent"}."""
    out = []
    head = None
    for text, e in row_list:
        if e is None:
            if text == HEADER_RECENT:
                title = u"RECENT"
            else:
                title = text.replace(u"── ", u"").replace(u" ──", u"").upper()
            head = {"kind": "header", "title": title, "count": 0, "recent_group": text == HEADER_RECENT}
            out.append(head)
            continue
        recent = text.startswith(RECENT_MARK)
        sub = u"{}  ·  {}".format(short_name(e.service), e.palette) if recent else e.palette
        out.append({"kind": "item", "name": e.name, "sub": sub, "entry": e, "recent": recent})
        if head is not None:
            head["count"] += 1
    return out


# ---- recent valves, remembered between sessions -----------------------------------------
def recent_path():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "CI Tools", "SwapValve recent.json")


def load_recent(path=None):
    path = path or recent_path()
    try:
        if os.path.isfile(path):
            data = json.loads(io.open(path, encoding="utf-8").read())
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict) and "service" in d and "name" in d]
    except Exception:
        pass
    return []


def add_recent(recent, entry, limit=RECENT_MAX):
    """New list with entry first, no duplicates, at most `limit` long."""
    item = entry.to_json()
    key = (item["service"], item["palette"], item["name"])
    out = [item]
    for d in recent or []:
        try:
            if (_u(d["service"]), _u(d.get("palette", u"")), _u(d["name"])) == key:
                continue
        except Exception:
            continue
        out.append(d)
    return out[:limit]


def save_recent(recent, path=None):
    path = path or recent_path()
    try:
        folder = os.path.dirname(path)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        f = open(path, "wb")
        try:
            f.write(json.dumps(recent, indent=1, ensure_ascii=False).encode("utf-8"))
        finally:
            f.close()
        return True
    except Exception:
        return False
