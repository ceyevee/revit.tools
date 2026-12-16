# -*- coding: utf-8 -*-
"""Valve list logic for Swap Valve's picker window: catalog, recent valves, same-system filter, search.
Pure Python (no Revit, no WPF), so the cloud checks can test it on IronPython 2.7 and CPython 3.
The Swap Valve script fills the catalog from the fab config and draws the window."""
import io
import json
import os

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
    """'Mechanical Piping: HHWS (CU Soldered Nibco)' -> 'HHWS'. '' if it can't be told."""
    t = _u(service_name or u"")
    if u":" in t:
        t = t.split(u":", 1)[1]
    t = t.strip()
    return t.split(u" ")[0].strip().upper() if t else u""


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
    def __init__(self, entries):
        self.entries = list(entries)
        self.by_key = {}
        for e in self.entries:
            self.by_key.setdefault(e.key, e)
        self.services = []
        for e in self.entries:
            if e.service not in self.services:
                self.services.append(e.service)

    def find(self, saved):
        """The entry a saved recent item points to, or None if it isn't loaded in this model."""
        try:
            return self.by_key.get((_u(saved["service"]), _u(saved["palette"]), _u(saved["name"])))
        except Exception:
            return None

    def same_system_services(self, service):
        """Services of the same system as `service`, that one first, then by name."""
        sysname = system_of(service)
        others = sorted(s for s in self.services if s != service and sysname and system_of(s) == sysname)
        return ([service] if service in self.services else []) + others


def matches(entry, query):
    """True when every word of the query is in the name, palette or service (any case)."""
    words = [w for w in _u(query or u"").lower().split() if w]
    if not words:
        return True
    hay = u" ".join([entry.name, entry.palette, entry.service]).lower()
    return all(w in hay for w in words)


def rows(catalog, recent, service_choice, current_system, query=u"", valves_only=True):
    """What the list shows, top to bottom: [(text, entry or None for a header)].
    recent: list of saved dicts, newest first. service_choice: a service name or ALL_SERVICES.
    Recent valves show when they are in the same system (all of them with ALL_SERVICES)."""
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
            out.append((u"{}{}    ({})".format(RECENT_MARK, e.name, e.service), e))
    if service_choice == ALL_SERVICES:
        services = list(catalog.services)
    else:
        services = [service_choice] if service_choice in catalog.services else []
    for svc in services:
        part = [e for e in catalog.entries
                if e.service == svc and (e.is_valve or not valves_only) and matches(e, query)]
        if not part:
            continue
        part.sort(key=lambda e: (e.name.lower(), e.palette.lower()))
        if len(services) > 1:
            out.append((HEADER_SERVICE.format(svc), None))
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


def last_valve(catalog, recent, system=None):
    """The newest recent valve that is loaded in this model (for Shift+click), or None.
    With system: the newest one of that system."""
    for saved in recent or []:
        e = catalog.find(saved)
        if e is not None and (not system or e.system == system):
            return e
    return None
