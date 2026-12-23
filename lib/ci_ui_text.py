# -*- coding: utf-8 -*-
"""CI Tools windows: the pure-Python half (colors, wording, search, placement math).
No Revit or WPF here, so checks/sim/test_ui.py can test it on IronPython and CPython.
The windows themselves are in ci_ui.py."""

VERSION = "CI Tools 2026.12.18"      # shown in the gray footer when a tool has no build number

# Palette (matches the ribbon icons and the Swap Valve window)
BLUE = "#1F74C8"        # accent: primary buttons, focus, links
ORANGE = "#E07B24"      # accent for Dev tools
RED = "#D93A2B"         # the "CI" badge, errors
AMBER = "#C98A12"       # warnings
GREEN = "#2E8B57"       # done
INK = "#1D2330"         # main text
TEXT = "#333B48"        # body text
MUTED = "#6B7585"       # second lines, hints
FAINT = "#9AA3B0"       # footer
LINE = "#E4E7EC"        # separators
CHIP = "#EEF1F5"        # neutral chip / hover
SELECT = "#EEF5FC"      # highlighted row

# kind -> (icon glyph, icon color, soft background, text color for badges)
KINDS = {
    "ok": (u"\u2713", GREEN, "#E3F2EA", "#1F6B42"),
    "warn": (u"!", AMBER, "#FBF1DC", "#9A6A0B"),
    "err": (u"\u2715", RED, "#FDE8E6", RED),
    "info": (u"i", BLUE, SELECT, BLUE),
    "ask": (u"?", BLUE, SELECT, BLUE),
}
TOAST_SECONDS = 4.0


def kind(k):
    """A known kind name ('ok', 'warn', 'err', 'info', 'ask'); anything else counts as 'info'."""
    return k if k in KINDS else "info"


def accent(dev):
    return ORANGE if dev else BLUE


def badge_color(dev):
    return ORANGE if dev else RED


def split_message(msg, body=None):
    """(head, body): the first line of msg is the bold heading, the rest the details.
    When body is given, msg is the heading as is."""
    msg = msg or u""
    if body is not None:
        return msg.strip(), (body or u"").strip()
    lines = msg.strip().split(u"\n")
    return lines[0].strip(), u"\n".join(lines[1:]).strip()


def footer(build):
    """The small gray text in a window's bottom left: a tool's own build number, else VERSION.
    'build 22.6 (what changed)' -> 'build 22.6'."""
    b = (build or u"").strip()
    if not b:
        return VERSION
    if u" (" in b:
        b = b[:b.index(u" (")]
    return b


def toast_seconds(k, seconds=None):
    """How long a toast stays: done/info close themselves; warnings and errors stay until clicked (None)."""
    if seconds is not None:
        return seconds if seconds > 0 else None
    return None if kind(k) in ("warn", "err") else TOAST_SECONDS


def label_of(item):
    try:
        return item if isinstance(item, basestring) else unicode(item)
    except NameError:                       # CPython 3
        return item if isinstance(item, str) else str(item)


def matches(query, *texts):
    """Every word of the query is somewhere in the texts (case ignored). Empty query matches all."""
    words = (query or u"").lower().split()
    hay = u" ".join(t or u"" for t in texts).lower()
    return all(w in hay for w in words)


def filter_items(entries, query, hints=False):
    """entries: [(label, hint, item)] -> the ones whose label matches the query. The gray hint line
    (often the service) is searched only with hints=True: "nibco" finds Nibco valves, not every valve
    in a "... Nibco" service."""
    return [e for e in entries if matches(query, e[0], e[1] if hints else u"")]


def bar_parts(prompt, count, last, verb=u"swapped"):
    """The click-mode bar's texts: (prompt, count text or '', last text or '')."""
    c = u"{}".format(count) if count else u""
    l = u"{} \u00b7 last: {}".format(verb, last) if last else (u"done" if count else u"")
    return prompt or u"", c, l


def check_rows(rows):
    """Cleans the rows of a "Check These" list. Each row: kind ('err' or 'warn'), badge (short caps
    text), title, detail, ids (element ids, ints)."""
    out = []
    for r in rows or []:
        out.append({
            "kind": kind(r.get("kind") or "warn"),
            "badge": (r.get("badge") or u"CHECK").upper(),
            "title": r.get("title") or u"",
            "detail": r.get("detail") or u"",
            "ids": [n for n in (r.get("ids") or []) if n is not None],
        })
    return out


def check_chips(rows):
    """Counts per badge, in first-seen order: [(u'1 left open', 'err'), ...]."""
    order, counts, kinds = [], {}, {}
    for r in rows:
        b = r["badge"]
        if b not in counts:
            order.append(b)
            counts[b] = 0
            kinds[b] = r["kind"]
        counts[b] += 1
    return [(u"{} {}".format(counts[b], b.lower()), kinds[b]) for b in order]


def check_lines(rows, link):
    """The plain fallback of a "Check These" list: one markdown line per row; link(ids) makes a
    clickable select-and-zoom link."""
    out = []
    for r in rows:
        out.append(u"- **{}:** {}{} {}".format(
            r["badge"].capitalize(), r["title"], u" ({})".format(r["detail"]) if r["detail"] else u"",
            link(r["ids"]) if r["ids"] else u""))
    return out


def place(rect, size, where, margin=16):
    """Where to put a small window (left, top), all in screen units.
    rect: (left, top, right, bottom) of the Revit window or view; size: (width, height).
    where: 'bottom-right' (toasts: above Revit's status bar) or 'top-center' (the click bar)."""
    l, t, r, b = rect
    w, h = size
    if where == "top-center":
        return l + max(0, (r - l - w) / 2.0), t + margin
    return max(l, r - w - margin), max(t, b - h - margin - 30)
