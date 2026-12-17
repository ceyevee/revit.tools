"""Stand-in for pyrevit.framework (System.Windows namespaces). The simulator never opens a WPF
window (the test hooks pick the valve), so these only need to import."""


class _NS(object):
    pass


Windows = _NS()
Controls = _NS()
Media = _NS()
