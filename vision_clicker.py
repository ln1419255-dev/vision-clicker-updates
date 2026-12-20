import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

APP_VERSION = "0.2.9"
APP_TITLE = "VISION CLICKER"
UPDATE_ASSET_NAME = "VisionClicker_update.zip"
UPDATE_CONFIG_FILE = "vision_clicker_update.json"
DEFAULT_UPDATE_OWNER = "ln1419255-dev"
DEFAULT_UPDATE_REPO = "vision-clicker-updates"
CONFIG_FILE = "vision_clicker_config.json"

TARGET_MODE_FULLSCREEN = "Toàn màn hình"
TARGET_MODE_SELECTED = "Ứng dụng được chọn"
TARGET_MODE_MONITOR = "Theo dõi cửa sổ"
TARGET_MODES = (TARGET_MODE_FULLSCREEN, TARGET_MODE_SELECTED, TARGET_MODE_MONITOR)

COORD_MODE_SCREEN = "Tọa độ màn hình"
COORD_MODE_RELATIVE = "Tọa độ tương đối với cửa sổ"
COORD_MODES = (COORD_MODE_SCREEN, COORD_MODE_RELATIVE)

try:
    import pyautogui
except ImportError:
    pyautogui = None


def _version_key(version_text):
    """Convert a version such as v0.2.8 into a comparable numeric tuple."""
    numbers = re.findall(r"\d+", str(version_text))
    return tuple(int(part) for part in numbers) if numbers else (0,)


