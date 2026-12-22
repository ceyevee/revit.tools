# -*- coding: utf-8 -*-
"""Ribbon layout check for the CI Tools extension (no Revit needed).

- A bundle.yaml `layout:` list hides every child it doesn't name (pyRevit only builds listed items),
  so every tab/panel/pulldown with a layout must list all of its children.
- Every button and pulldown needs a bundle.yaml with a title and a 96x96 icon.png.
- Every button's tooltip starts with "Build <number>.", so Chris can hover to see that an update arrived. It must
  match BUILD (or TEST_BUILD) in script.py when there is one, and change whenever script.py changes since main.

Usage: python3 checks/check_ribbon.py [extension root]
"""
import os
import re
import struct
import subprocess
import sys

CONTAINERS = (".tab", ".panel", ".pulldown", ".splitbutton", ".splitpushbutton", ".stack")
BUTTONS = (".pushbutton", ".pulldown", ".splitbutton", ".splitpushbutton", ".urlbutton",
           ".smartbutton", ".linkbutton", ".invokebutton", ".panelbutton")
COMPONENTS = CONTAINERS + BUTTONS


def ext_of(name):
    return os.path.splitext(name)[1].lower()


def read_yaml_list(path, key):
    """Items of a top-level `key:` list in a simple bundle.yaml (None if the key is absent)."""
    items, inside = None, False
    with open(path, encoding="utf-8") as f:
        for line in f:
            raw = line.rstrip("\n")
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            if not raw.startswith((" ", "\t", "-")):
                inside = raw.split(":", 1)[0].strip() == key
                if inside:
                    items = []
                continue
            if inside and raw.strip().startswith("- "):
                items.append(raw.strip()[2:].strip().strip("'\""))
    return items


def read_yaml_value(path, key):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith(key + ":"):
                return line.split(":", 1)[1].strip()
    return None


def git(root, *args):
    try:
        return subprocess.check_output(("git", "-C", root) + args, stderr=subprocess.DEVNULL).decode("utf-8")
    except Exception:
        return None


def tooltip_build(text):
    """The number in a bundle.yaml whose tooltip starts with 'Build <number>.', else None."""
    m = re.search(r"^tooltip:\s*(?:[>|][+-]?\s*)?Build (\d+(?:\.\d+)*)\.\s", text or "", re.M)
    return m.group(1) if m else None


def build_errors(root, rel, bundle, base):
    """base: the commit this branch left main at, or None when there is nothing to compare with."""
    with open(bundle, encoding="utf-8") as f:
        shown = tooltip_build(f.read())
    if shown is None:
        return ["{}: the tooltip must start with 'Build <number>.'".format(rel)]
    script = os.path.join(os.path.dirname(bundle), "script.py")
    if not os.path.isfile(script):
        return []
    with open(script, encoding="utf-8") as f:
        code = f.read()
    m = re.search(r"^(?:TEST_)?BUILD = [\"'](?:build |test )?(\d+(?:\.\d+)*)", code, re.M)
    if m and m.group(1) != shown:
        return ["{}: the tooltip says build {}, script.py says {}".format(rel, shown, m.group(1))]
    path = rel.replace(os.sep, "/")
    old = git(root, "show", "{}:{}/script.py".format(base, path)) if base else None
    was = tooltip_build(git(root, "show", "{}:{}/bundle.yaml".format(base, path))) if old is not None else None
    if was == shown and old.replace("\r\n", "\n") != code:
        return ["{}: script.py changed but the build is still {}".format(rel, shown)]
    return []


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def check(root):
    errors = []
    base = (git(root, "merge-base", "origin/main", "HEAD") or "").strip() or None
    tabs = [d for d in os.listdir(root) if ext_of(d) == ".tab"]
    if not tabs:
        errors.append("no .tab folder in " + root)
    for tab in tabs:
        for dirpath, dirnames, _files in os.walk(os.path.join(root, tab)):
            name = os.path.basename(dirpath)
            rel = os.path.relpath(dirpath, root)
            kind = ext_of(name)
            children = sorted(os.path.splitext(d)[0] for d in dirnames if ext_of(d) in COMPONENTS)
            bundle = os.path.join(dirpath, "bundle.yaml")
            if kind in CONTAINERS and os.path.isfile(bundle):
                layout = read_yaml_list(bundle, "layout")
                if layout is not None:
                    listed = [i.split("[", 1)[0].strip() for i in layout]
                    for c in children:
                        if c not in listed:
                            errors.append("{}: layout doesn't list '{}', so pyRevit would hide it".format(rel, c))
                    for i in listed:
                        if "---" in i or ">>>" in i:
                            continue
                        if i not in children:
                            errors.append("{}: layout lists '{}', which doesn't exist".format(rel, i))
            if kind in BUTTONS:
                if not os.path.isfile(bundle) or not read_yaml_value(bundle, "title"):
                    errors.append("{}: needs bundle.yaml with a title".format(rel))
                elif kind == ".pushbutton":
                    errors += build_errors(root, rel, bundle, base)
                icon = os.path.join(dirpath, "icon.png")
                size = png_size(icon) if os.path.isfile(icon) else None
                if size != (96, 96):
                    errors.append("{}: icon.png must be a 96x96 PNG (got {})".format(rel, size))
    return errors


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    errors = check(os.path.abspath(root))
    for e in errors:
        print("ERROR " + e)
    print("RIBBON {} ({} problem(s))".format("FAIL" if errors else "PASS", len(errors)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
