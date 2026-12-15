import ctypes
from ctypes import wintypes
import sys


def enable_dpi_awareness():
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def window_rect(window):
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        user32.GetWindowRect.restype = wintypes.BOOL
        handle = user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT, the Tk outer window
        rect = wintypes.RECT()
        if user32.GetWindowRect(handle, ctypes.byref(rect)):
            return {edge: getattr(rect, edge) for edge in ("left", "top", "right", "bottom")}
    x, y = window.winfo_rootx(), window.winfo_rooty()
    return {"left": x, "top": y, "right": x + window.winfo_width(), "bottom": y + window.winfo_height()}
