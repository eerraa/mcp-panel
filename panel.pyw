"""Launch the loopback MCP Panel WebUI, with an optional Windows tray menu."""
import argparse
import ctypes
import json
import os
import sys
import threading
import webbrowser
from http.client import HTTPConnection, HTTPException
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n
import manage
import web_server

# Keep the existing read-only comparison helpers available to source users.
normalize = web_server.normalize
difference_notes = web_server.difference_notes
CLIENT_BY_APP = {label: c for c, label in web_server.LABELS.items()}
FILES = {label: manage.HOME / manage.CLIENTS[c] for label, c in CLIENT_BY_APP.items()}


def snapshot():
    clients, rows = web_server.snapshot()
    errors = {c["label"]: c["error"] for c in clients if c["error"]}
    modes = {c["label"]: c["indexed"] for c in clients if c["connected"] and not c["error"]}
    return rows, errors, modes


def get(port, path, timeout=5):
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException(f"{path} returned {response.status}")
        if path == "/":
            return response.read()
        return json.loads(response.read(65536 if path == "/api/health" else None))
    finally:
        connection.close()


def running(port):
    try:
        result = get(port, "/api/health", .4)
        return isinstance(result, dict) and result.get("app") == "mcp-panel"
    except (OSError, HTTPException, ValueError):
        return False


def open_panel(port):
    try:
        webbrowser.open(f"http://127.0.0.1:{port}/")
    except (OSError, webbrowser.Error):
        pass


def self_test():
    if getattr(sys, "frozen", False):
        manage.oauth_runtime()
    with web_server.create_server(0) as server:
        worker = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        worker.start()
        try:
            for endpoint in ("health", "state", "usage", "recommendations", "clients/other"):
                payload = get(server.server_port, "/api/" + endpoint)
                if payload.get("ok") is not True:
                    raise RuntimeError("Failed API check for " + endpoint)
                if endpoint == "health" and (payload.get("app") != "mcp-panel"
                                              or payload.get("language") != i18n.LANGUAGE):
                    raise RuntimeError("Invalid panel identity or language.")
            if (server.web_dir / "index.html").is_file() and not get(server.server_port, "/"):
                raise RuntimeError("Empty WebUI.")
        finally:
            server.shutdown()
            worker.join()


class Tray(threading.Thread):
    """Own the hidden notification window and its message queue on one thread."""
    def __init__(self, server):
        super().__init__(daemon=True, name="panel-tray")
        self.server = server
        self.hwnd = None
        self.stopping = threading.Event()

    def close(self):
        self.stopping.set()
        if self.hwnd:
            self.user.PostMessageW(self.hwnd, 0x10, 0, 0)
        self.join(timeout=2)

    def run(self):
        try:
            self.show()
        except Exception:
            # A missing shell or icon must not prevent access to the WebUI.
            return

    def show(self):
        from ctypes import wintypes as w
        user = self.user = ctypes.WinDLL("user32")
        shell = ctypes.WinDLL("shell32")
        kernel = ctypes.WinDLL("kernel32")
        proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WindowClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("wndProc", proc), ("clsExtra", ctypes.c_int),
                        ("wndExtra", ctypes.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
                        ("cursor", w.HANDLE), ("background", w.HBRUSH), ("menu", w.LPCWSTR),
                        ("name", w.LPCWSTR)]

        class NotifyIcon(ctypes.Structure):
            _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("uid", w.UINT), ("flags", w.UINT),
                        ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128),
                        ("state", w.DWORD), ("stateMask", w.DWORD), ("info", w.WCHAR * 256),
                        ("version", w.UINT), ("title", w.WCHAR * 64), ("infoFlags", w.DWORD),
                        ("guid", ctypes.c_byte * 16), ("balloonIcon", w.HICON)]

        kernel.GetModuleHandleW.restype = w.HMODULE
        user.DefWindowProcW.restype = ctypes.c_ssize_t
        user.DefWindowProcW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        user.CreateWindowExW.restype = w.HWND
        user.CreatePopupMenu.restype = w.HMENU
        user.LoadImageW.restype = w.HANDLE
        user.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        instance = w.HINSTANCE(kernel.GetModuleHandleW(None))
        cls_name = "McpPanelTray" + str(os.getpid())
        notify = 0x8001

        @proc
        def handle(hwnd, message, wp, lp):
            if message == notify:
                if lp == 0x203:  # WM_LBUTTONDBLCLK
                    open_panel(self.server.server_port)
                elif lp == 0x205:  # WM_RBUTTONUP
                    point = w.POINT()
                    user.GetCursorPos(ctypes.byref(point))
                    user.SetForegroundWindow(w.HWND(hwnd))
                    choice = user.TrackPopupMenu(menu, 0x102, point.x, point.y, 0, w.HWND(hwnd), None)
                    if choice == 1:
                        open_panel(self.server.server_port)
                    elif choice == 2:
                        self.server.shutdown()
                        user.PostQuitMessage(0)
                return 0
            if message == 0x10:  # WM_CLOSE
                user.PostQuitMessage(0)
                return 0
            return user.DefWindowProcW(hwnd, message, wp, lp)

        cls = WindowClass(wndProc=handle, instance=instance, name=cls_name)
        if not user.RegisterClassW(ctypes.byref(cls)):
            return
        menu = icon = data = None
        try:
            hwnd = user.CreateWindowExW(0, cls_name, "MCP Panel", 0, 0, 0, 0, 0, None, None, instance, None)
            if not hwnd:
                return
            self.hwnd = hwnd
            menu = w.HMENU(user.CreatePopupMenu())
            icon = w.HICON(user.LoadImageW(None, str(web_server.resource_dir() / "panel.ico"), 1, 0, 0, 0x50))
            if not menu or not icon:
                return
            user.AppendMenuW(menu, 0, 1, "Open MCP Panel")
            user.AppendMenuW(menu, 0, 2, "Exit")
            data = NotifyIcon(size=ctypes.sizeof(NotifyIcon), hwnd=hwnd, uid=1, flags=7,
                              message=notify, icon=icon, tip="MCP Panel")
            if not shell.Shell_NotifyIconW(0, ctypes.byref(data)):
                return
            msg = w.MSG()
            while not self.stopping.is_set() and user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user.TranslateMessage(ctypes.byref(msg))
                user.DispatchMessageW(ctypes.byref(msg))
        finally:
            if data:
                shell.Shell_NotifyIconW(2, ctypes.byref(data))
            if icon:
                user.DestroyIcon(icon)
            if menu:
                user.DestroyMenu(menu)
            if self.hwnd:
                user.DestroyWindow(w.HWND(self.hwnd))
                self.hwnd = None
            user.UnregisterClassW(cls_name, instance)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=web_server.DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--expect-language", choices=("en", "ko"))
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535.")
    if args.expect_language and i18n.LANGUAGE != args.expect_language:
        return 1
    if args.self_test:
        self_test()
        return 0
    if args.port and running(args.port):
        if not args.no_browser:
            open_panel(args.port)
        return 0
    try:
        server = web_server.create_server(args.port)
    except OSError:
        if not args.port or not running(args.port):
            raise
        if not args.no_browser:
            open_panel(args.port)
        return 0
    with server:
        tray = None
        if os.name == "nt" and not args.no_tray:
            tray = Tray(server)
            tray.start()
        try:
            if not args.no_browser:
                open_panel(server.server_port)
            server.serve_forever(poll_interval=.15)
        except KeyboardInterrupt:
            pass
        finally:
            if tray:
                tray.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
