"""Shared Tkinter look and small layout helpers for MCP Panel. No external UI dependencies."""
import tkinter as tk
from tkinter import font, ttk

FONT = "Malgun Gothic"
INK, MUTED, GREEN, PAPER, RULE = "#152E34", "#587077", "#006E61", "#F4F7F7", "#DDE6E6"
HEADER, HEADER_BUTTON, HEADER_TEXT = "#102F35", "#22474E", "#A9C9C5"
AMBER, AMBER_BG, GREEN_BG, DANGER = "#99551B", "#FFF3E2", "#E2F5F0", "#A74822"
HOVER, FIELD_BORDER, SOFT = "#F1F7F6", "#B8CCCF", "#E1EBEB"


def install_style(root, f, p):
    """Configure ttk once per Tk root so every dialog shares the paper palette and DPI-scaled fonts."""
    if getattr(root, "_panel_style", False):
        return
    root._panel_style = True
    for name, size in (("TkDefaultFont", 12), ("TkTextFont", 12), ("TkMenuFont", 12),
                       ("TkHeadingFont", 12), ("TkTooltipFont", 11)):
        try:
            font.nametofont(name, root=root).configure(family=FONT, size=-p(size))
        except tk.TclError:
            pass
    style = ttk.Style(root)
    for name in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton", "TLabelframe", "TLabelframe.Label",
                 "TNotebook", "TSeparator"):
        style.configure(name, background=PAPER)
    style.configure("TLabel", foreground=INK)
    style.configure("TLabelframe.Label", foreground=MUTED, font=f(12, True))
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Warn.TLabel", foreground=AMBER)
    style.configure("Good.TLabel", foreground=GREEN, font=f(12, True))
    style.configure("Title.TLabel", font=f(17, True))
    style.configure("Heading.TLabel", font=f(13, True))
    style.configure("TNotebook.Tab", padding=(p(12), p(5)))
    style.configure("Treeview", rowheight=p(26))
    style.configure("Treeview.Heading", font=f(12, True))
    style.configure("TButton", padding=(p(10), p(3)))


def center(win, parent):
    """Place a dialog over its parent (or the screen) once Tk knows its size, keeping it on screen."""
    def place():
        try:
            if not win.winfo_exists():
                return
            win.update_idletasks()
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            if win.winfo_width() > 1 and "x" in win.geometry().split("+")[0] and win.winfo_width() > w:
                w, h = win.winfo_width(), win.winfo_height()
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            if parent is not None and parent.winfo_viewable():
                x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
                y = parent.winfo_rooty() + max(0, (parent.winfo_height() - h) // 3)
            else:
                x, y = (sw - w) // 2, (sh - h) // 3
            x = max(0, min(x, sw - w))
            y = max(0, min(y, sh - h - 48))
            win.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
    # Registered on the root so a dialog destroyed before idle leaves no dangling Tcl command.
    win._root().after_idle(place)


class ScrollFrame(tk.Frame):
    """A vertically scrolling frame. Children go in ``inner``; ``canvas`` handles yview calls."""
    def __init__(self, parent, bg, step):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, width=1, height=1, yscrollincrement=step)
        self.bar = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.shown = True
        self._resize_job = None
        self.canvas.bind("<Destroy>", self._cancel_resize)
        self.inner.bind("<Configure>", self.resized)
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(self.item, width=e.width), self.resized()))
        self.bind_wheel(self.canvas)

    def resized(self, _=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        need = self.inner.winfo_reqheight() > self.canvas.winfo_height() > 1
        if need != self.shown:
            # Hide the scrollbar when everything fits; it returns once content overflows.
            self.shown = need
            if need: self.bar.pack(side="right", fill="y", before=self.canvas)
            else: self.bar.pack_forget()

    def wheel(self, event):
        top, bottom = self.canvas.yview()
        if top > 0 or bottom < 1:
            self.canvas.yview_scroll(-3 if event.delta > 0 else 3, "units")
        return "break"

    def bind_wheel(self, widget):
        if isinstance(widget, (ttk.Treeview, tk.Text, tk.Listbox, ttk.Combobox)):
            return
        if not getattr(widget, "_panel_wheel", False):
            widget._panel_wheel = True
            widget.bind("<MouseWheel>", self.wheel, add="+")
        for child in widget.winfo_children():
            self.bind_wheel(child)

    def _cancel_resize(self, _=None):
        if self._resize_job is not None:
            self.canvas.after_cancel(self._resize_job)
            self._resize_job = None

    def _resize_after_clear(self):
        self._resize_job = None
        self.resized()

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        if self._resize_job is None:
            self._resize_job = self.canvas.after_idle(self._resize_after_clear)
