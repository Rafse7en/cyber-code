"""Cyber-Code Standalone Native Desktop App Launcher (Crash-Hardened pywebview + FastAPI)."""
from __future__ import annotations

import argparse
import ctypes
import os
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
LOG_PATH = DATA_DIR / "launch.log"

# pythonw.exe sets sys.stdout and sys.stderr to None; redirect immediately so no library crashes on .isatty() or .write()
DATA_DIR.mkdir(parents=True, exist_ok=True)
if LOG_PATH.exists() and LOG_PATH.stat().st_size > 2_000_000:
    try:
        LOG_PATH.replace(DATA_DIR / "launch.log.1")
    except OSError:
        pass
_LOG_FILE = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
if sys.stdout is None:
    sys.stdout = _LOG_FILE  # type: ignore[assignment]
if sys.stderr is None:
    sys.stderr = _LOG_FILE  # type: ignore[assignment]

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import uvicorn

from backend.server import create_app


# ---------------- Thread-Safe Pure Win32 Clipboard (Zero Tcl/Tk!) ----------------
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _win32_copy_text(text: str) -> bool:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_bool
        user32.EmptyClipboard.restype = ctypes.c_bool
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.restype = ctypes.c_bool
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

        data = str(text).encode("utf-16-le") + b"\x00\x00"
        for _ in range(5):
            if user32.OpenClipboard(None):
                break
            time.sleep(0.03)
        else:
            return False
        try:
            user32.EmptyClipboard()
            hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not hmem:
                return False
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                return False
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(hmem)
            user32.SetClipboardData(CF_UNICODETEXT, hmem)
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def _win32_read_clipboard() -> str:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_bool
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.restype = ctypes.c_bool
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_wchar_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            val = kernel32.GlobalLock(handle)
            res = str(val) if val else ""
            kernel32.GlobalUnlock(handle)
            return res
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


def _focus_existing_window() -> bool:
    """If an existing Cyber-Code native window is open, bring it to the foreground."""
    try:
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _enum_cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if "Cyber-Code" in buf.value:
                        found.append(hwnd)
                        return False
            return True

        user32.EnumWindows(_enum_cb, 0)
        if found:
            hwnd = found[0]
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


class DesktopBridge:
    """Exposed to the native WebView via window.pywebview.api."""

    def __init__(self) -> None:
        self._window = None

    def pick_folder(self) -> str:
        if not self._window:
            return ""
        import webview

        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if result and len(result) > 0:
            return str(result[0])
        return ""

    def save_text_file(self, filename: str, content: str) -> str:
        if not self._window:
            return ""
        import webview

        result = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=filename)
        if result:
            path = result[0] if isinstance(result, (list, tuple)) else str(result)
            Path(path).write_text(content, encoding="utf-8")
            return str(path)
        return ""

    def copy_text(self, text: str) -> bool:
        return _win32_copy_text(text)

    def read_clipboard(self) -> str:
        return _win32_read_clipboard()

    def is_native(self) -> bool:
        return True


def _bind_loopback_socket(preferred_port: int = 0) -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", preferred_port))
    sock.listen(128)
    port = int(sock.getsockname()[1])
    return sock, port


def _wait_for_health(port: int, token: str, timeout: float = 10.0) -> bool:
    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            req = urllib.request.Request(url, headers={"X-Cyber-Token": token})
            with urllib.request.urlopen(req, timeout=0.6) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.08)
    return False


def run_server_in_thread(app, port: int, token: str) -> tuple[uvicorn.Server, threading.Thread, int]:
    sock, actual_port = _bind_loopback_socket(port)
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=actual_port,
        log_level="warning",
        log_config=None,  # Critical under pythonw.exe (avoids NoneType .isatty() crash)
    )
    server = uvicorn.Server(config)
    # Critical: worker thread MUST NOT attempt signal.signal() registration
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    def _serve():
        try:
            server.run(sockets=[sock])
        except Exception:
            traceback.print_exc(file=_LOG_FILE)
        finally:
            try:
                sock.close()
            except OSError:
                pass

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    if not _wait_for_health(actual_port, token, timeout=10.0):
        raise RuntimeError(f"Cyber-Code local engine failed to respond on port {actual_port}.")
    return server, thread, actual_port


def _acquire_single_instance_mutex() -> tuple[int, bool]:
    """Acquire a named Windows mutex so two launches never collide on WebView2 profile locks."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, "Local\\CyberCodeDesktopAppV10Mutex")
        already_exists = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        return int(handle or 0), already_exists
    except Exception:
        return 0, False


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch Cyber-Code native desktop app.")
    parser.add_argument("--headless", action="store_true", help="Run FastAPI server only without opening native window.")
    parser.add_argument("--port", type=int, default=0, help="Bind port (0 = ephemeral).")
    args, _ = parser.parse_known_args()

    os.chdir(APP_DIR)
    session_token = secrets.token_urlsafe(24)
    app = create_app(session_token=session_token)

    if args.headless:
        sock, actual_port = _bind_loopback_socket(args.port)
        config = uvicorn.Config(app, host="127.0.0.1", port=actual_port, log_level="warning", log_config=None)
        uvicorn.Server(config).run(sockets=[sock])
        return

    # Single-instance guard: if already open, focus existing window instead of colliding on WebView2 locks
    mutex_handle, already_running = _acquire_single_instance_mutex()
    if already_running:
        # Wait briefly in case previous instance is in the middle of closing
        time.sleep(0.5)
        if _focus_existing_window():
            return

    import webview

    server, thread, actual_port = run_server_in_thread(app, args.port, session_token)
    bridge = DesktopBridge()
    url = f"http://127.0.0.1:{actual_port}/index.html"

    # Dedicated per-app WebView2 profile directory prevents EBWebView lock collisions
    storage_dir = Path(os.environ.get("LOCALAPPDATA", str(DATA_DIR))) / "CyberCode" / "WebView2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    window = webview.create_window(
        title="Cyber-Code",
        url=url,
        width=1520,
        height=940,
        min_size=(960, 620),
        background_color="#0d1118",
        text_select=True,
        js_api=bridge,
    )
    bridge._window = window

    def _on_closed():
        server.should_exit = True

    window.events.closed += _on_closed

    icon_path = APP_DIR / "assets" / "cyber-code-mascot-v2.ico"
    try:
        webview.start(
            gui="edgechromium",
            debug=False,
            private_mode=False,
            storage_path=str(storage_dir),
            icon=str(icon_path) if icon_path.is_file() else None,
        )
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
        if mutex_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(mutex_handle)
            except Exception:
                pass


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        traceback.print_exc(file=_LOG_FILE)
        _LOG_FILE.flush()
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                f"Cyber-Code encountered a startup error:\n\n{exc}\n\nDetails saved to:\n{LOG_PATH}",
                "Cyber-Code Startup Error",
                0x10,
            )
        except Exception:
            pass
        sys.exit(1)
