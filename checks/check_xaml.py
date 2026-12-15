"""Checks the WPF windows written inline in CI Tools scripts (NAME_XAML = u\"\"\"...\"\"\"): the XAML must be
well-formed and every event handler it names must exist as a method in the script.
WPF itself can't run here, so this catches typos before Chris opens the window in Revit.
Usage: python checks/check_xaml.py <script.py>..."""
import re
import sys
import xml.dom.minidom

EVENTS = r"(?:Click|Checked|Unchecked|SelectionChanged|TextChanged|KeyDown|KeyUp|MouseDoubleClick|Loaded|Closing)"
bad = 0
for path in sys.argv[1:]:
    text = open(path, encoding="utf-8").read()
    for name, xaml in re.findall(r'(\w+_XAML) = u?"""(.*?)"""', text, re.S):
        try:
            xml.dom.minidom.parseString(xaml.strip().encode("utf-8"))
        except Exception as ex:
            print("ERROR {} {}: XAML isn't well-formed: {}".format(path, name, ex))
            bad += 1
            continue
        for h in sorted(set(re.findall(EVENTS + r'="(\w+)"', xaml))):
            if not re.search(r"def {}\(self".format(h), text):
                print("ERROR {} {}: handler {} isn't defined".format(path, name, h))
                bad += 1
        print("OK    {} {}".format(path, name))
sys.exit(1 if bad else 0)