def enable_windows_dpi_awareness():
    """Enable per-monitor DPI awareness on Windows 10/11 when available."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return True
        if hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware.argtypes = []
            user32.SetProcessDPIAware.restype = ctypes.c_bool
            return bool(user32.SetProcessDPIAware())
    except Exception:
        return False
    return False


# =============================================================================
# 1. WINDOW MANAGER (Win32 enumeration, validation, DPI & multi-monitor bounds)
# =============================================================================

class WindowManager:
    """Safe 64-bit Win32 window inspection and virtual screen management."""

    EXCLUDED_CLASSES = {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Progman",
        "WorkerW",
        "Windows.UI.Core.CoreWindow",
    }
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    GA_ROOT = 2
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79

    def __init__(self, own_pid=None):
        self.own_pid = int(own_pid if own_pid is not None else os.getpid())

    @staticmethod
    def _load_win32():
        if os.name != "nt":
            raise RuntimeError("Quản lý cửa sổ Windows chỉ hỗ trợ Windows 10/11.")
        import ctypes
        from ctypes import wintypes

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # Declare explicit 64-bit safe argtypes/restypes for every Win32 API used.
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        if hasattr(user32, "IsHungAppWindow"):
            user32.IsHungAppWindow.argtypes = [wintypes.HWND]
            user32.IsHungAppWindow.restype = wintypes.BOOL
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
        user32.ScreenToClient.restype = wintypes.BOOL
        user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
        user32.ClientToScreen.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.WindowFromPoint.argtypes = [POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        if hasattr(user32, "GetWindowLongPtrW"):
            user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        else:
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long

        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        return ctypes, wintypes, user32, kernel32, POINT, RECT

    @classmethod
    def _get_process_name(cls, kernel32, ctypes, wintypes, pid):
        if not pid:
            return ""
        handle = kernel32.OpenProcess(cls.PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(32768)
            path_buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                return os.path.basename(path_buf.value)
        finally:
            kernel32.CloseHandle(handle)
        return ""

    @staticmethod
    def _get_class_name(user32, ctypes, hwnd):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, len(buf))
        return buf.value

    @staticmethod
    def _get_title(user32, ctypes, hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(min(length + 1, 1024))
        user32.GetWindowTextW(hwnd, buf, len(buf))
        return buf.value.strip()

    @classmethod
    def _get_exstyle(cls, user32, hwnd):
        if hasattr(user32, "GetWindowLongPtrW"):
            return int(user32.GetWindowLongPtrW(hwnd, cls.GWL_EXSTYLE))
        return int(user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE))

    def get_virtual_screen_bounds(self):
        """Return (left, top, right, bottom) covering all connected monitors."""
        if os.name == "nt":
            try:
                _ctypes, _wintypes, user32, _kernel32, _POINT, _RECT = self._load_win32()
                vx = int(user32.GetSystemMetrics(self.SM_XVIRTUALSCREEN))
                vy = int(user32.GetSystemMetrics(self.SM_YVIRTUALSCREEN))
                vw = int(user32.GetSystemMetrics(self.SM_CXVIRTUALSCREEN))
                vh = int(user32.GetSystemMetrics(self.SM_CYVIRTUALSCREEN))
                if vw > 0 and vh > 0:
                    return (vx, vy, vx + vw, vy + vh)
            except Exception:
                pass
        if pyautogui is not None:
            w, h = pyautogui.size()
            return (0, 0, int(w), int(h))
        return (0, 0, 1920, 1080)

    def enumerate_windows(self):
        """Return interactive visible top-level windows with identity & state."""
        ctypes, wintypes, user32, kernel32, _POINT, RECT = self._load_win32()
        rows = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def enum_proc(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                title = self._get_title(user32, ctypes, hwnd)
                if not title:
                    return True
                class_name = self._get_class_name(user32, ctypes, hwnd)
                if class_name in self.EXCLUDED_CLASSES:
                    return True
                exstyle = self._get_exstyle(user32, hwnd)
                if exstyle & self.WS_EX_TOOLWINDOW:
                    return True

                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                pid_val = int(pid.value)
                if pid_val == self.own_pid:
                    return True

                is_minimized = bool(user32.IsIconic(hwnd))
                rect = RECT()
                bounds = None
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    w = int(rect.right - rect.left)
                    h = int(rect.bottom - rect.top)
                    if not is_minimized and (w < 40 or h < 40):
                        return True
                    bounds = [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]
                elif not is_minimized:
                    return True

                is_hung = False
                if hasattr(user32, "IsHungAppWindow"):
                    try:
                        is_hung = bool(user32.IsHungAppWindow(hwnd))
                    except Exception:
                        is_hung = False

                process = self._get_process_name(kernel32, ctypes, wintypes, pid_val)
                rows.append({
                    "hwnd": int(hwnd),
                    "pid": pid_val,
                    "title": title,
                    "process": process,
                    "class_name": class_name,
                    "rect": bounds,
                    "is_minimized": is_minimized,
                    "is_hung": is_hung,
                })
            except Exception:
                return True
            return True

        user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.EnumWindows(callback_type(enum_proc), 0)
        rows.sort(key=lambda item: (item["title"].lower(), item["process"].lower(), item["hwnd"]))
        return rows

    def get_window_state(self, target_window):
        """Return detailed live status dict for a selected target window."""
        if not target_window:
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "unselected",
                "rect": None,
            }
        if os.name != "nt":
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "not_found",
                "rect": None,
            }
        ctypes, wintypes, user32, _kernel32, _POINT, RECT = self._load_win32()
        raw_hwnd = int(target_window.get("hwnd") or 0)
        if raw_hwnd <= 0:
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "not_found",
                "rect": None,
            }
        hwnd = wintypes.HWND(raw_hwnd)
        if not user32.IsWindow(hwnd):
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "closed",
                "rect": None,
            }
        if not user32.IsWindowVisible(hwnd):
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "closed",
                "rect": None,
            }
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        expected_pid = int(target_window.get("pid") or -1)
        if expected_pid > 0 and int(pid.value) != expected_pid:
            # Handle was recycled by Windows for a different process.
            return {
                "exists": False,
                "foreground": False,
                "minimized": False,
                "hung": False,
                "status_code": "closed",
                "rect": None,
            }
        is_minimized = bool(user32.IsIconic(hwnd))
        is_hung = False
        if hasattr(user32, "IsHungAppWindow"):
            try:
                is_hung = bool(user32.IsHungAppWindow(hwnd))
            except Exception:
                is_hung = False
        fg_hwnd = user32.GetForegroundWindow()
        foreground = int(fg_hwnd or 0) == raw_hwnd

        rect = RECT()
        bounds = None
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            bounds = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

        if is_hung:
            code = "unresponsive"
        elif is_minimized:
            code = "minimized"
        else:
            code = "active"

        return {
            "exists": True,
            "foreground": foreground,
            "minimized": is_minimized,
            "hung": is_hung,
            "status_code": code,
            "rect": bounds,
        }

    def get_window_rect(self, target_window):
        if not target_window or os.name != "nt":
            return None
        ctypes, wintypes, user32, _kernel32, _POINT, RECT = self._load_win32()
        raw_hwnd = int(target_window.get("hwnd") or 0)
        if raw_hwnd <= 0:
            return None
        rect = RECT()
        if not user32.GetWindowRect(wintypes.HWND(raw_hwnd), ctypes.byref(rect)):
            return None
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

    def get_window_client_screen_rect(self, target_window):
        """Return screen-space (left, top, right, bottom) of window client area."""
        if not target_window or os.name != "nt":
            return None
        ctypes, wintypes, user32, _kernel32, POINT, RECT = self._load_win32()
        raw_hwnd = int(target_window.get("hwnd") or 0)
        if raw_hwnd <= 0:
            return None
        hwnd = wintypes.HWND(raw_hwnd)
        crect = RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(crect)):
            return self.get_window_rect(target_window)
        top_left = POINT(int(crect.left), int(crect.top))
        bottom_right = POINT(int(crect.right), int(crect.bottom))
        if not user32.ClientToScreen(hwnd, ctypes.byref(top_left)):
            return self.get_window_rect(target_window)
        if not user32.ClientToScreen(hwnd, ctypes.byref(bottom_right)):
            return self.get_window_rect(target_window)
        return (int(top_left.x), int(top_left.y), int(bottom_right.x), int(bottom_right.y))

    def describe_window_at_point(self, x, y):
        """Capture window/control identifiers and normalized client coordinates."""
        ctypes, wintypes, user32, kernel32, POINT, RECT = self._load_win32()
        point = POINT(int(x), int(y))
        control = user32.WindowFromPoint(point)
        if not control:
            return None
        root = user32.GetAncestor(control, self.GA_ROOT) or control
        root_rect = RECT()
        control_rect = RECT()
        if not user32.GetWindowRect(root, ctypes.byref(root_rect)):
            return None
        if not user32.GetWindowRect(control, ctypes.byref(control_rect)):
            control_rect = root_rect
        client_point = POINT(int(x), int(y))
        if not user32.ScreenToClient(control, ctypes.byref(client_point)):
            return None
        client_rect = RECT()
        if not user32.GetClientRect(control, ctypes.byref(client_rect)):
            return None
        client_width = max(1, int(client_rect.right - client_rect.left))
        client_height = max(1, int(client_rect.bottom - client_rect.top))

        title = self._get_title(user32, ctypes, root)
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
        process_name = self._get_process_name(kernel32, ctypes, wintypes, int(pid.value)).lower()
        return {
            "hwnd": int(root),
            "pid": int(pid.value),
            "title": title,
            "class": self._get_class_name(user32, ctypes, root),
            "process": process_name,
            "control_class": self._get_class_name(user32, ctypes, control),
            "control_rect": [
                int(control_rect.left - root_rect.left),
                int(control_rect.top - root_rect.top),
                int(control_rect.right - root_rect.left),
                int(control_rect.bottom - root_rect.top),
            ],
            "client_x": int(client_point.x),
            "client_y": int(client_point.y),
            "relative_x": max(0.0, min(1.0, float(client_point.x) / client_width)),
            "relative_y": max(0.0, min(1.0, float(client_point.y) / client_height)),
        }

    def resolve_background_target(self, info):
        """Find previously captured top-level window and matching child control."""
        ctypes, wintypes, user32, kernel32, _POINT, RECT = self._load_win32()
        if not info or not info.get("class"):
            raise RuntimeError("Vị trí này chưa lưu thông tin cửa sổ. Hãy chọn lại tọa độ khi cửa sổ mục tiêu đang hiển thị.")

        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        candidates = []
        wanted_class = str(info.get("class", ""))
        wanted_title = str(info.get("title", ""))
        wanted_process = str(info.get("process", "")).lower()

        def enum_root(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd) or self._get_class_name(user32, ctypes, hwnd) != wanted_class:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            process = self._get_process_name(kernel32, ctypes, wintypes, int(pid.value)).lower()
            title = self._get_title(user32, ctypes, hwnd)
            if wanted_process and process != wanted_process:
                return True
            score = (100 if title == wanted_title else 0) + (50 if process == wanted_process and wanted_process else 0)
            if title or process:
                candidates.append((score, hwnd))
            return True

        user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.EnumWindows(callback_type(enum_root), 0)
        if not candidates:
            raise RuntimeError("Không tìm thấy cửa sổ mục tiêu. Hãy mở lại ứng dụng đó và chọn lại vị trí.")
        candidates.sort(key=lambda item: item[0], reverse=True)
        root = candidates[0][1]

        if info.get("control_class") == wanted_class:
            return root

        root_rect = RECT()
        user32.GetWindowRect(root, ctypes.byref(root_rect))
        wanted_rect = info.get("control_rect", [0, 0, 0, 0])
        controls = []

        def enum_child(hwnd, _lparam):
            if self._get_class_name(user32, ctypes, hwnd) == info.get("control_class"):
                rect = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    actual = [
                        rect.left - root_rect.left,
                        rect.top - root_rect.top,
                        rect.right - root_rect.left,
                        rect.bottom - root_rect.top,
                    ]
                    score = sum(abs(int(actual[i]) - int(wanted_rect[i])) for i in range(4))
                    controls.append((score, hwnd))
            return True

        user32.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
        user32.EnumChildWindows.restype = wintypes.BOOL
        user32.EnumChildWindows(root, callback_type(enum_child), 0)
        if not controls:
            raise RuntimeError("Không tìm lại được điều khiển tại vị trí đã chọn trong cửa sổ.")
        controls.sort(key=lambda item: item[0])
        return controls[0][1]

    def background_click(self, point, button, target_window=None, screen_xy=None):
        """Post standard Windows mouse messages without moving the physical cursor."""
        ctypes, wintypes, user32, _kernel32, POINT, RECT = self._load_win32()
        info = point.get("window") if isinstance(point.get("window"), dict) else None

        if target_window and int(target_window.get("hwnd") or 0) > 0:
            root_hwnd = wintypes.HWND(int(target_window["hwnd"]))
            if not user32.IsWindow(root_hwnd):
                raise RuntimeError("Cửa sổ đích đã đóng hoặc HWND không còn hợp lệ.")
            # Prefer matching saved child control when available; fall back to root window.
            hwnd = root_hwnd
            if info and info.get("control_class") and info.get("class") and info.get("control_class") != info.get("class"):
                try:
                    hwnd = self.resolve_background_target(info)
                except Exception:
                    hwnd = root_hwnd
            if screen_xy is not None:
                pt = POINT(int(screen_xy[0]), int(screen_xy[1]))
                if user32.ScreenToClient(hwnd, ctypes.byref(pt)):
                    x, y = int(pt.x), int(pt.y)
                else:
                    raise RuntimeError("Không quy đổi được tọa độ màn hình sang cửa sổ đích.")
            elif info and "relative_x" in info and "relative_y" in info:
                client_rect = RECT()
                if user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
                    width = max(1, int(client_rect.right - client_rect.left))
                    height = max(1, int(client_rect.bottom - client_rect.top))
                    x = min(width - 1, max(0, round(float(info["relative_x"]) * width)))
                    y = min(height - 1, max(0, round(float(info["relative_y"]) * height)))
                else:
                    x, y = int(info.get("client_x", 0)), int(info.get("client_y", 0))
            elif info:
                x, y = int(info.get("client_x", 0)), int(info.get("client_y", 0))
            else:
                pt = POINT(int(point["x"]), int(point["y"]))
                if not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
                    raise RuntimeError("Không quy đổi được tọa độ sang cửa sổ đích.")
                x, y = int(pt.x), int(pt.y)
        else:
            hwnd = self.resolve_background_target(info)
            x, y = int(info["client_x"]), int(info["client_y"])
            if "relative_x" in info and "relative_y" in info:
                client_rect = RECT()
                if user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
                    width = max(1, int(client_rect.right - client_rect.left))
                    height = max(1, int(client_rect.bottom - client_rect.top))
                    x = min(width - 1, max(0, round(float(info["relative_x"]) * width)))
                    y = min(height - 1, max(0, round(float(info["relative_y"]) * height)))

        if not (0 <= x <= 65535 and 0 <= y <= 65535):
            raise RuntimeError(f"Tọa độ client ({x}, {y}) nằm ngoài vùng nội dung cửa sổ đích.")
        lparam = (y << 16) | x
        if button == "left":
            down, up, flag = 0x0201, 0x0202, 0x0001  # WM_LBUTTONDOWN/UP, MK_LBUTTON
        else:
            down, up, flag = 0x0204, 0x0205, 0x0002  # WM_RBUTTONDOWN/UP, MK_RBUTTON
        user32.PostMessageW(hwnd, 0x0200, 0, lparam)  # WM_MOUSEMOVE
        if not user32.PostMessageW(hwnd, down, flag, lparam):
            raise ctypes.WinError(ctypes.get_last_error())
        time.sleep(0.025)
        if not user32.PostMessageW(hwnd, up, 0, lparam):
            raise ctypes.WinError(ctypes.get_last_error())


# =============================================================================
# 2. TARGET APPLICATION MANAGER (profile keys, status labels, safety checks)
# =============================================================================

class TargetAppManager:
    """Tracks selected target window, stable profile key, and safety rules."""

    STATUS_DISPLAY = {
        "unselected": ("Chưa chọn ứng dụng", "#93a4b8"),
        "selected": ("Đã chọn ứng dụng", "#8de1d0"),
        "active": ("Đang hoạt động", "#8de1d0"),
        "paused": ("Đang tạm dừng", "#f0b46d"),
        "not_found": ("Không tìm thấy ứng dụng", "#f08c7d"),
        "closed": ("Cửa sổ đã đóng", "#f08c7d"),
        "minimized": ("Cửa sổ đang thu nhỏ", "#f0b46d"),
        "unresponsive": ("Cửa sổ không phản hồi", "#f08c7d"),
        "unfocused": ("Đang tạm dừng (mất focus)", "#f0b46d"),
        "error": ("Lỗi nhận diện cửa sổ", "#f08c7d"),
    }

    def __init__(self, window_manager):
        self.window_manager = window_manager
        self.target_window = None

    @staticmethod
    def make_profile_key(window_info):
        """Build a stable per-app profile key without relying on ephemeral HWND."""
        if not isinstance(window_info, dict):
            return ""
        process = str(window_info.get("process") or "").strip().lower()
        title = str(window_info.get("title") or "").strip().lower()
        if process:
            return f"{process}::{title[:80]}" if title else process
        if title:
            return f"title::{title[:80]}"
        return ""

    @property
    def profile_key(self):
        return self.make_profile_key(self.target_window)

    def select(self, window_info):
        if not isinstance(window_info, dict):
            raise ValueError("Thông tin cửa sổ không hợp lệ.")
        self.target_window = {
            "hwnd": int(window_info.get("hwnd") or 0),
            "pid": int(window_info.get("pid") or 0),
            "title": str(window_info.get("title") or "").strip(),
            "process": str(window_info.get("process") or "").strip(),
            "class_name": str(window_info.get("class_name") or window_info.get("class") or "").strip(),
            "rect": list(window_info["rect"]) if isinstance(window_info.get("rect"), (list, tuple)) and len(window_info["rect"]) == 4 else None,
        }
        return self.target_window

    def clear(self):
        self.target_window = None

    def display_name(self):
        if not self.target_window:
            return "Chưa chọn"
        title = self.target_window.get("title") or "Cửa sổ không tên"
        proc = self.target_window.get("process") or f"PID {self.target_window.get('pid', '?')}"
        return f"{title}  ({proc})"

    def identity_text(self):
        if not self.target_window:
            return "Chưa có định danh cửa sổ"
        hwnd = self.target_window.get("hwnd") or 0
        pid = self.target_window.get("pid") or 0
        proc = self.target_window.get("process") or "không rõ"
        return f"Tiến trình: {proc}  •  PID: {pid}  •  HWND phiên hiện tại: {hwnd}"

    def status_meta(self, status_code):
        return self.STATUS_DISPLAY.get(status_code, self.STATUS_DISPLAY["error"])

    def verify_live(self, require_foreground=True, paused=False):
        """Verify target window live status before any click or monitor tick."""
        if not self.target_window:
            return {"exists": False, "can_click": False, "status_code": "unselected", "rect": None, "state": None}
        try:
            state = self.window_manager.get_window_state(self.target_window)
        except Exception:
            return {"exists": False, "can_click": False, "status_code": "error", "rect": None, "state": None}

        if not state["exists"]:
            return {
                "exists": False,
                "can_click": False,
                "status_code": state["status_code"],
                "rect": None,
                "state": state,
            }
        if state["hung"]:
            return {"exists": True, "can_click": False, "status_code": "unresponsive", "rect": state["rect"], "state": state}
        if state["minimized"]:
            return {"exists": True, "can_click": False, "status_code": "minimized", "rect": state["rect"], "state": state}
        if paused:
            return {"exists": True, "can_click": False, "status_code": "paused", "rect": state["rect"], "state": state}
        if require_foreground and not state["foreground"]:
            return {"exists": True, "can_click": False, "status_code": "unfocused", "rect": state["rect"], "state": state}
        return {"exists": True, "can_click": True, "status_code": "active", "rect": state["rect"], "state": state}


# =============================================================================
# 3. COORDINATE MANAGER (screen & window-relative coordinate math & validation)
# =============================================================================

class CoordinateManager:
    """Manages screen and window-relative click coordinates with resize safety."""

    @staticmethod
    def compute_relative(x, y, rect):
        """Compute normalized (0..1) coordinates inside a window rect."""
        left, top, right, bottom = rect
        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            raise ValueError("Cửa sổ đích không có kích thước hợp lệ.")
        if not (left <= x < right and top <= y < bottom):
            raise ValueError("Vị trí nằm ngoài cửa sổ đích.")
        return {
            "x": (x - left) / float(width),
            "y": (y - top) / float(height),
            "ref_width": int(width),
            "ref_height": int(height),
        }

    @staticmethod
    def resolve_from_relative(relative, rect):
        """Map normalized window-relative coordinates back to current screen X/Y."""
        left, top, right, bottom = rect
        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            raise ValueError("Cửa sổ đích không có kích thước hợp lệ.")
        rx = max(0.0, min(1.0, float(relative["x"])))
        ry = max(0.0, min(1.0, float(relative["y"])))
        x = min(right - 1, max(left, left + round(rx * width)))
        y = min(bottom - 1, max(top, top + round(ry * height)))
        return int(x), int(y)

    @classmethod
    def prepare_points_for_target(cls, points, rect, coord_mode):
        """Validate and attach relative coordinates when relative mode is active."""
        left, top, right, bottom = rect
        if right - left <= 0 or bottom - top <= 0:
            raise ValueError("Cửa sổ đích không có kích thước hợp lệ.")
        for index, point in enumerate(points, start=1):
            x, y = int(point["x"]), int(point["y"])
            if coord_mode == COORD_MODE_RELATIVE:
                if "target_relative" not in point or not isinstance(point["target_relative"], dict):
                    if not (left <= x < right and top <= y < bottom):
                        raise ValueError(
                            f"Vị trí {index} ({x}, {y}) nằm ngoài cửa sổ đích. "
                            "Hãy chọn lại tọa độ bên trong ứng dụng đã chọn."
                        )
                    point["target_relative"] = cls.compute_relative(x, y, rect)
            else:
                if not (left <= x < right and top <= y < bottom):
                    raise ValueError(
                        f"Vị trí {index} ({x}, {y}) nằm ngoài cửa sổ đích hiện tại. "
                        "Hãy di chuyển cửa sổ về vị trí cũ hoặc chuyển sang 'Tọa độ tương đối với cửa sổ'."
                    )

    @classmethod
    def resolve_click_point(cls, point, target_mode, coord_mode, rect):
        """Return actual (x, y) to click right now."""
        if target_mode == TARGET_MODE_FULLSCREEN or coord_mode == COORD_MODE_SCREEN:
            return int(point["x"]), int(point["y"])
        relative = point.get("target_relative")
        if not isinstance(relative, dict) or not rect:
            raise ValueError("Thiếu tọa độ tương đối hoặc kích thước cửa sổ đích.")
        return cls.resolve_from_relative(relative, rect)

    @staticmethod
    def validate_screen_bounds(points, bounds):
        """Check points against virtual multi-monitor bounds (allows negative coords)."""
        vx1, vy1, vx2, vy2 = bounds
        for index, point in enumerate(points, start=1):
            x, y = int(point["x"]), int(point["y"])
            if x < vx1 or y < vy1 or x >= vx2 or y >= vy2:
                raise ValueError(
                    f"Vị trí {index} ({x}, {y}) nằm ngoài vùng màn hình hiện tại "
                    f"({vx1}..{vx2}, {vy1}..{vy2})."
                )


# =============================================================================
# 4. SETTINGS MANAGER (atomic JSON save, corruption recovery, per-app profiles)
# =============================================================================

class SettingsManager:
    """Persists global settings and isolated per-application profiles in JSON."""

    def __init__(self, base_dir, filename=CONFIG_FILE):
        self.path = os.path.join(base_dir, filename)

    def load(self):
        """Load config dict safely; return empty defaults if missing or corrupt."""
        if not os.path.exists(self.path):
            return {"_status": "missing"}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Nội dung cấu hình không phải JSON object.")
            if not isinstance(data.get("app_profiles"), dict):
                data["app_profiles"] = {}
            data["_status"] = "ok"
            return data
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            # Back up corrupted config instead of crashing or silently losing it.
            backup_path = f"{self.path}.corrupt.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            try:
                shutil.copy2(self.path, backup_path)
            except OSError:
                pass
            return {"_status": "corrupt", "_error": str(exc), "_backup": backup_path, "app_profiles": {}}

    def save(self, data):
        """Write config atomically via temp file + os.replace."""
        payload = {k: v for k, v in data.items() if not str(k).startswith("_")}
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.path)

    @staticmethod
    def build_profile_snapshot(target_window, target_mode, coord_mode, require_foreground,
                               positions, interval, click_limit, click_button, click_mode):
        """Create an isolated per-app settings dictionary."""
        return {
            "app_name": str(target_window.get("title") or ""),
            "process": str(target_window.get("process") or ""),
            "class_name": str(target_window.get("class_name") or ""),
            "target_mode": target_mode,
            "coord_mode": coord_mode,
            "require_foreground": bool(require_foreground),
            "positions": json.loads(json.dumps(positions)),
            "interval": str(interval),
            "click_limit": str(click_limit),
            "click_button": str(click_button),
            "click_mode": str(click_mode),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }


# =============================================================================
# 5. CLICK CONTROLLER (single active loop token, pause/resume/emergency stop)
# =============================================================================

class ClickController:
    """Guarantees at most one active click loop with clean pause and emergency stop."""

    STATE_STOPPED = "stopped"
    STATE_RUNNING = "running"
    STATE_PAUSED = "paused"

    def __init__(self, root):
        self.root = root
        self.state = self.STATE_STOPPED
        self.after_id = None
        self.loop_token = 0
        self.clicks_done = 0
        self.active_params = None

    @property
    def is_running(self):
        return self.state == self.STATE_RUNNING

    @property
    def is_paused(self):
        return self.state == self.STATE_PAUSED

    @property
    def is_active(self):
        return self.state in (self.STATE_RUNNING, self.STATE_PAUSED)

    def _cancel_timer(self):
        if self.after_id is not None:
            try:
                self.root.after_cancel(self.after_id)
            except tk.TclError:
                pass
            self.after_id = None

    def start(self, params, step_callback):
        self.stop()
        self.loop_token += 1
        token = self.loop_token
        self.active_params = params
        self.clicks_done = 0
        self.state = self.STATE_RUNNING
        step_callback(token, params)

    def schedule_next(self, token, delay_ms, step_callback, params):
        if self.state != self.STATE_RUNNING or token != self.loop_token:
            return
        self._cancel_timer()
        self.after_id = self.root.after(max(1, int(delay_ms)), lambda: step_callback(token, params))

    def pause(self):
        if self.state != self.STATE_RUNNING:
            return False
        self.state = self.STATE_PAUSED
        self.loop_token += 1
        self._cancel_timer()
        return True

    def resume(self, step_callback):
        if self.state != self.STATE_PAUSED or not self.active_params:
            return False
        self.loop_token += 1
        token = self.loop_token
        self.state = self.STATE_RUNNING
        step_callback(token, self.active_params)
        return True

    def stop(self):
        was_active = self.is_active
        self.state = self.STATE_STOPPED
        self.loop_token += 1
        self._cancel_timer()
        self.active_params = None
        return was_active


# =============================================================================
# 6. MAIN GUI APPLICATION
# =============================================================================

class VisionClickerApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_TITLE} {APP_VERSION}")
        self.root.geometry("1120x820")
        self.root.minsize(920, 680)
        self.root.configure(bg="#10151f")

        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.window_manager = WindowManager()
        self.target_manager = TargetAppManager(self.window_manager)
        self.coord_manager = CoordinateManager()
        self.settings_manager = SettingsManager(self.base_dir, CONFIG_FILE)
        self.click_controller = ClickController(self.root)

        # Compatibility flags
        self.click_positions = []
        self.app_profiles = {}
        self.positions_listbox = None
        self.target_listbox = None
        self.target_visible_rows = []
        self.target_list = []
        self._scan_in_progress = False
        self._scan_generation = 0

        self.capture_overlay = None
        self.capture_canvas = None
        self.capture_count_var = None
        self._capture_crosshair = None
        self._capture_coord_text = None
        self._capture_count_text = None
        self.preview_window = None

        self._escape_down = False
        self._escape_poll_id = None
        self._monitor_poll_id = None
        self._closing = False

        # Control variables
        self.interval = tk.StringVar(value="1.0")
        self.click_limit = tk.StringVar(value="0")
        self.click_button = tk.StringVar(value="left")
        self.click_mode = tk.StringVar(value="Chuột thật")
        self.target_mode = tk.StringVar(value=TARGET_MODE_FULLSCREEN)
        self.coord_mode = tk.StringVar(value=COORD_MODE_RELATIVE)
        self.require_foreground = tk.BooleanVar(value=True)
        self.target_search_var = tk.StringVar(value="")

        self.target_name_var = tk.StringVar(value="Chưa chọn")
        self.target_identity_var = tk.StringVar(value="Chưa có định danh cửa sổ")
        self.target_status_var = tk.StringVar(value="Chưa chọn ứng dụng")
        self.status_var = tk.StringVar(value="SẴN SÀNG")
        self.counter_var = tk.StringVar(value="0 lần click")
        self.position_var = tk.StringVar(value="Chưa có vị trí nào")

        # Updater state
        self.update_status_var = tk.StringVar(value="Chưa kiểm tra cập nhật")
        self.update_owner_var = tk.StringVar(value="")
        self.update_repo_var = tk.StringVar(value="")
        self.update_busy = False
        self.update_window = None
        self.update_check_button = None
        self.update_config = {"owner": DEFAULT_UPDATE_OWNER, "repo": DEFAULT_UPDATE_REPO}

        self._setup_style()
        self._build_ui()
        self._load_config()
        self._load_update_config()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(1500, self.auto_check_for_updates)
        self.root.bind("<F8>", lambda _event: self.emergency_stop())
        self.root.bind("<Escape>", lambda _event: self._handle_escape())
        self._escape_poll_id = self.root.after(60, self._poll_global_escape)
        self._monitor_poll_id = self.root.after(700, self._monitor_target_tick)
        self.target_search_var.trace_add("write", lambda *_: self._render_target_list())

        if pyautogui:
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0

        # Auto-populate window list asynchronously on Windows without blocking UI.
        if os.name == "nt":
            self.root.after(300, self.refresh_target_windows_async)

    @property
    def running(self):
        return self.click_controller.is_running

    @property
    def target_window(self):
        return self.target_manager.target_window

    @target_window.setter
    def target_window(self, value):
        if value is None:
            self.target_manager.clear()
        else:
            self.target_manager.select(value)

    def _setup_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TCombobox", fieldbackground="#1b2533", background="#1b2533", foreground="#f2f5f9")
        style.configure("Vertical.TScrollbar", background="#243244", troughcolor="#111a26", bordercolor="#111a26")

    def _label(self, parent, text, color="#dce5f0", size=10, bold=False):
        return tk.Label(
            parent, text=text, bg=parent.cget("bg"), fg=color,
            font=("Segoe UI", size, "bold" if bold else "normal")
        )

    def _card(self, parent, title, subtitle=None):
        frame = tk.Frame(parent, bg="#182231", highlightbackground="#2a384b", highlightthickness=1)
        head = tk.Frame(frame, bg="#182231")
        head.pack(fill="x", padx=16, pady=(13, 6))
        self._label(head, title, "#f2f6fc", 11, True).pack(anchor="w")
        if subtitle:
            self._label(head, subtitle, "#93a4b8", 8).pack(anchor="w", pady=(2, 0))
        return frame

    def _field(self, parent, label, variable):
        box = tk.Frame(parent, bg="#182231")
        box.pack(fill="x", padx=16, pady=(0, 8))
        self._label(box, label, "#aebed0", 9).pack(anchor="w", pady=(0, 4))
        entry = tk.Entry(
            box, textvariable=variable, bg="#111a26", fg="#f0f5fb", insertbackground="white",
            relief="flat", font=("Segoe UI", 9), highlightthickness=1,
            highlightbackground="#2c3c50", highlightcolor="#4aa99b"
        )
        entry.pack(fill="x", ipady=6)
        return entry

    def _build_ui(self):
        # Header bar with always-visible action controls.
        top = tk.Frame(self.root, bg="#10151f")
        top.pack(fill="x", padx=20, pady=(14, 10))
        title_box = tk.Frame(top, bg="#10151f")
        title_box.pack(side="left")
        tk.Label(title_box, text="VISION CLICKER", bg="#10151f", fg="#f3f7fc",
                 font=("Segoe UI", 19, "bold")).pack(anchor="w")
        tk.Label(title_box, text="Tự động click thông minh với kiểm soát ứng dụng đích",
                 bg="#10151f", fg="#9aabc0", font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))

        header_actions = tk.Frame(top, bg="#10151f")
        header_actions.pack(side="right", pady=2)
        tk.Label(header_actions, text=f"BẢN {APP_VERSION}", bg="#1d3540", fg="#8de1d0",
                 font=("Segoe UI", 9, "bold"), padx=10, pady=7).pack(side="right", padx=(6, 0))
        self.update_button = tk.Button(
            header_actions, text="↻ CẬP NHẬT", command=self.open_update_window,
            bg="#26384b", fg="#eaf2fb", activebackground="#344b62", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=10, pady=7
        )
        self.update_button.pack(side="right", padx=(0, 6))
        self.stop_btn = tk.Button(
            header_actions, text="⛔ DỪNG KHẨN CẤP", command=self.emergency_stop,
            bg="#8c2f39", fg="#ffffff", activebackground="#b03a47", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=11, pady=7,
            state="disabled"
        )
        self.stop_btn.pack(side="right", padx=(0, 6))
        self.pause_btn = tk.Button(
            header_actions, text="⏸ TẠM DỪNG", command=self.toggle_pause,
            bg="#6e5420", fg="#fff7e6", activebackground="#8a6a2a", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=10, pady=7,
            state="disabled"
        )
        self.pause_btn.pack(side="right", padx=(0, 6))
        self.start_btn = tk.Button(
            header_actions, text="▶ BẮT ĐẦU", command=self.start_clicking,
            bg="#167d70", fg="white", activebackground="#219687", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=11, pady=7
        )
        self.start_btn.pack(side="right", padx=(0, 8))

        status_strip = tk.Frame(self.root, bg="#141c28", highlightbackground="#253345", highlightthickness=1)
        status_strip.pack(fill="x", padx=20, pady=(0, 10))
        self.status_label = tk.Label(status_strip, textvariable=self.status_var, bg="#141c28", fg="#8de1d0",
                                     font=("Segoe UI", 9, "bold"), padx=12, pady=5)
        self.status_label.pack(side="left")
        tk.Label(status_strip, text="•", bg="#141c28", fg="#475a70", font=("Segoe UI", 9)).pack(side="left")
        tk.Label(status_strip, textvariable=self.counter_var, bg="#141c28", fg="#d2deec",
                 font=("Segoe UI", 9), padx=8).pack(side="left")
        tk.Label(status_strip, text="Phím tắt: ESC hoặc F8 = Dừng khẩn cấp", bg="#141c28", fg="#8ea0b5",
                 font=("Segoe UI", 8), padx=12).pack(side="right")

        # Main 2-column layout
        body = tk.Frame(self.root, bg="#10151f")
        body.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        body.columnconfigure(0, weight=5)
        body.columnconfigure(1, weight=4)
        body.rowconfigure(0, weight=1)

        # LEFT COLUMN: TARGET APPLICATION + LOG
        left = tk.Frame(body, bg="#10151f")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        target_card = self._card(
            left,
            "ỨNG DỤNG ĐÍCH",
            "Chọn cửa sổ Windows cụ thể để giới hạn phạm vi thao tác và tránh click nhầm."
        )
        target_card.grid(row=0, column=0, sticky="nsew", pady=(0, 10))

        # Status & selected target summary box
        summary = tk.Frame(target_card, bg="#111a26", highlightbackground="#2c3c50", highlightthickness=1)
        summary.pack(fill="x", padx=16, pady=(0, 8))
        summary_top = tk.Frame(summary, bg="#111a26")
        summary_top.pack(fill="x", padx=10, pady=(7, 2))
        tk.Label(summary_top, text="Ứng dụng hiện tại:", bg="#111a26", fg="#93a4b8",
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self.target_status_badge = tk.Label(
            summary_top, textvariable=self.target_status_var, bg="#111a26", fg="#93a4b8",
            font=("Segoe UI", 8, "bold")
        )
        self.target_status_badge.pack(side="right")
        tk.Label(summary, textvariable=self.target_name_var, bg="#111a26", fg="#8de1d0",
                 font=("Segoe UI", 10, "bold"), wraplength=500, justify="left").pack(anchor="w", padx=10)
        tk.Label(summary, textvariable=self.target_identity_var, bg="#111a26", fg="#8b9bad",
                 font=("Consolas", 8), wraplength=500, justify="left").pack(anchor="w", padx=10, pady=(2, 7))

        # Search + Refresh row
        search_row = tk.Frame(target_card, bg="#182231")
        search_row.pack(fill="x", padx=16, pady=(0, 6))
        self._label(search_row, "Tìm kiếm cửa sổ:", "#aebed0", 8).pack(side="left", padx=(0, 6))
        search_entry = tk.Entry(
            search_row, textvariable=self.target_search_var, bg="#111a26", fg="#f0f5fb",
            insertbackground="white", relief="flat", font=("Segoe UI", 9),
            highlightthickness=1, highlightbackground="#2c3c50", highlightcolor="#4aa99b"
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.refresh_btn = tk.Button(
            search_row, text="↻ LÀM MỚI", command=self.refresh_target_windows_async,
            bg="#26384b", fg="#eaf2fb", activebackground="#344b62", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=10, pady=5
        )
        self.refresh_btn.pack(side="right")

        # Window list (distinguishes duplicate titles via process, PID, HWND)
        win_list_frame = tk.Frame(target_card, bg="#111a26", highlightbackground="#2c3c50", highlightthickness=1)
        win_list_frame.pack(fill="x", padx=16, pady=(0, 7))
        self.target_listbox = tk.Listbox(
            win_list_frame, height=6, bg="#111a26", fg="#e6eef7",
            selectbackground="#285d61", selectforeground="#ffffff",
            relief="flat", borderwidth=0, font=("Consolas", 8),
            activestyle="none", exportselection=False
        )
        self.target_listbox.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        t_scroll = ttk.Scrollbar(win_list_frame, orient="vertical", command=self.target_listbox.yview)
        t_scroll.pack(side="right", fill="y")
        self.target_listbox.configure(yscrollcommand=t_scroll.set)
        self.target_listbox.bind("<Double-Button-1>", lambda _e: self.select_highlighted_target())

        # Target action buttons
        target_btns = tk.Frame(target_card, bg="#182231")
        target_btns.pack(fill="x", padx=16, pady=(0, 8))
        tk.Button(
            target_btns, text="CHỌN ỨNG DỤNG", command=self.select_highlighted_target,
            bg="#167d70", fg="white", activebackground="#219687", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=10, pady=6
        ).pack(side="left", padx=(0, 5))
        tk.Button(
            target_btns, text="XÓA LỰA CHỌN", command=self.clear_target_window,
            bg="#344457", fg="#eaf2fb", activebackground="#465c73", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=9, pady=6
        ).pack(side="left", padx=4)
        tk.Button(
            target_btns, text="XÓA CẤU HÌNH APP", command=self.delete_current_app_profile,
            bg="#49353b", fg="#ffdfe3", activebackground="#67434c", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=9, pady=6
        ).pack(side="right")

        # Mode & coordinate type controls
        modes_grid = tk.Frame(target_card, bg="#182231")
        modes_grid.pack(fill="x", padx=16, pady=(0, 6))
        modes_grid.columnconfigure(0, weight=1)
        modes_grid.columnconfigure(1, weight=1)

        m_left = tk.Frame(modes_grid, bg="#182231")
        m_left.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._label(m_left, "Chế độ hoạt động", "#aebed0", 8).pack(anchor="w", pady=(0, 3))
        self.target_mode_menu = ttk.Combobox(
            m_left, textvariable=self.target_mode, values=list(TARGET_MODES), state="readonly"
        )
        self.target_mode_menu.pack(fill="x")
        self.target_mode_menu.bind("<<ComboboxSelected>>", lambda _e: self._on_mode_changed())

        m_right = tk.Frame(modes_grid, bg="#182231")
        m_right.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self._label(m_right, "Loại tọa độ", "#aebed0", 8).pack(anchor="w", pady=(0, 3))
        self.coord_mode_menu = ttk.Combobox(
            m_right, textvariable=self.coord_mode, values=list(COORD_MODES), state="readonly"
        )
        self.coord_mode_menu.pack(fill="x")
        self.coord_mode_menu.bind("<<ComboboxSelected>>", lambda _e: self._save_config())

        fg_row = tk.Frame(target_card, bg="#182231")
        fg_row.pack(fill="x", padx=16, pady=(2, 10))
        tk.Checkbutton(
            fg_row,
            text="Chỉ click khi ứng dụng đích đang ở phía trước (khuyến nghị)",
            variable=self.require_foreground,
            command=self._save_config,
            bg="#182231", fg="#dce5f0", selectcolor="#111a26",
            activebackground="#182231", activeforeground="#8de1d0",
            font=("Segoe UI", 8)
        ).pack(anchor="w")

        # Log card below Target Application
        log_card = self._card(left, "NHẬT KÝ HOẠT ĐỘNG", "Theo dõi trạng thái ứng dụng đích và các lần click.")
        log_card.grid(row=1, column=0, sticky="nsew")
        self.log_text = tk.Text(
            log_card, height=8, bg="#111a26", fg="#c8d5e4", insertbackground="white",
            relief="flat", font=("Consolas", 8), wrap="word", state="disabled"
        )
        self.log_text.pack(fill="both", expand=True, padx=16, pady=(2, 12))
        self.add_log(f"Vision Clicker {APP_VERSION} đã sẵn sàng. Không tự động chạy click khi mở ứng dụng.")

        # RIGHT COLUMN (scrollable so smaller screens never clip buttons)
        right_outer = tk.Frame(body, bg="#10151f")
        right_outer.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right_canvas = tk.Canvas(right_outer, bg="#10151f", highlightthickness=0)
        right_scroll = ttk.Scrollbar(right_outer, orient="vertical", command=right_canvas.yview)
        right = tk.Frame(right_canvas, bg="#10151f")
        right.bind(
            "<Configure>",
            lambda _e: right_canvas.configure(scrollregion=right_canvas.bbox("all"))
        )
        right_win = right_canvas.create_window((0, 0), window=right, anchor="nw")
        right_canvas.bind(
            "<Configure>",
            lambda e: right_canvas.itemconfigure(right_win, width=e.width)
        )
        right_canvas.configure(yscrollcommand=right_scroll.set)
        right_canvas.pack(side="left", fill="both", expand=True)
        right_scroll.pack(side="right", fill="y")

        setup = self._card(right, "THIẾT LẬP CLICK", "Quản lý danh sách tọa độ, tốc độ và nút chuột.")
        setup.pack(fill="x", pady=(0, 10))

        pos_row = tk.Frame(setup, bg="#182231")
        pos_row.pack(fill="x", padx=16, pady=(2, 8))
        self._label(pos_row, "Danh sách vị trí click", "#aebed0", 9).pack(anchor="w", pady=(0, 4))

        list_frame = tk.Frame(pos_row, bg="#111a26", highlightbackground="#2c3c50", highlightthickness=1)
        list_frame.pack(fill="x")
        self.positions_listbox = tk.Listbox(
            list_frame, height=5, bg="#111a26", fg="#e6eef7", selectbackground="#285d61",
            selectforeground="#ffffff", relief="flat", borderwidth=0,
            font=("Consolas", 8), activestyle="none", exportselection=False
        )
        self.positions_listbox.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.positions_listbox.yview)
        list_scroll.pack(side="right", fill="y")
        self.positions_listbox.configure(yscrollcommand=list_scroll.set)

        pos_btns = tk.Frame(pos_row, bg="#182231")
        pos_btns.pack(fill="x", pady=(6, 0))
        tk.Button(
            pos_btns, text="＋ CHỌN VỊ TRÍ", command=self.start_coordinate_capture,
            bg="#167d70", fg="white", activebackground="#219687", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=8, pady=6
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            pos_btns, text="XEM TRƯỚC", command=self.open_position_preview,
            bg="#26384b", fg="#eaf2fb", activebackground="#344b62", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=8, pady=6
        ).pack(side="left", padx=3)
        tk.Button(
            pos_btns, text="XÓA", command=self.remove_selected_position,
            bg="#344457", fg="#eaf2fb", activebackground="#465c73", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=8, pady=6
        ).pack(side="left", padx=3)
        tk.Button(
            pos_btns, text="XÓA HẾT", command=self.clear_positions,
            bg="#49353b", fg="#ffdfe3", activebackground="#67434c", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 8, "bold"), padx=8, pady=6
        ).pack(side="right")

        tk.Label(pos_row, textvariable=self.position_var, bg="#182231", fg="#8de1d0",
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(5, 0))

        self._field(setup, "Khoảng cách giữa các lần click (giây)", self.interval)
        self._field(setup, "Số lần click (0 = lặp liên tục)", self.click_limit)

        btnrow = tk.Frame(setup, bg="#182231")
        btnrow.pack(fill="x", padx=16, pady=(0, 12))
        self._label(btnrow, "Nút chuột", "#aebed0", 9).pack(anchor="w", pady=(0, 4))
        self.button_menu = ttk.Combobox(
            btnrow, textvariable=self.click_button, values=["left", "right"], state="readonly", width=14
        )
        self.button_menu.pack(anchor="w")
        self._label(btnrow, "Chế độ click", "#aebed0", 9).pack(anchor="w", pady=(8, 4))
        self.mode_menu = ttk.Combobox(
            btnrow, textvariable=self.click_mode,
            values=["Chuột thật", "Click nền (thử nghiệm)"], state="readonly", width=26
        )
        self.mode_menu.pack(anchor="w")
        tk.Label(
            btnrow,
            text="• Chuột thật: di chuyển con trỏ rồi click\n"
                 "• Click nền: gửi thông điệp tới cửa sổ đích mà không chiếm chuột (một số game có thể chặn)",
            bg="#182231", fg="#8b9bad", font=("Segoe UI", 8), justify="left", wraplength=330
        ).pack(anchor="w", pady=(5, 0))

        safety_card = self._card(right, "AN TOÀN & TRẠNG THÁI", "Cơ chế bảo vệ chống click nhầm.")
        safety_card.pack(fill="x", pady=(0, 6))
        safety_items = (
            "• Luôn xác minh HWND, PID và trạng thái trước mỗi lần click.",
            "• Tự động tạm dừng khi cửa sổ đóng, thu nhỏ, mất focus hoặc không phản hồi.",
            "• Không bao giờ tự chuyển sang click ứng dụng khác.",
            "• Kéo chuột vào góc trên-trái màn hình để kích hoạt PyAutoGUI Fail-Safe.",
            "• Mỗi ứng dụng được lưu cấu hình riêng trong vision_clicker_config.json.",
        )
        tk.Label(
            safety_card, text="\n".join(safety_items), bg="#182231", fg="#aebed0",
            font=("Segoe UI", 8), justify="left", wraplength=340
        ).pack(anchor="w", padx=16, pady=(0, 12))

        footer = tk.Frame(self.root, bg="#0c1119")
        footer.pack(fill="x", side="bottom")
        tk.Label(footer, text=f"VISION CLICKER  •  PHIÊN BẢN {APP_VERSION}", bg="#0c1119", fg="#6f8095",
                 font=("Segoe UI", 8), padx=20, pady=7).pack(side="left")
        tk.Label(footer, text="Windows 10 / 11  •  Hỗ trợ đa màn hình & DPI", bg="#0c1119", fg="#6f8095",
                 font=("Segoe UI", 8), padx=20, pady=7).pack(side="right")

    # -------------------------------------------------------------------------
    # Logging & Status helpers
    # -------------------------------------------------------------------------

    def add_log(self, message):
        if not hasattr(self, "log_text"):
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_target_status(self, status_code, detail=""):
        label, color = self.target_manager.status_meta(status_code)
        text = f"{label} ({detail})" if detail else label
        self.target_status_var.set(text)
        if hasattr(self, "target_status_badge"):
            self.target_status_badge.configure(fg=color)

    def _sync_target_labels(self):
        self.target_name_var.set(self.target_manager.display_name())
        self.target_identity_var.set(self.target_manager.identity_text())

    def _set_click_state_ui(self, state_label, color):
        self.status_var.set(state_label)
        self.status_label.configure(fg=color)
        if self.click_controller.is_running:
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal", text="⏸ TẠM DỪNG")
            self.stop_btn.configure(state="normal")
        elif self.click_controller.is_paused:
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal", text="▶ TIẾP TỤC")
            self.stop_btn.configure(state="normal")
        else:
            self.start_btn.configure(state="normal")
            self.pause_btn.configure(state="disabled", text="⏸ TẠM DỪNG")
            self.stop_btn.configure(state="disabled")

    # -------------------------------------------------------------------------
    # Target Application listing (background thread, non-blocking)
    # -------------------------------------------------------------------------

    def refresh_target_windows_async(self):
        if self._scan_in_progress:
            return
        if os.name != "nt":
            self._set_target_status("error", "chỉ hỗ trợ Windows")
            self.add_log("Quét cửa sổ đích chỉ hỗ trợ trên Windows 10/11.")
            return
        self._scan_in_progress = True
        self._scan_generation += 1
        gen = self._scan_generation
        self.refresh_btn.configure(state="disabled", text="ĐANG QUÉT...")

        def worker():
            try:
                rows = self.window_manager.enumerate_windows()
                error = None
            except Exception as exc:
                rows = []
                error = str(exc)
            if not self._closing:
                try:
                    self.root.after(0, lambda: self._on_windows_scanned(gen, rows, error))
                except tk.TclError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_windows_scanned(self, gen, rows, error):
        if gen != self._scan_generation:
            return
        self._scan_in_progress = False
        self.refresh_btn.configure(state="normal", text="↻ LÀM MỚI")
        if error:
            self.add_log(f"Quét cửa sổ thất bại: {error}")
            self._set_target_status("error")
            return
        self.target_list = rows
        self._render_target_list()
        if self.target_window:
            self._update_target_status_live(quiet=True)
        else:
            self._set_target_status("unselected", f"{len(rows)} cửa sổ")
        self.add_log(f"Đã quét {len(rows)} cửa sổ ứng dụng đang mở.")

    def _render_target_list(self):
        if self.target_listbox is None:
            return
        query = self.target_search_var.get().strip().lower()
        self.target_visible_rows = []
        self.target_listbox.delete(0, "end")
        selected_hwnd = self.target_window.get("hwnd") if self.target_window else None
        selected_idx = None
        for row in self.target_list:
            proc = row.get("process") or "không rõ"
            flags = []
            if row.get("is_minimized"):
                flags.append("thu nhỏ")
            if row.get("is_hung"):
                flags.append("không phản hồi")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            line = f"{row['title']}  |  {proc}  |  PID {row['pid']}  |  HWND {row['hwnd']}{flag_str}"
            if query and query not in line.lower():
                continue
            idx = len(self.target_visible_rows)
            self.target_visible_rows.append(row)
            self.target_listbox.insert("end", line)
            if selected_hwnd and int(row["hwnd"]) == int(selected_hwnd):
                selected_idx = idx
        if selected_idx is not None:
            self.target_listbox.selection_set(selected_idx)
            self.target_listbox.see(selected_idx)

    def select_highlighted_target(self):
        if self.click_controller.is_active:
            messagebox.showwarning("Đang chạy", "Hãy dừng hoặc tạm dừng Auto Click trước khi đổi ứng dụng đích.")
            return
        if self.target_listbox is None:
            return
        selection = self.target_listbox.curselection()
        if not selection:
            messagebox.showinfo("Chưa chọn", "Hãy chọn một cửa sổ trong danh sách trước.")
            return
        row = self.target_visible_rows[int(selection[0])]
        self.target_manager.select(row)
        profile_key = self.target_manager.profile_key
        restored_profile = self.app_profiles.get(profile_key)

        if isinstance(restored_profile, dict):
            self._apply_profile(restored_profile)
            self.add_log(f"Đã khôi phục cấu hình riêng cho '{row['title']}' ({row['process']}).")
        else:
            if self.target_mode.get() == TARGET_MODE_FULLSCREEN:
                self.target_mode.set(TARGET_MODE_SELECTED)
            self.add_log(f"Đã chọn ứng dụng đích: {row['title']} | {row['process']} (PID {row['pid']}, HWND {row['hwnd']}).")

        self._sync_target_labels()
        self._update_target_status_live(quiet=True)
        self._save_config()

    def clear_target_window(self):
        if self.click_controller.is_active:
            messagebox.showwarning("Đang chạy", "Hãy dừng Auto Click trước khi xóa lựa chọn ứng dụng.")
            return
        self.target_manager.clear()
        self.target_mode.set(TARGET_MODE_FULLSCREEN)
        self._sync_target_labels()
        self._set_target_status("unselected")
        self._save_config()
        self.add_log("Đã xóa lựa chọn ứng dụng đích; chuyển về chế độ Toàn màn hình.")

    def delete_current_app_profile(self):
        if self.click_controller.is_active:
            messagebox.showwarning("Đang chạy", "Hãy dừng Auto Click trước khi xóa cấu hình ứng dụng.")
            return
        key = self.target_manager.profile_key
        if not key or key not in self.app_profiles:
            messagebox.showinfo("Chưa có cấu hình riêng", "Ứng dụng này chưa có cấu hình riêng đã lưu.")
            return
        app_label = self.target_manager.display_name()
        if not messagebox.askyesno("Xóa cấu hình riêng", f"Xóa cấu hình đã lưu riêng cho:\n{app_label}?"):
            return
        self.app_profiles.pop(key, None)
        self._save_config()
        self.add_log(f"Đã xóa cấu hình riêng của {app_label}.")

    def _on_mode_changed(self):
        mode = self.target_mode.get()
        if mode == TARGET_MODE_FULLSCREEN:
            self._set_target_status("selected" if self.target_window else "unselected", "Toàn màn hình")
        else:
            if not self.target_window:
                self._set_target_status("unselected")
            else:
                self._update_target_status_live(quiet=True)
        self._save_config()

    def _apply_profile(self, profile):
        t_mode = profile.get("target_mode")
        if t_mode in TARGET_MODES:
            self.target_mode.set(t_mode)
        c_mode = profile.get("coord_mode")
        if c_mode in COORD_MODES:
            self.coord_mode.set(c_mode)
        if "require_foreground" in profile:
            self.require_foreground.set(bool(profile.get("require_foreground")))
        if "interval" in profile:
            self.interval.set(str(profile["interval"]))
        if "click_limit" in profile:
            self.click_limit.set(str(profile["click_limit"]))
        if profile.get("click_button") in ("left", "right"):
            self.click_button.set(profile["click_button"])
        if profile.get("click_mode") in ("Chuột thật", "Click nền (thử nghiệm)"):
            self.click_mode.set(profile["click_mode"])
        positions = profile.get("positions")
        if isinstance(positions, list):
            self.click_positions = self._sanitize_positions(positions)
            self._refresh_positions_list()

    def _update_target_status_live(self, quiet=False):
        if not self.target_window:
            self._set_target_status("unselected")
            return None
        info = self.target_manager.verify_live(
            require_foreground=self.require_foreground.get(),
            paused=self.click_controller.is_paused,
        )
        code = info["status_code"]
        self._set_target_status(code)
        if not quiet and code in ("closed", "not_found", "unresponsive", "minimized"):
            label, _ = self.target_manager.status_meta(code)
            self.add_log(f"Trạng thái cửa sổ đích: {label}.")
        return info

    def _monitor_target_tick(self):
        if self._closing:
            return
        try:
            mode = self.target_mode.get()
            if mode == TARGET_MODE_MONITOR and self.target_window:
                info = self._update_target_status_live(quiet=True)
                params = self.click_controller.active_params or {}
                if params.get("mode") == "background":
                    info = self.target_manager.verify_live(require_foreground=False, paused=self.click_controller.is_paused)
                    self._set_target_status(info["status_code"])
                if info and self.click_controller.is_running and not info["can_click"]:
                    self._pause_due_to_target(info["status_code"])
            elif mode == TARGET_MODE_SELECTED and self.target_window and not self.click_controller.is_running:
                self._update_target_status_live(quiet=True)
        except Exception:
            pass
        try:
            self._monitor_poll_id = self.root.after(700, self._monitor_target_tick)
        except tk.TclError:
            self._monitor_poll_id = None

    # -------------------------------------------------------------------------
    # Coordinate capture & preview
    # -------------------------------------------------------------------------

    def _refresh_positions_list(self, select_index=None):
        if self.positions_listbox is None:
            return
        self.positions_listbox.delete(0, "end")
        for index, point in enumerate(self.click_positions, start=1):
            tag = "[TĐ]" if isinstance(point.get("target_relative"), dict) else "[MH]"
            win_info = point.get("window") or {}
            tname = (win_info.get("title") or win_info.get("process") or "")
            suffix = f" | {tname[:16]}" if tname else ""
            self.positions_listbox.insert("end", f"{index:02d} {tag} X={point['x']} Y={point['y']}{suffix}")
        if self.click_positions:
            chosen = select_index if select_index is not None else len(self.click_positions) - 1
            chosen = max(0, min(chosen, len(self.click_positions) - 1))
            self.positions_listbox.selection_clear(0, "end")
            self.positions_listbox.selection_set(chosen)
            self.positions_listbox.see(chosen)
            self.position_var.set(f"Đã lưu {len(self.click_positions)} vị trí ([TĐ]=tương đối, [MH]=màn hình)")
        else:
            self.position_var.set("Chưa có vị trí nào")

    def start_coordinate_capture(self):
        if pyautogui is None:
            messagebox.showerror("Thiếu thư viện", "Chưa cài PyAutoGUI. Hãy chạy: pip install -r requirements.txt")
            return
        if self.click_controller.is_active:
            messagebox.showwarning("Đang chạy Auto Click", "Hãy dừng Auto Click trước khi thêm vị trí.")
            return
        if self.capture_overlay is not None and self.capture_overlay.winfo_exists():
            self.capture_overlay.lift()
            return

        try:
            vx1, vy1, vx2, vy2 = self.window_manager.get_virtual_screen_bounds()
            screen_w = max(1, vx2 - vx1)
            screen_h = max(1, vy2 - vy1)
        except Exception as exc:
            messagebox.showerror("Không lấy được màn hình", str(exc))
            return

        overlay = tk.Toplevel(self.root)
        self.capture_overlay = overlay
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True)
        overlay.attributes("-alpha", 0.80)
        overlay.geometry(f"{screen_w}x{screen_h}+{vx1}+{vy1}")
        overlay.configure(bg="#0a111c")
        canvas = tk.Canvas(overlay, bg="#0a111c", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        self.capture_canvas = canvas
        self.capture_offset = (vx1, vy1)

        panel_width = max(320, min(680, screen_w - 40))
        center_x = screen_w // 2
        left = center_x - panel_width // 2
        right = center_x + panel_width // 2
        canvas.create_rectangle(left, 18, right, 126, fill="#111d2b", outline="#54cbb8", width=2)
        canvas.create_text(center_x, 42, text="CHỌN NHIỀU VỊ TRÍ CLICK", fill="#ffffff",
                           font=("Segoe UI", 17, "bold"))
        canvas.create_text(
            center_x, 72,
            text="Nhấp chuột TRÁI để lưu từng điểm  •  ENTER: hoàn tất  •  ESC: thoát",
            fill="#d9e7f2", font=("Segoe UI", 10)
        )
        self._capture_count_text = canvas.create_text(
            center_x, 101, text=f"Đã lưu {len(self.click_positions)} vị trí",
            fill="#73e2ce", font=("Segoe UI", 10, "bold")
        )
        self._capture_crosshair = (
            canvas.create_line(0, 0, screen_w, 0, fill="#5de5d0", width=1, dash=(5, 4)),
            canvas.create_line(0, 0, 0, screen_h, fill="#5de5d0", width=1, dash=(5, 4)),
            canvas.create_rectangle(-7, -7, 7, 7, outline="#ffffff", width=2),
        )
        self._capture_coord_text = canvas.create_text(
            18, screen_h - 24, anchor="w", text="X=0  Y=0", fill="#ffffff", font=("Consolas", 12, "bold")
        )
        canvas.bind("<Motion>", self._capture_mouse_move)
        canvas.bind("<Button-1>", self._capture_mouse_click)
        overlay.bind("<Return>", lambda _e: self.finish_coordinate_capture())
        overlay.bind("<Escape>", lambda _e: self.finish_coordinate_capture())
        canvas.bind("<Return>", lambda _e: self.finish_coordinate_capture())
        canvas.bind("<Escape>", lambda _e: self.finish_coordinate_capture())
        canvas.focus_set()
        overlay.grab_set()
        self.add_log("Đang chọn vị trí: nhấp chuột trái để thêm điểm; Enter hoặc Esc để hoàn tất.")

    def _capture_mouse_move(self, event):
        if self.capture_canvas is None:
            return
        ox, oy = getattr(self, "capture_offset", (0, 0))
        x_root, y_root = int(event.x_root), int(event.y_root)
        cx, cy = x_root - ox, y_root - oy
        w = self.capture_canvas.winfo_width()
        h = self.capture_canvas.winfo_height()
        line_h, line_v, box = self._capture_crosshair
        self.capture_canvas.coords(line_h, 0, cy, w, cy)
        self.capture_canvas.coords(line_v, cx, 0, cx, h)
        self.capture_canvas.coords(box, cx - 7, cy - 7, cx + 7, cy + 7)
        self.capture_canvas.itemconfigure(self._capture_coord_text, text=f"X={x_root}  Y={y_root}")

    def _capture_mouse_click(self, event):
        x, y = int(event.x_root), int(event.y_root)
        window_info = None
        overlay = self.capture_overlay
        try:
            if overlay is not None:
                overlay.withdraw()
                overlay.update_idletasks()
                overlay.update()
            if os.name == "nt":
                window_info = self.window_manager.describe_window_at_point(x, y)
        except Exception as exc:
            self.add_log(f"Không nhận diện được cửa sổ dưới tọa độ: {exc}")
        finally:
            if overlay is not None and overlay.winfo_exists():
                overlay.deiconify()
                overlay.attributes("-topmost", True)
                overlay.lift()
                overlay.update_idletasks()
                self.capture_canvas.focus_set()

        if any(int(p["x"]) == x and int(p["y"]) == y for p in self.click_positions):
            self.add_log(f"Vị trí ({x}, {y}) đã có trong danh sách; không thêm trùng.")
            return "break"

        item = {"x": x, "y": y}
        if window_info:
            item["window"] = window_info

        # Compute window-relative coordinates immediately if inside the selected target window.
        if self.target_window and os.name == "nt":
            rect = self.window_manager.get_window_rect(self.target_window)
            if rect:
                try:
                    item["target_relative"] = self.coord_manager.compute_relative(x, y, rect)
                except ValueError:
                    pass

        self.click_positions.append(item)
        self._refresh_positions_list(len(self.click_positions) - 1)
        self._save_config()
        target_desc = (window_info.get("title") or window_info.get("class")) if window_info else "màn hình"
        rel_note = " (đã lưu tọa độ tương đối)" if "target_relative" in item else ""
        self.add_log(f"Đã thêm vị trí {len(self.click_positions)}: ({x}, {y}) – {target_desc}{rel_note}.")
        if self.capture_canvas is not None and self._capture_count_text is not None:
            self.capture_canvas.itemconfigure(
                self._capture_count_text,
                text=f"Đã lưu {len(self.click_positions)} vị trí  •  Nhấp tiếp để thêm điểm khác"
            )
        return "break"

    def finish_coordinate_capture(self):
        overlay = self.capture_overlay
        self.capture_overlay = None
        self.capture_canvas = None
        self._capture_crosshair = None
        self._capture_coord_text = None
        self._capture_count_text = None
        if overlay is not None:
            try:
                overlay.grab_release()
                overlay.destroy()
            except tk.TclError:
                pass
        self._refresh_positions_list()
        self.add_log(f"Đã kết thúc chọn vị trí. Tổng cộng {len(self.click_positions)} vị trí.")

    def open_position_preview(self):
        """Show a visual preview of saved click markers, X/Y, target app & coord type."""
        if not self.click_positions:
            messagebox.showinfo("Chưa có vị trí", "Hãy chọn ít nhất một vị trí click trước khi xem trước.")
            return
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.destroy()

        win = tk.Toplevel(self.root)
        self.preview_window = win
        win.title("Xem trước vị trí click")
        win.geometry("680x500")
        win.configure(bg="#10151f")
        win.transient(self.root)

        app_name = self.target_manager.display_name() if self.target_window else "Toàn màn hình"
        c_mode = self.coord_mode.get()
        t_mode = self.target_mode.get()

        head = tk.Frame(win, bg="#10151f")
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text="XEM TRƯỚC VỊ TRÍ CLICK", bg="#10151f", fg="#f3f7fc",
                 font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(
            head,
            text=f"Ứng dụng: {app_name}   •   Chế độ: {t_mode}   •   Loại tọa độ: {c_mode}",
            bg="#10151f", fg="#8de1d0", font=("Segoe UI", 9), wraplength=640, justify="left"
        ).pack(anchor="w", pady=(3, 0))

        canvas = tk.Canvas(win, bg="#111a26", highlightbackground="#2c3c50", highlightthickness=1)
        canvas.pack(fill="both", expand=True, padx=18, pady=(4, 12))

        rect = None
        if self.target_window and os.name == "nt":
            try:
                rect = self.window_manager.get_window_rect(self.target_window)
            except Exception:
                rect = None
        if not rect:
            rect = self.window_manager.get_virtual_screen_bounds()

        left, top, right, bottom = rect
        rw = max(1, right - left)
        rh = max(1, bottom - top)

        cw, ch = 640, 340
        pad = 26
        scale = min((cw - 2 * pad) / rw, (ch - 2 * pad) / rh)
        draw_w, draw_h = rw * scale, rh * scale
        ox = (cw - draw_w) / 2
        oy = (ch - draw_h) / 2

        canvas.create_rectangle(ox, oy, ox + draw_w, oy + draw_h, fill="#182231", outline="#54cbb8", width=2)
        canvas.create_text(
            ox + 8, oy + 12, anchor="w",
            text=f"{app_name[:42]}  ({rw}x{rh} px)",
            fill="#aebed0", font=("Consolas", 8)
        )

        for idx, point in enumerate(self.click_positions, start=1):
            try:
                px, py = self.coord_manager.resolve_click_point(point, t_mode, c_mode, rect)
            except ValueError:
                px, py = int(point["x"]), int(point["y"])
            dx = ox + max(0.0, min(1.0, (px - left) / rw)) * draw_w
            dy = oy + max(0.0, min(1.0, (py - top) / rh)) * draw_h
            canvas.create_oval(dx - 8, dy - 8, dx + 8, dy + 8, fill="#167d70", outline="#ffffff", width=2)
            canvas.create_text(dx, dy, text=str(idx), fill="#ffffff", font=("Segoe UI", 8, "bold"))
            label_type = "TĐ" if isinstance(point.get("target_relative"), dict) and c_mode == COORD_MODE_RELATIVE else "MH"
            canvas.create_text(
                dx + 12, dy, anchor="w",
                text=f"({px}, {py}) [{label_type}]",
                fill="#dce5f0", font=("Consolas", 8)
            )

        tk.Button(
            win, text="ĐÓNG", command=win.destroy,
            bg="#26384b", fg="white", relief="flat", cursor="hand2",
            font=("Segoe UI", 9, "bold"), padx=16, pady=7
        ).pack(pady=(0, 14))

    def remove_selected_position(self):
        if self.positions_listbox is None:
            return
        selection = self.positions_listbox.curselection()
        if not selection:
            messagebox.showinfo("Chưa chọn vị trí", "Hãy chọn một vị trí trong danh sách để xóa.")
            return
        index = int(selection[0])
        removed = self.click_positions.pop(index)
        self._refresh_positions_list(min(index, len(self.click_positions) - 1) if self.click_positions else None)
        self._save_config()
        self.add_log(f"Đã xóa vị trí ({removed['x']}, {removed['y']}).")

    def clear_positions(self):
        if not self.click_positions:
            return
        if not messagebox.askyesno("Xóa toàn bộ vị trí", "Bạn có chắc muốn xóa tất cả vị trí đã lưu không?"):
            return
        self.click_positions.clear()
        self._refresh_positions_list()
        self._save_config()
        self.add_log("Đã xóa toàn bộ vị trí click.")

    # -------------------------------------------------------------------------
    # Validation, Click execution, Pause/Resume & Emergency Stop
    # -------------------------------------------------------------------------

    def _validated_settings(self):
        try:
            interval = float(self.interval.get().strip().replace(",", "."))
            limit = int(self.click_limit.get().strip())
        except ValueError:
            raise ValueError("Khoảng cách phải là số và số lần click phải là số nguyên.")
        if not self.click_positions:
            raise ValueError("Bạn chưa chọn vị trí nào. Nhấn CHỌN VỊ TRÍ rồi nhấp chuột trái lên màn hình.")
        if interval < 0.05 or interval > 3600:
            raise ValueError("Khoảng cách phải từ 0,05 đến 3600 giây.")
        if limit < 0:
            raise ValueError("Số lần click không được âm.")
        if self.click_button.get() not in ("left", "right"):
            raise ValueError("Hãy chọn nút chuột trái hoặc phải.")
        target_mode = self.target_mode.get()
        if target_mode not in TARGET_MODES:
            raise ValueError("Hãy chọn chế độ hoạt động hợp lệ.")
        coord_mode = self.coord_mode.get()
        if coord_mode not in COORD_MODES:
            raise ValueError("Hãy chọn loại tọa độ hợp lệ.")

        selected_click_mode = self.click_mode.get()
        if selected_click_mode not in ("Chuột thật", "Click nền (thử nghiệm)"):
            raise ValueError("Hãy chọn chế độ click hợp lệ.")
        mode = "background" if selected_click_mode == "Click nền (thử nghiệm)" else "foreground"

        effective_require_fg = bool(self.require_foreground.get())
        if target_mode != TARGET_MODE_FULLSCREEN:
            if not self.target_window:
                raise ValueError("Bạn chưa chọn ứng dụng đích. Hãy chọn cửa sổ trong mục ỨNG DỤNG ĐÍCH.")
            if mode == "background":
                if os.name != "nt":
                    raise ValueError("Click nền chỉ hỗ trợ Windows 10/11.")
                # Background clicking does not require the target window to stay in focus.
                effective_require_fg = False
            info = self.target_manager.verify_live(require_foreground=False, paused=False)
            if not info.get("exists") or info["status_code"] in ("closed", "not_found"):
                self._set_target_status(info["status_code"])
                raise ValueError("Cửa sổ đích không còn tồn tại hoặc đã đóng. Hãy bấm LÀM MỚI và chọn lại.")
            if info["status_code"] == "unresponsive":
                self._set_target_status("unresponsive")
                raise ValueError("Cửa sổ đích hiện không phản hồi.")
            if info["status_code"] == "minimized":
                self._set_target_status("minimized")
                raise ValueError("Cửa sổ đích đang bị thu nhỏ. Hãy khôi phục cửa sổ trước khi chạy.")
            rect = info["rect"] or self.window_manager.get_window_rect(self.target_window)
            if not rect:
                raise ValueError("Không đọc được kích thước cửa sổ đích.")
            self.coord_manager.prepare_points_for_target(self.click_positions, rect, coord_mode)
        else:
            if mode == "background":
                if os.name != "nt":
                    raise ValueError("Click nền chỉ hỗ trợ Windows.")
                for index, point in enumerate(self.click_positions, start=1):
                    win_info = point.get("window")
                    if not win_info:
                        raise ValueError(f"Vị trí {index} chưa lưu thông tin cửa sổ. Hãy chọn lại tọa độ.")
                    if int(win_info.get("client_x", -1)) < 0 or int(win_info.get("client_y", -1)) < 0:
                        raise ValueError(f"Vị trí {index} nằm ngoài vùng nội dung của cửa sổ.")
            else:
                bounds = self.window_manager.get_virtual_screen_bounds()
                self.coord_manager.validate_screen_bounds(self.click_positions, bounds)

        return {
            "interval": interval,
            "limit": limit,
            "button": self.click_button.get(),
            "mode": mode,
            "target_mode": target_mode,
            "coord_mode": coord_mode,
            "require_foreground": effective_require_fg,
        }

    def start_clicking(self):
        if pyautogui is None and self.click_mode.get() != "Click nền (thử nghiệm)":
            messagebox.showerror("Thiếu thư viện", "Chưa cài PyAutoGUI. Hãy chạy: pip install -r requirements.txt")
            return
        if self.click_controller.is_running:
            return
        try:
            params = self._validated_settings()
        except ValueError as exc:
            messagebox.showwarning("Kiểm tra thiết lập", str(exc))
            return

        self._save_config()
        self.counter_var.set("0 lần click")
        if params["mode"] == "foreground" and params["target_mode"] != TARGET_MODE_FULLSCREEN and params["require_foreground"]:
            info = self.target_manager.verify_live(require_foreground=True, paused=False)
            if not info.get("can_click"):
                self._begin_focus_countdown(params, 3)
                return
        self._launch_clicking(params)

    def _begin_focus_countdown(self, params, seconds_left):
        if self._closing:
            return
        if seconds_left <= 0:
            self._launch_clicking(params)
            return
        app_name = self.target_manager.display_name()
        self.status_var.set(f"CHUYỂN SANG ỨNG DỤNG ĐÍCH ({seconds_left}s)")
        self.status_label.configure(fg="#f0b46d")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        if seconds_left == 3:
            self.add_log(f"Đếm ngược 3 giây: hãy chuyển sang cửa sổ {app_name} để bắt đầu click.")
        self._countdown_id = self.root.after(1000, lambda: self._begin_focus_countdown(params, seconds_left - 1))

    def _launch_clicking(self, params):
        self._countdown_id = None
        self._set_click_state_ui("ĐANG CHẠY", "#8de1d0")
        click_label = "Click nền" if params["mode"] == "background" else "Chuột thật"
        self.add_log(
            f"Bắt đầu {click_label} ({params['target_mode']} | {params['coord_mode']}) "
            f"qua {len(self.click_positions)} vị trí, mỗi {params['interval']:g}s."
        )
        if params["mode"] == "background" and params["target_mode"] != TARGET_MODE_FULLSCREEN:
            self.add_log("Lưu ý: Click nền gửi thông điệp Windows; nếu game không nhận click, hãy chuyển về Chuột thật.")
        self.click_controller.start(params, self._click_step)

    def _pause_due_to_target(self, status_code):
        if self.click_controller.pause():
            label, _ = self.target_manager.status_meta(status_code)
            self._set_target_status(status_code)
            self._set_click_state_ui("ĐANG TẠM DỪNG", "#f0b46d")
            self.add_log(f"Tự động tạm dừng: {label}. Không click sang ứng dụng khác.")

    def _click_step(self, token, params):
        if not self.click_controller.is_running or token != self.click_controller.loop_token:
            return
        try:
            target_mode = params["target_mode"]
            coord_mode = params["coord_mode"]
            point_index = self.click_controller.clicks_done % len(self.click_positions)
            point = self.click_positions[point_index]
            rect = None

            if target_mode != TARGET_MODE_FULLSCREEN:
                info = self.target_manager.verify_live(
                    require_foreground=params["require_foreground"],
                    paused=False,
                )
                if not info["can_click"]:
                    self._pause_due_to_target(info["status_code"])
                    return
                self._set_target_status("active")
                rect = info["rect"]

            x, y = self.coord_manager.resolve_click_point(point, target_mode, coord_mode, rect)

            if params["mode"] == "background":
                self.window_manager.background_click(
                    point,
                    params["button"],
                    target_window=self.target_window if target_mode != TARGET_MODE_FULLSCREEN else None,
                    screen_xy=(x, y) if target_mode != TARGET_MODE_FULLSCREEN else None,
                )
            else:
                pyautogui.click(x=x, y=y, button=params["button"])

            self.click_controller.clicks_done += 1
            done = self.click_controller.clicks_done
            self.counter_var.set(f"{done} lần click")
            if done == 1 or done % 10 == 0:
                self.add_log(f"Click lần {done} tại vị trí {point_index + 1}: ({x}, {y}).")

            if params["limit"] != 0 and done >= params["limit"]:
                self.stop_clicking(completed=True)
                return

            self.click_controller.schedule_next(
                token, max(1, int(params["interval"] * 1000)), self._click_step, params
            )
        except Exception as exc:
            self.stop_clicking(completed=False)
            self.add_log(f"Đã dừng do lỗi: {exc}")
            messagebox.showerror("Đã dừng thao tác", f"Auto Click đã dừng.\n\n{exc}")

    def toggle_pause(self):
        if self.click_controller.is_running:
            if self.click_controller.pause():
                self._set_click_state_ui("ĐANG TẠM DỪNG", "#f0b46d")
                if self.target_window:
                    self._set_target_status("paused")
                self.add_log("Đã tạm dừng Auto Click.")
        elif self.click_controller.is_paused:
            params = self.click_controller.active_params
            if not params:
                self.stop_clicking()
                return
            if params["target_mode"] != TARGET_MODE_FULLSCREEN:
                info = self.target_manager.verify_live(
                    require_foreground=params["require_foreground"],
                    paused=False,
                )
                if not info["can_click"]:
                    label, _ = self.target_manager.status_meta(info["status_code"])
                    self._set_target_status(info["status_code"])
                    messagebox.showwarning(
                        "Chưa thể tiếp tục",
                        f"Cửa sổ đích đang ở trạng thái: {label}.\nHãy đưa cửa sổ về trạng thái hoạt động trước."
                    )
                    return
            self._set_click_state_ui("ĐANG CHẠY", "#8de1d0")
            self.add_log("Tiếp tục Auto Click.")
            self.click_controller.resume(self._click_step)

    def _cancel_countdown(self):
        cid = getattr(self, "_countdown_id", None)
        if cid is not None:
            try:
                self.root.after_cancel(cid)
            except tk.TclError:
                pass
            self._countdown_id = None

    def emergency_stop(self):
        self._cancel_countdown()
        was_active = self.click_controller.stop()
        self._set_click_state_ui("ĐÃ DỪNG KHẨN CẤP", "#f08c7d")
        if self.target_window:
            self._update_target_status_live(quiet=True)
        if was_active:
            self.add_log("⛔ ĐÃ DỪNG KHẨN CẤP toàn bộ vòng lặp Auto Click.")

    def stop_clicking(self, completed=False):
        self._cancel_countdown()
        was_active = self.click_controller.stop()
        self._set_click_state_ui(
            "HOÀN TẤT" if completed else "ĐÃ DỪNG",
            "#8de1d0" if completed else "#f0b46d",
        )
        if was_active:
            self.add_log("Đã hoàn tất đủ số lần click." if completed else "Đã dừng Auto Click.")

    def _poll_global_escape(self):
        if self._closing:
            return
        try:
            if os.name == "nt":
                import ctypes
                is_down = bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
                if is_down and not self._escape_down:
                    self._handle_escape()
                self._escape_down = is_down
        except Exception:
            pass
        try:
            self._escape_poll_id = self.root.after(40, self._poll_global_escape)
        except tk.TclError:
            self._escape_poll_id = None

    def _handle_escape(self):
        if self.capture_overlay is not None:
            self.finish_coordinate_capture()
        elif self.click_controller.is_active:
            self.emergency_stop()

    # -------------------------------------------------------------------------
    # Config persistence (global + per-application profiles)
    # -------------------------------------------------------------------------

    @staticmethod
    def _sanitize_positions(raw_list):
        cleaned = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                x, y = int(item["x"]), int(item["y"])
            except (KeyError, TypeError, ValueError):
                continue
            if any(p["x"] == x and p["y"] == y for p in cleaned):
                continue
            restored = {"x": x, "y": y}
            if isinstance(item.get("window"), dict):
                restored["window"] = item["window"]
            if isinstance(item.get("target_relative"), dict):
                rel = item["target_relative"]
                try:
                    rx, ry = float(rel["x"]), float(rel["y"])
                    restored["target_relative"] = {
                        "x": max(0.0, min(1.0, rx)),
                        "y": max(0.0, min(1.0, ry)),
                        "ref_width": int(rel.get("ref_width", 0)),
                        "ref_height": int(rel.get("ref_height", 0)),
                    }
                except (KeyError, TypeError, ValueError):
                    pass
            cleaned.append(restored)
        return cleaned

    def _save_config(self):
        if self.target_window and self.target_manager.profile_key:
            self.app_profiles[self.target_manager.profile_key] = self.settings_manager.build_profile_snapshot(
                self.target_window,
                self.target_mode.get(),
                self.coord_mode.get(),
                self.require_foreground.get(),
                self.click_positions,
                self.interval.get(),
                self.click_limit.get(),
                self.click_button.get(),
                self.click_mode.get(),
            )
        data = {
            "positions": self.click_positions,
            "interval": self.interval.get(),
            "click_limit": self.click_limit.get(),
            "click_button": self.click_button.get(),
            "click_mode": self.click_mode.get(),
            "target_mode": self.target_mode.get(),
            "coord_mode": self.coord_mode.get(),
            "require_foreground": bool(self.require_foreground.get()),
            "target_window": self.target_window,
            "app_profiles": self.app_profiles,
        }
        try:
            self.settings_manager.save(data)
        except OSError as exc:
            self.add_log(f"Không lưu được cấu hình: {exc}")

    def _load_config(self):
        data = self.settings_manager.load()
        status = data.get("_status")
        if status == "missing":
            self._refresh_positions_list()
            return
        if status == "corrupt":
            self.add_log(
                f"Tệp cấu hình cũ bị lỗi ({data.get('_error')}); "
                "đã sao lưu và khởi tạo cấu hình mặc định an toàn."
            )
            self._refresh_positions_list()
            return

        loaded_profiles = data.get("app_profiles")
        if isinstance(loaded_profiles, dict):
            self.app_profiles = {
                str(k): v for k, v in loaded_profiles.items() if isinstance(v, dict)
            }

        loaded_positions = data.get("positions")
        if isinstance(loaded_positions, list):
            self.click_positions = self._sanitize_positions(loaded_positions)
        elif "x" in data and "y" in data:
            try:
                self.click_positions = [{"x": int(data["x"]), "y": int(data["y"])}]
                self.add_log("Đã chuyển tọa độ cũ sang danh sách vị trí click.")
            except (TypeError, ValueError):
                pass

        self.interval.set(str(data.get("interval", self.interval.get())))
        self.click_limit.set(str(data.get("click_limit", self.click_limit.get())))
        if data.get("click_button") in ("left", "right"):
            self.click_button.set(data["click_button"])
        if data.get("click_mode") in ("Chuột thật", "Click nền (thử nghiệm)"):
            self.click_mode.set(data["click_mode"])
        if data.get("target_mode") in TARGET_MODES:
            self.target_mode.set(data["target_mode"])
        if data.get("coord_mode") in COORD_MODES:
            self.coord_mode.set(data["coord_mode"])
        if "require_foreground" in data:
            self.require_foreground.set(bool(data["require_foreground"]))

        saved_target = data.get("target_window")
        if isinstance(saved_target, dict) and (saved_target.get("title") or saved_target.get("process")):
            self.target_manager.select(saved_target)
            self._sync_target_labels()
            if os.name == "nt":
                self._update_target_status_live(quiet=True)
            else:
                self._set_target_status("not_found", "cần kiểm tra trên Windows")

        self._refresh_positions_list()
        self.add_log(f"Đã tải cấu hình ({len(self.click_positions)} vị trí, {len(self.app_profiles)} hồ sơ ứng dụng).")

    # -------------------------------------------------------------------------
    # GitHub Releases Updater (version-synced User-Agent)
    # -------------------------------------------------------------------------

    def _load_update_config(self):
        path = os.path.join(self.base_dir, UPDATE_CONFIG_FILE)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.update_config = {
                "owner": str(data.get("owner") or DEFAULT_UPDATE_OWNER).strip(),
                "repo": str(data.get("repo") or DEFAULT_UPDATE_REPO).strip(),
            }
        except FileNotFoundError:
            pass
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            self.add_log(f"Không đọc được cấu hình cập nhật: {exc}")

    def _save_update_config(self):
        self.update_config = {
            "owner": self.update_owner_var.get().strip(),
            "repo": self.update_repo_var.get().strip(),
        }
        path = os.path.join(self.base_dir, UPDATE_CONFIG_FILE)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.update_config, f, ensure_ascii=False, indent=2)
            self.add_log("Đã lưu kho GitHub dùng để cập nhật.")
            return True
        except OSError as exc:
            messagebox.showerror("Không lưu được", f"Không lưu được cấu hình cập nhật.\n\n{exc}")
            return False

    def open_update_window(self):
        if self.update_window is not None and self.update_window.winfo_exists():
            self.update_window.lift()
            return
        win = tk.Toplevel(self.root)
        self.update_window = win
        win.title("Cập nhật Vision Clicker")
        win.geometry("560x430")
        win.resizable(False, False)
        win.configure(bg="#10151f")
        win.transient(self.root)

        tk.Label(win, text="CẬP NHẬT VISION CLICKER", bg="#10151f", fg="#f3f7fc",
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=22, pady=(20, 4))
        tk.Label(win, text=f"Phiên bản đang sử dụng: {APP_VERSION}", bg="#10151f", fg="#9aabc0",
                 font=("Segoe UI", 10)).pack(anchor="w", padx=22, pady=(0, 16))

        form = tk.Frame(win, bg="#182231", highlightbackground="#2a384b", highlightthickness=1)
        form.pack(fill="x", padx=22, pady=(0, 12))
        tk.Label(form, text="Tài khoản / tổ chức GitHub", bg="#182231", fg="#aebed0",
                 font=("Segoe UI", 9)).pack(anchor="w", padx=14, pady=(12, 5))
        self.update_owner_var.set(self.update_config.get("owner", ""))
        tk.Entry(form, textvariable=self.update_owner_var, bg="#111a26", fg="#f0f5fb",
                 insertbackground="white", relief="flat", font=("Segoe UI", 10)).pack(fill="x", padx=14, ipady=7)
        tk.Label(form, text="Tên repository (kho mã nguồn)", bg="#182231", fg="#aebed0",
                 font=("Segoe UI", 9)).pack(anchor="w", padx=14, pady=(10, 5))
        self.update_repo_var.set(self.update_config.get("repo", ""))
        tk.Entry(form, textvariable=self.update_repo_var, bg="#111a26", fg="#f0f5fb",
                 insertbackground="white", relief="flat", font=("Segoe UI", 10)).pack(fill="x", padx=14, ipady=7, pady=(0, 14))

        tk.Label(win, textvariable=self.update_status_var, bg="#10151f", fg="#8de1d0",
                 font=("Segoe UI", 9), wraplength=510, justify="left").pack(anchor="w", padx=22, pady=(2, 12))
        actions = tk.Frame(win, bg="#10151f")
        actions.pack(fill="x", padx=22)
        tk.Button(actions, text="LƯU CẤU HÌNH", command=self._save_update_config,
                  bg="#26384b", fg="#eaf2fb", activebackground="#344b62", activeforeground="white",
                  relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=10).pack(side="left")
        self.update_check_button = tk.Button(
            actions, text="KIỂM TRA CẬP NHẬT", command=self.check_for_updates,
            bg="#167d70", fg="white", activebackground="#219687", activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=10
        )
        self.update_check_button.pack(side="right")

        tk.Label(
            win,
            text=(f"Cần repository GitHub công khai có Release mới nhất và tệp đính kèm "
                  f"tên chính xác: {UPDATE_ASSET_NAME}.\n"
                  "Cập nhật sẽ không ghi đè cấu hình cá nhân (vision_clicker_config.json)."),
            bg="#10151f", fg="#8798ad", font=("Segoe UI", 8), wraplength=510, justify="left"
        ).pack(anchor="w", padx=22, pady=(18, 0))
        win.protocol("WM_DELETE_WINDOW", self._close_update_window)

    def _close_update_window(self):
        if self.update_window is not None:
            self.update_window.destroy()
        self.update_window = None
        self.update_check_button = None

    def auto_check_for_updates(self):
        if self.update_busy or self._closing or self.click_controller.is_active:
            return
        owner = str(self.update_config.get("owner") or DEFAULT_UPDATE_OWNER).strip()
        repo = str(self.update_config.get("repo") or DEFAULT_UPDATE_REPO).strip()
        if not owner or not repo or "/" in owner or "/" in repo:
            return
        self.update_busy = True
        self.update_status_var.set("Đang tự kiểm tra phiên bản mới...")
        threading.Thread(target=self._check_release_worker, args=(owner, repo, True), daemon=True).start()

    def check_for_updates(self):
        if self.update_busy:
            return
        if self.click_controller.is_active:
            messagebox.showwarning("Đang chạy Auto Click", "Hãy dừng Auto Click trước khi kiểm tra hoặc cài cập nhật.")
            return
        owner = self.update_owner_var.get().strip()
        repo = self.update_repo_var.get().strip()
        if not owner or not repo or "/" in owner or "/" in repo:
            messagebox.showwarning("Thiếu cấu hình", "Nhập tài khoản GitHub và tên repository, sau đó bấm LƯU CẤU HÌNH.")
            return
        if not self._save_update_config():
            return
        self.update_busy = True
        self.update_status_var.set("Đang kết nối GitHub để kiểm tra phiên bản mới...")
        if self.update_check_button is not None:
            self.update_check_button.configure(state="disabled")
        threading.Thread(target=self._check_release_worker, args=(owner, repo, False), daemon=True).start()

    def _check_release_worker(self, owner, repo, automatic=False):
        url = f"https://github.com/{owner}/{repo}/releases.atom"
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": f"VisionClicker-Updater/{APP_VERSION}",
                    "Accept": "application/atom+xml, application/xml, text/xml",
                },
            )
            with urllib.request.urlopen(request, timeout=25) as response:
                raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Dữ liệu Release vượt quá giới hạn cho phép.")
            root = ET.fromstring(raw)
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            entry = root.find("atom:entry", ns)
            if entry is None:
                raise ValueError("Repository chưa có Release công khai.")
            release_link = None
            for link in entry.findall("atom:link", ns):
                href = link.attrib.get("href", "")
                if "/releases/tag/" in href:
                    release_link = href
                    break
            if not release_link:
                raise ValueError("Không xác định được tag của Release mới nhất.")
            tag = release_link.rstrip("/").rsplit("/", 1)[-1]
            summary = entry.findtext("atom:summary", default="", namespaces=ns)
            asset_url = f"https://github.com/{owner}/{repo}/releases/latest/download/{UPDATE_ASSET_NAME}"
            release = {
                "tag_name": tag,
                "body": summary,
                "assets": [{"name": UPDATE_ASSET_NAME, "browser_download_url": asset_url}],
            }
            callback = self._on_auto_release_checked if automatic else self._on_release_checked
            self.root.after(0, lambda: callback(release, None))
        except Exception as exc:
            callback = self._on_auto_release_checked if automatic else self._on_release_checked
            self.root.after(0, lambda error=str(exc): callback(None, error))

    def _on_auto_release_checked(self, release, error):
        self.update_busy = False
        if self.update_check_button is not None:
            self.update_check_button.configure(state="normal")
        if error:
            self.update_status_var.set("Chưa kiểm tra được cập nhật; bạn vẫn có thể dùng ứng dụng bình thường.")
            self.add_log(f"Kiểm tra cập nhật tự động thất bại: {error}")
            return
        remote_version = str(release.get("tag_name", "")).strip()
        if not remote_version or _version_key(remote_version) <= _version_key(APP_VERSION):
            self.update_status_var.set(f"Đang dùng bản mới nhất ({APP_VERSION}).")
            return
        asset = next((i for i in release.get("assets", []) if i.get("name") == UPDATE_ASSET_NAME), None)
        if asset is None:
            self.update_status_var.set(f"Có bản {remote_version} nhưng thiếu tệp {UPDATE_ASSET_NAME}.")
            return
        self.update_status_var.set(f"Đã tìm thấy phiên bản mới {remote_version}.")
        if messagebox.askyesno(
            "Có bản cập nhật mới",
            f"Bạn đang dùng Vision Clicker {APP_VERSION}.\nĐã có phiên bản {remote_version}.\n\nTải bản cập nhật ngay?"
        ):
            self._download_update(asset.get("browser_download_url", ""), remote_version)

    def _on_release_checked(self, release, error):
        self.update_busy = False
        if self.update_check_button is not None:
            self.update_check_button.configure(state="normal")
        if error:
            self.update_status_var.set("Không kiểm tra được cập nhật.")
            self.add_log(f"Kiểm tra cập nhật thất bại: {error}")
            messagebox.showerror("Lỗi cập nhật", f"Không lấy được thông tin Release từ GitHub.\n\n{error}")
            return
        remote_version = str(release.get("tag_name", "")).strip()
        if not remote_version:
            self.update_status_var.set("Release mới nhất không có tag phiên bản hợp lệ.")
            return
        if _version_key(remote_version) <= _version_key(APP_VERSION):
            self.update_status_var.set(f"Bạn đang dùng phiên bản mới nhất ({APP_VERSION}).")
            messagebox.showinfo("Không có bản mới", f"Bạn đang sử dụng phiên bản mới nhất ({APP_VERSION}).")
            return
        asset = next((i for i in release.get("assets", []) if i.get("name") == UPDATE_ASSET_NAME), None)
        if asset is None:
            self.update_status_var.set(f"Release {remote_version} chưa có {UPDATE_ASSET_NAME}.")
            messagebox.showwarning("Thiếu tệp cập nhật", f"Release {remote_version} chưa đính kèm {UPDATE_ASSET_NAME}.")
            return
        release_notes = (release.get("body") or "Không có ghi chú phát hành.").strip()
        if len(release_notes) > 1200:
            release_notes = release_notes[:1200] + "..."
        if messagebox.askyesno(
            "Có phiên bản mới",
            f"Đang dùng: {APP_VERSION}\nPhiên bản mới: {remote_version}\n\n"
            f"Ghi chú phát hành:\n{release_notes}\n\nTải và cập nhật ngay?"
        ):
            self._download_update(asset.get("browser_download_url", ""), remote_version)

    def _download_update(self, url, remote_version):
        if not url.startswith("https://github.com/"):
            messagebox.showerror("Liên kết không hợp lệ", "GitHub không trả về liên kết tải hợp lệ.")
            return
        self.update_busy = True
        self.update_status_var.set(f"Đang tải phiên bản {remote_version}...")
        if self.update_check_button is not None:
            self.update_check_button.configure(state="disabled")
        threading.Thread(target=self._download_update_worker, args=(url, remote_version), daemon=True).start()

    def _download_update_worker(self, url, remote_version):
        archive_path = os.path.join(self.base_dir, "VisionClicker_update_download.zip")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": f"VisionClicker-Updater/{APP_VERSION}"})
            with urllib.request.urlopen(request, timeout=60) as response:
                size = response.headers.get("Content-Length")
                if size and int(size) > 50 * 1024 * 1024:
                    raise ValueError("Gói cập nhật lớn hơn giới hạn 50 MB.")
                data = response.read(50 * 1024 * 1024 + 1)
            if len(data) > 50 * 1024 * 1024:
                raise ValueError("Gói cập nhật lớn hơn giới hạn 50 MB.")
            with open(archive_path, "wb") as f:
                f.write(data)
            with zipfile.ZipFile(archive_path, "r") as zf:
                names = zf.namelist()
                allowed = {"vision_clicker.py", "vision_clicker_updater.py", "requirements.txt", "README.txt", "version.txt"}
                if any(name not in allowed for name in names) or len(names) != len(set(names)):
                    raise ValueError("Gói cập nhật có cấu trúc tệp không hợp lệ.")
                if not {"vision_clicker.py", "vision_clicker_updater.py", "version.txt"}.issubset(set(names)):
                    raise ValueError("Gói cập nhật thiếu tệp chương trình hoặc version.txt.")
                packaged_version = zf.read("version.txt").decode("utf-8").strip()
                if _version_key(packaged_version) != _version_key(remote_version):
                    raise ValueError("Phiên bản trong gói ZIP không khớp với phiên bản Release.")
                bad_member = zf.testzip()
                if bad_member:
                    raise ValueError(f"Tệp ZIP bị lỗi: {bad_member}")
            self.root.after(0, lambda: self._on_update_downloaded(archive_path, remote_version, None))
        except Exception as exc:
            try:
                if os.path.exists(archive_path):
                    os.remove(archive_path)
            except OSError:
                pass
            self.root.after(0, lambda error=str(exc): self._on_update_downloaded(None, remote_version, error))

    def _on_update_downloaded(self, archive_path, remote_version, error):
        self.update_busy = False
        if self.update_check_button is not None:
            self.update_check_button.configure(state="normal")
        if error:
            self.update_status_var.set("Tải hoặc kiểm tra gói cập nhật thất bại.")
            self.add_log(f"Tải cập nhật thất bại: {error}")
            messagebox.showerror("Không thể cập nhật", error)
            return
        if not messagebox.askyesno(
            "Sẵn sàng cập nhật",
            f"Đã tải và kiểm tra gói {remote_version}. Ứng dụng sẽ đóng để thay tệp rồi tự mở lại.\n\nTiếp tục?"
        ):
            self.update_status_var.set("Đã tải gói cập nhật nhưng chưa cài đặt.")
            return
        updater_path = os.path.join(self.base_dir, "vision_clicker_updater.py")
        if not os.path.isfile(updater_path):
            messagebox.showerror("Thiếu trình cập nhật", "Không tìm thấy vision_clicker_updater.py trong thư mục ứng dụng.")
            return
        app_script = os.path.abspath(__file__)
        args = [
            sys.executable, updater_path, "--pid", str(os.getpid()),
            "--archive", archive_path, "--target", self.base_dir, "--restart", app_script,
        ]
        try:
            creation_flags = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
            subprocess.Popen(args, cwd=self.base_dir, creationflags=creation_flags, close_fds=True)
            self.root.after(300, self.root.destroy)
        except Exception as exc:
            messagebox.showerror("Không khởi động được trình cập nhật", str(exc))

    def on_close(self):
        self._closing = True
        for timer_attr in ("_escape_poll_id", "_monitor_poll_id"):
            tid = getattr(self, timer_attr, None)
            if tid is not None:
                try:
                    self.root.after_cancel(tid)
                except tk.TclError:
                    pass
                setattr(self, timer_attr, None)
        if self.capture_overlay is not None:
            self.finish_coordinate_capture()
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.destroy()
        self.click_controller.stop()
        self._save_config()
        self.root.destroy()


def main():
    enable_windows_dpi_awareness()
    root = tk.Tk()
    app = VisionClickerApp(root)
    if pyautogui is None:
        app.add_log("CHƯA CÀI PyAutoGUI: chạy pip install -r requirements.txt để bật điều khiển chuột.")
    root.mainloop()


if __name__ == "__main__":
    main()
