C = {"green": "#16a34a", "red": "#dc2626", "orange": "#f59e0b", "magenta": "#c026d3", "gray": "#9ca3af"}
LAMP = {"green": "#22c55e", "red": "#ef4444", "gray": "#b0b0b0", "blue": "#3b82f6"}


def app_icon():
    import os
    import sys
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    return os.path.join(base, "ui", "app.ico")


def color(name):
    return C.get(name, name)
