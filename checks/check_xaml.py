"""Checks the WPF windows written inline in CI Tools scripts (NAME_XAML = u\"\"\"...\"\"\"): the XAML must be
well-formed, every event handler it names must exist as a method in the script, and every control
name / style key the code looks up (c("name"), FindName("name"), FindResource("key")) must exist in
that file's XAML.
WPF itself can't run here, so this catches typos before Chris opens the window in Revit.
Usage: python checks/check_xaml.py <script.py>..."""
import re
import sys
import xml.dom.minidom

EVENTS = r"(?:Click|Checked|Unchecked|SelectionChanged|TextChanged|KeyDown|KeyUp|MouseDoubleClick|Loaded|Closing)"
bad = 0
for path in sys.argv[1:]:
    text = open(path, encoding="utf-8").read()
    names, keys, found = set(), set(), False
    for name, xaml in re.findall(r'(\w+_XAML) = u?"""(.*?)"""', text, re.S):
        found = True
        try:
            xml.dom.minidom.parseString(xaml.strip().encode("utf-8"))
        except Exception as ex:
            print("ERROR {} {}: XAML isn't well-formed: {}".format(path, name, ex))
            bad += 1
            continue
        names.update(re.findall(r'x:Name="(\w+)"', xaml))
        keys.update(re.findall(r'x:Key="(\w+)"', xaml))
        for h in sorted(set(re.findall(EVENTS + r'="(\w+)"', xaml))):
            if not re.search(r"def {}\(self".format(h), text):
                print("ERROR {} {}: handler {} isn't defined".format(path, name, h))
                bad += 1
        print("OK    {} {}".format(path, name))
    if not found:
        continue
    code = re.sub(r'\w+_XAML = u?""".*?"""', "", text, flags=re.S)
    for n in sorted(set(re.findall(r'\b(?:c|FindName)\(u?"(\w+)"\)', code))):
        if n not in names:
            print("ERROR {}: the code looks up control {!r}, which no window names".format(path, n))
            bad += 1
    for k in sorted(set(re.findall(r'FindResource\(u?"(\w+)"\)', code)) | set(re.findall(r'style="(\w+)"', code))):
        if k not in keys:
            print("ERROR {}: the code uses style {!r}, which no window defines".format(path, k))
            bad += 1
sys.exit(1 if bad else 0)
