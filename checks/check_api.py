"""Check the CI Tools scripts against the Revit API of every supported version.

Usage:  python checks/check_api.py <api-dir> <script.py>...
<api-dir> holds api-<year>.json files written by `PyCheck api-dump` (see fetch_api.sh).

Two kinds of finding:
  ERROR  DB.X / DB.X.Y / an `from Autodesk.Revit... import X` that does not exist in a
         supported version, outside any try/except block, or in no version at all.
         Fails the check.
  NOTE   An attribute (`.Name`) of a commonly used Revit class that exists in some supported
         versions but not others (ElementId.Value, for example). Not a failure: the scripts
         often guard these with try/except, which the note reports.
Runs on CPython 3; it only tokenizes the scripts, it never runs them.
"""
import io
import json
import os
import re
import sys
import tokenize

ROOTS = {"DB": "Autodesk.Revit.DB", "UI": "Autodesk.Revit.UI"}
# Classes whose members are checked for version differences on any `.Name` in a script.
WATCHED = [
    "DB.Element", "DB.ElementId", "DB.Document", "DB.Parameter", "DB.Connector", "DB.ConnectorManager",
    "DB.FabricationPart", "DB.FabricationConfiguration", "DB.FabricationService",
    "DB.FabricationServiceButton", "DB.FabricationConnectorInfo", "DB.MEPSystem",
    "DB.LocationCurve", "DB.Transaction", "DB.SubTransaction", "DB.TransactionGroup",
    "UI.UIDocument", "UI.Selection.Selection",
]


def load_api(api_dir):
    api = {}
    for name in sorted(os.listdir(api_dir)):
        m = re.match(r"api-(\d{4})\.json$", name)
        if m:
            with open(os.path.join(api_dir, name)) as f:
                api[m.group(1)] = {t: set(ms) for t, ms in json.load(f).items()}
    if not api:
        sys.exit("no api-<year>.json files in " + api_dir)
    return api


def full(name):
    head, _, rest = name.partition(".")
    return ROOTS[head] + ("." + rest if rest else "")


def namespaces(types):
    out = set()
    for t in types:
        parts = t.split("+")[0].split(".")
        for i in range(1, len(parts)):
            out.add(".".join(parts[:i]))
    return out


def in_try(lines, lineno):
    """True when line `lineno` (1-based) sits in a try: or except block (indentation heuristic)."""
    line = lines[lineno - 1]
    indent = len(line) - len(line.lstrip())
    for prev in reversed(lines[:lineno - 1]):
        s = prev.strip()
        if not s or s.startswith("#"):
            continue
        pi = len(prev) - len(prev.lstrip())
        if pi < indent:
            if s.startswith(("try:", "except")):
                return True
            if s.startswith(("def ", "class ")):
                return False
            indent = pi
    return False


def tokens(text):
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in (tokenize.NAME, tokenize.OP):
                out.append((tok.type, tok.string, tok.start[0]))
    except (tokenize.TokenError, IndentationError, SyntaxError) as e:
        print("WARN  could not tokenize fully: {}".format(e))
    return out


def check_file(path, api, years):
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    lines = text.splitlines()
    toks = tokens(text)
    errors, notes = [], set()
    ns = {y: namespaces(api[y]) for y in years}

    def report_missing(lineno, what, missing):
        # Missing in every version = dead code even inside try, so it is always an error.
        if len(missing) == len(years):
            errors.append((lineno, "{} does not exist in any supported Revit version".format(what)))
            return
        where = "inside try" if in_try(lines, lineno) else "not guarded"
        entry = (lineno, "{} is missing in Revit {} ({})".format(what, ", ".join(missing), where))
        (notes.add(entry) if where == "inside try" else errors.append(entry))

    # 1. DB.X.Y chains
    i = 0
    while i < len(toks):
        typ, s, ln = toks[i]
        prev = toks[i - 1][1] if i else ""
        if typ == tokenize.NAME and s in ROOTS and prev != "." and i + 2 < len(toks) and toks[i + 1][1] == ".":
            chain = [s]
            j = i + 1
            while j + 1 < len(toks) and toks[j][1] == "." and toks[j + 1][0] == tokenize.NAME:
                chain.append(toks[j + 1][1])
                j += 2
            check_chain(chain, ln, api, years, ns, report_missing)
            i = j
            continue
        i += 1

    # 2. from Autodesk.Revit.X import a, b
    for m in re.finditer(r"^[ \t]*from[ \t]+(Autodesk\.Revit[\w.]*)[ \t]+import[ \t]+(\([^)]*\)|[\w \t,]+)", text, re.M):
        ln = text.count("\n", 0, m.start()) + 1
        for name in re.findall(r"\w+", m.group(2)):
            missing = [y for y in years if m.group(1) + "." + name not in api[y]]
            if missing:
                report_missing(ln, "{}.{}".format(m.group(1), name), missing)

    # 3. version-dependent members of watched classes
    attrs = {}
    for k in range(1, len(toks)):
        if toks[k - 1][1] == "." and toks[k][0] == tokenize.NAME:
            attrs.setdefault(toks[k][1], toks[k][2])
    for cls in WATCHED:
        t = full(cls)
        for name, ln in attrs.items():
            have = [y for y in years if t in api[y] and name in api[y][t]]
            if have and len(have) < len(years):
                missing = [y for y in years if y not in have]
                guard = "inside try" if in_try(lines, ln) else "not guarded"
                notes.add((ln, "{}.{} exists only in Revit {}; missing in {} (first use, {})".format(
                    cls, name, ", ".join(have), ", ".join(missing), guard)))
    return errors, sorted(notes)


def suggest(api, years, short):
    """Where a missing DB/UI type really lives, e.g. DB.Fabrication.FabricationPartJustification."""
    hits = sorted(t for t in api[years[-1]] if t.rsplit(".", 1)[-1] == short and "+" not in t)
    return " (it is " + " / ".join(hits) + ")" if hits else ""


def check_chain(chain, ln, api, years, ns, report_missing):
    missing_type, missing_member, label = [], [], None
    for y in years:
        name = ROOTS[chain[0]]
        k = 1
        while k < len(chain) and name + "." + chain[k] in ns[y] and name + "." + chain[k] not in api[y]:
            name += "." + chain[k]
            k += 1
        if k >= len(chain):
            continue
        t = name + "." + chain[k]
        if t not in api[y]:
            missing_type.append(y)
            label = ".".join(chain[:k + 1]) + suggest(api, years, chain[k])
            continue
        if k + 1 < len(chain) and chain[k + 1] not in api[y][t]:
            missing_member.append(y)
            label = ".".join(chain[:k + 2])
    if missing_type or missing_member:
        report_missing(ln, label, sorted(set(missing_type + missing_member)))


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    api = load_api(sys.argv[1])
    years = sorted(api)
    print("Revit API versions checked: " + ", ".join(years))
    total_errors = 0
    for path in sys.argv[2:]:
        errors, notes = check_file(path, api, years)
        total_errors += len(errors)
        print("\n{}  ({} errors, {} notes)".format(path, len(errors), len(notes)))
        for ln, msg in errors:
            print("  ERROR line {}: {}".format(ln, msg))
        for ln, msg in notes:
            print("  NOTE  line {}: {}".format(ln, msg))
    print("\n{} error(s)".format(total_errors))
    return 1 if total_errors else 0


if __name__ == "__main__":
    sys.exit(main())
