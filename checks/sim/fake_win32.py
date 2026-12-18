# -*- coding: utf-8 -*-
"""A tiny stand-in for the Windows desktop, for keyboard/focus code that only misbehaves in Revit.

Real Windows delivers a key press (keybd_event, SendKeys) to whatever window is in the FOREGROUND,
not to the window you meant. Build 22.6's Done button pressed Esc while our own click-mode bar could be
the foreground window, so the Esc never reached Revit and click mode never ended. This model keeps
that rule so tests can see where a key really lands.

    desk = Desktop({1001: "Revit", 2002: "CI Tools bar"}, foreground=2002)
    sys.modules["ctypes"] = desk.ctypes()     # code under test does `import ctypes`
    ... run the code ...
    desk.keys -> [(0x1B, 1001)]               # Esc went to Revit

Runs on CPython 3 and IronPython 2.7. Not Windows: it only models where keys go."""


class IntPtr(object):
    """System.IntPtr stand-in (what uiapp.MainWindowHandle returns)."""

    def __init__(self, value):
        self.value = value

    def ToInt64(self):
        return self.value

    def __eq__(self, other):
        return getattr(other, "value", other) == self.value

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash(self.value)


class Desktop(object):
    VK_ESCAPE = 0x1B
    KEYUP = 2

    def __init__(self, windows, foreground):
        self.windows = dict(windows)      # hwnd -> name
        self.foreground = foreground
        self.keys = []                    # (virtual key, hwnd it was delivered to)

    def name(self, hwnd):
        return self.windows.get(hwnd, "nothing")

    def set_foreground(self, hwnd):
        if hwnd not in self.windows:
            return 0
        self.foreground = hwnd
        return 1

    def press(self, vk):
        self.keys.append((vk, self.foreground))

    def ctypes(self):
        """A module-like object standing in for ctypes (windll.user32 + c_void_p)."""
        desk = self

        class c_void_p(object):
            def __init__(self, value=None):
                self.value = value

        class User32(object):
            def SetForegroundWindow(self, p):
                return desk.set_foreground(getattr(p, "value", p))

            def keybd_event(self, vk, scan, flags, extra):
                if not flags & desk.KEYUP:
                    desk.press(vk)

            def GetForegroundWindow(self):
                return desk.foreground

        class WinDll(object):
            user32 = User32()

        class Module(object):
            pass

        m = Module()
        m.windll = WinDll()
        m.c_void_p = c_void_p
        return m
