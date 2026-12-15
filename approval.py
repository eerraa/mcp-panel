"""Optional local approval. No argument, environment or header values on the command line."""
import json
from pathlib import Path
import subprocess
import sys
import time


def ask(profile, server, tool, arguments, request):
    data = json.dumps([profile, server, tool, arguments], ensure_ascii=True).encode()
    command = ([sys.executable, "--approval"] if getattr(sys, "frozen", False)
               else [sys.executable, "-I", "-B", str(Path(__file__).resolve())])
    with subprocess.Popen(command,
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
        try:
            end = time.monotonic() + 90
            while time.monotonic() < end:
                if request:
                    request.check()
                try:
                    p.communicate(data, timeout=.2)
                    return p.returncode == 0
                except subprocess.TimeoutExpired:
                    data = None
            return False
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


def prompt():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from i18n import tr
    import tkinter as tk
    from tkinter import ttk
    profile, server, name, args = json.load(sys.stdin.buffer)
    root = tk.Tk()
    root.title(tr("MCP Panel  ·  Confirm run"))
    root.attributes("-topmost", True)
    box = ttk.Frame(root, padding=20)
    box.pack(expand=True, fill="both")
    ttk.Label(box, text=tr("Run this tool once?"), font=("Malgun Gothic", 13, "bold")).pack(anchor="w")
    ttk.Label(box, text=f"{profile}   /   {server}", wraplength=520).pack(anchor="w", pady=(12, 2))
    ttk.Label(box, text=ascii(name), wraplength=520).pack(anchor="w")
    ttk.Label(box, text=tr("Request arguments may contain personal data. Auto-denied after 90 seconds.")).pack(pady=12)
    detail = tk.Text(box, height=12, width=70, wrap="word")
    def show():
        detail.insert("1.0", json.dumps(args, ensure_ascii=False, indent=2))
        detail.configure(state="disabled")
        detail.pack(fill="both", expand=True)
        reveal.destroy()
    buttons = ttk.Frame(box)
    buttons.pack(fill="x", side="bottom", pady=(10, 0))
    reveal = ttk.Button(buttons, text=tr("Show arguments"), command=show)
    reveal.pack(side="left")
    approved = False
    def allow():
        nonlocal approved
        approved = True
        root.destroy()
    ttk.Button(buttons, text=tr("Allow once"), command=allow).pack(side="right")
    deny = ttk.Button(buttons, text=tr("Deny"), command=root.destroy)
    deny.pack(side="right", padx=8)
    deny.focus_set()
    root.bind("<Escape>", lambda _: root.destroy())
    root.after(90000, root.destroy)
    root.mainloop()
    return approved


if __name__ == "__main__":
    sys.exit(0 if prompt() else 1)
