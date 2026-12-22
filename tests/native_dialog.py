"""Exercise the real gateway-to-panel prompt on a private, never-displayed desktop."""
import ctypes as ct
from ctypes import wintypes as w
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import time
import uuid


class StartupInfo(ct.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
        ("dimensions", w.DWORD*7), ("flags", w.DWORD), ("show", w.WORD),
        ("reserved_size", w.WORD), ("reserved_data", w.LPVOID),
        ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE),
    ]


class ProcessInfo(ct.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def check_denial(gateway: Path, work: Path, env):
    """Only close the synthetic test prompt. Never touch the user's desktop."""
    ui = ct.WinDLL("user32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    ui.CreateDesktopW.restype = w.HANDLE
    name = "PanelTest-" + uuid.uuid4().hex
    desktop = w.HANDLE(ui.CreateDesktopW(name, None, None, 0, 0x1FF, None))
    if not desktop.value:
        raise ct.WinError(ct.get_last_error())
    info = ProcessInfo()
    prompts = {}

    @ct.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def inspect(hwnd, _):
        label = ct.create_unicode_buffer(256)
        ui.GetWindowTextW(w.HWND(hwnd), label, len(label))
        if (label.value in ("MCP Panel  ·  Confirm run", "MCP Panel  ·  실행 확인")
                and ui.IsWindowVisible(w.HWND(hwnd))):
            pid = w.DWORD()
            ui.GetWindowThreadProcessId(w.HWND(hwnd), ct.byref(pid))
            if pid.value and pid.value not in prompts:
                handle = w.HANDLE(kernel.OpenProcess(0x100000, False, pid.value))  # SYNCHRONIZE only
                if handle.value:
                    prompts[pid.value] = handle
            if pid.value in prompts:
                ui.PostMessageW(w.HWND(hwnd), 0x10, 0, 0)  # WM_CLOSE means deny.
        return True

    try:
        request = work/"synthetic-approval.json"
        request.write_text(json.dumps(["fixture", "example", "read", {"example":"local"}]), encoding="utf8")
        with request.open("rb") as src, open(os.devnull,"wb") as sink:
            stdin, devnull = (msvcrt.get_osfhandle(f.fileno()) for f in (src, sink))
            os.set_handle_inheritable(stdin, True)
            os.set_handle_inheritable(devnull, True)
            startup = StartupInfo(cb=ct.sizeof(StartupInfo), desktop=name, flags=0x100,
                                  stdin=stdin, stdout=devnull, stderr=devnull)
            command = ct.create_unicode_buffer(subprocess.list2cmdline([str(gateway), "--approval"]))
            block = ct.create_unicode_buffer("".join(f"{k}={v}\0" for k,v in sorted(env.items()))+"\0")
            if not kernel.CreateProcessW(str(gateway),command,None,None,True,
                                         subprocess.CREATE_NO_WINDOW | 0x400, block, str(work),
                                         ct.byref(startup),ct.byref(info)):
                raise ct.WinError(ct.get_last_error())
        process = w.HANDLE(info.process)
        try:
            # Time the close from a visible window. A cold EXE launch can
            # consume most of the startup budget on a busy Windows machine.
            stop = time.monotonic()+20
            while not prompts and time.monotonic()<stop and kernel.WaitForSingleObject(process,25)==258:
                ui.EnumDesktopWindows(desktop, inspect, 0)
            assert prompts, "Native approval dialog did not open"
            assert kernel.WaitForSingleObject(process,5000)==0, "Dialog did not close"
            code = w.DWORD()
            assert kernel.GetExitCodeProcess(process,ct.byref(code)) and code.value==1, "Denial was not propagated"
        finally:
            if kernel.WaitForSingleObject(process,0)==258:
                kernel.TerminateProcess(process,1)
                kernel.WaitForSingleObject(process,2000)
            kernel.CloseHandle(w.HANDLE(info.thread))
            kernel.CloseHandle(process)
            # Job termination can finish after the parent process is signaled.
            # Keep the test directory alive until Windows releases the image.
            for handle in prompts.values():
                try:
                    assert kernel.WaitForSingleObject(handle,5000)==0, "Approval process survived the gateway"
                finally:
                    kernel.CloseHandle(handle)
    finally:
        ui.CloseDesktop(desktop)
