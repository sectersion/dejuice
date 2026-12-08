"""JuiceMind graphics-container desktop.

The container's own fluxbox is locked to a kiosk config: /root/.fluxbox/init and
/root/.fluxbox/apps are read-only bind mounts (toolbar off, deco NONE, every
window force-maximized), and killing fluxbox tears down the whole X server --
which kills the runner and the VNC stream with it. So the desktop is built the
only way that survives: a Tk menubar the window manager does not manage
(override-redirect, kept on top) plus a root background, on the platform's
display :1.

Run as main.py in the graphics container; it holds the session open so the
display panel keeps streaming.
"""
import os
import subprocess
import time
import tkinter as tk

DISPLAY = ":1"
WIDTH, BAR_H = 1280, 26
BG = "#1f2a36"
FG = "#d7e0ea"
ACCENT = "#3c5668"

os.environ["DISPLAY"] = DISPLAY
ENV = os.environ.copy()

ROOT = None      # the menubar window, set in main()
OVERLAY = []     # extra override-redirect windows kept on top


def spawn(*cmd):
    subprocess.Popen(cmd, env=ENV)


def set_background(color):
    spawn("xsetroot", "-solid", color)


def restore_pointer():
    # The kiosk rootCommand maps the pointer away ("pointer = 1 99 3").
    spawn("xmodmap", "-e", "pointer = 1 2 3")


def terminal():
    spawn("xterm", "-bg", "#0d1117", "-fg", "#c9d1d9", "-fa", "Monospace", "-fs", "11")


def list_windows():
    """Menu entry that shows the WM's window list in a terminal.

    -hold: without it the xterm unmaps the moment the command finishes, so
    the list flashes for a frame and is gone.
    """
    spawn("xterm", "-hold", "-e", "sh", "-c", "wmctrl -l; echo; echo '--- done ---'")


def clock_window():
    """Display menu entry: a big clock.

    xclock is not in the image, so draw it with Tk. Override-redirect, or the
    kiosk fluxbox apps file force-maximizes it to the whole screen.
    """
    win = tk.Toplevel(ROOT)
    win.overrideredirect(True)
    win.geometry("260x110+1000+120")
    lbl = tk.Label(win, text="", bg=BG, fg=FG, font=("Monospace", 34))
    lbl.pack(fill="both", expand=True)

    def dismiss(e=None):
        if win in OVERLAY:
            OVERLAY.remove(win)
        win.destroy()

    lbl.bind("<Button-1>", dismiss)

    def tick():
        lbl.config(text=time.strftime("%H:%M:%S"))
        win.after(500, tick)

    tick()
    OVERLAY.append(win)


def about():
    spawn("xmessage", "-bg", BG, "-fg", FG, "-buttons", "OK",
          "-center", "JuiceMind sandbox desktop\ntkinter menubar on display :1")


MENUS = [
    ("JuiceMind", [("About", about), ("Quit desktop", None)]),
    ("Terminal", [("New terminal", terminal)]),
    ("Display", [("Clock", clock_window),
                 ("Background: slate", lambda: set_background("#1f2a36")),
                 ("Background: teal", lambda: set_background("#123a3a")),
                 ("Background: wine", lambda: set_background("#3a1f2a"))]),
    ("Windows", [("Window list", list_windows)]),
]


def build_bar(root):
    bar = tk.Frame(root, bg=BG)
    bar.pack(fill="x")

    for title, entries in MENUS:
        btn = tk.Button(bar, text=title, bg=BG, fg=FG, activebackground=ACCENT,
                        activeforeground="#ffffff", relief="flat", bd=0,
                        padx=12, pady=3, highlightthickness=0, cursor="hand2")
        btn.pack(side="left")
        menu = tk.Menu(bar, tearoff=0, bg=ACCENT, fg=FG, activebackground="#5c7a99",
                       activeforeground="#ffffff", bd=0)
        for label, cmd in entries:
            menu.add_command(label=label,
                             command=cmd or (lambda: root.destroy()))
        # Post on release, not press: a press-popped menu is dismissed by the same
        # button's release, so the popup never survives long enough to be clicked.
        btn.bind("<Button-1>", lambda e: "break")
        btn.bind("<ButtonRelease-1>",
                 lambda e, m=menu: (m.tk_popup(e.x_root, e.y_root + BAR_H),
                                    m.grab_set()))

    clock = tk.Label(bar, text="", bg=BG, fg=FG, anchor="e")
    clock.pack(side="right", fill="x", expand=True, padx=12)

    def tick():
        clock.config(text=time.strftime("%H:%M:%S"))
        root.after(1000, tick)

    tick()
    return bar


def main():
    set_background(BG)
    restore_pointer()

    try:
        root = tk.Tk()
    except Exception as e:  # no X / no Tk -> keep the session alive anyway
        print("tk failed:", e)
        while True:
            time.sleep(10)

    global ROOT
    ROOT = root
    root.overrideredirect(True)  # the WM never touches us: no maximize, no deco
    root.geometry(f"{WIDTH}x{BAR_H}+0+0")
    root.configure(bg=BG)
    build_bar(root)
    root.update_idletasks()

    def keep_on_top():
        # Override-redirect windows ignore _NET_WM_STATE_ABOVE, so raise directly.
        for w in [root] + list(OVERLAY):
            try:
                w.lift()
            except Exception:
                pass
        root.after(500, keep_on_top)

    keep_on_top()
    root.mainloop()


if __name__ == "__main__":
    main()
