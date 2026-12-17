import tkinter as tk
from tkinter import colorchooser, messagebox
import threading
import queue
import ctypes
import sys
import os
import json
import math
import random
import tempfile
import time
import traceback
from PIL import Image, ImageDraw, ImageTk
import pystray
import pyautogui
import winreg


def set_dpi_awareness():
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(-4)
        )
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def prevent_multiple_instances():
    name = "Local\\MouseShine_SingleInstance"
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.CreateMutexW.argtypes = [
        ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p
    ]
    kernel32.CreateMutexW.restype = ctypes.c_void_p

    ctypes.set_last_error(0)
    mutex = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()

    if not mutex:
        raise ctypes.WinError(error)

    if error == 183:
        kernel32.CloseHandle(mutex)
        ctypes.windll.user32.MessageBoxW(
            0,
            "MouseShine is already running. Check the system tray or Task Manager.",
            "MouseShine",
            0x00000040
        )
        sys.exit(0)

    return mutex


class MouseShine:

    def __init__(self):

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("MouseShine Control Panel")
        self.root.geometry("760x780")
        self.root.minsize(700, 700)
        self.root.configure(bg="#101010")

        self.closing = False
        self.event_queue = queue.Queue()
        self.trail_points = []
        self.trail_item = None
        self.trail_after_id = None
        self.trail_speed = 700.0
        self.trail_last_tick = time.perf_counter()
        self.trail_opacity = 80
        self.effect_generation = 0
        self.effect_after_ids = set()
        self.trail_opacity_var = None

        self.current_radius = 5
        self.active_color = "yellow"
        self.theme = "black"
        self.effects_enabled = True
        self.start_with_windows = False

        self.rainbow_palette = [
            "red", "orange", "yellow", "green",
            "lightblue", "blue", "purple", "pink"
        ]
        self.rainbow_index = 0

        self.effect_settings = {
            "Shine": True,
            "Trail": False,
            "Ripple": True,
            "Glow": False,
            "Sparkles": True,
            "Pulse": False
        }

        self.colors = self.get_theme_colors()

        self.icon_image = self.create_tray_image()
        self.tk_icon = ImageTk.PhotoImage(self.icon_image)
        self.root.iconphoto(True, self.tk_icon)

        self._apply_taskbar_icon()
        self.load_settings()

        self.root.protocol(
            "WM_DELETE_WINDOW",
            self.minimize_to_tray
        )

        self.build_interface()

        self.window = tk.Toplevel(self.root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)

        width = self.window.winfo_screenwidth()
        height = self.window.winfo_screenheight()

        self.window.geometry(f"{width}x{height}+0+0")
        self.window.configure(bg="gray")
        self.window.attributes("-transparentcolor", "gray")

        self.canvas = tk.Canvas(
            self.window,
            bg="gray",
            highlightthickness=0,
            bd=0
        )
        self.canvas.pack(fill="both", expand=True)
        self.window.deiconify()
        self.window.update_idletasks()
        self.make_overlay_click_through()
        self.root.after(250, self.make_overlay_click_through)

        self.last_mouse_position = None
        self.mouse_button_states = {0x01: False, 0x02: False, 0x04: False}
        self.mouse_poll_after_id = None

        self.tray_icon = None
        self.tray_started = False
        self.tray_start_lock = threading.Lock()

        self.tray_thread = threading.Thread(
            target=self.setup_tray,
            daemon=True
        )
        self.tray_thread.start()

        self.root.after(15, self.process_event_queue)
        self.root.after(8, self.poll_mouse)

    def make_overlay_click_through(self):

        if self.closing:
            return

        try:
            self.window.update_idletasks()
            hwnd = self.window.winfo_id()
            hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd

            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_LAYERED = 0x00080000
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000

            get_style = ctypes.windll.user32.GetWindowLongW
            set_style = ctypes.windll.user32.SetWindowLongW

            get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
            get_style.restype = ctypes.c_long
            set_style.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_long
            ]
            set_style.restype = ctypes.c_long

            style = get_style(hwnd, GWL_EXSTYLE)
            style |= (
                WS_EX_TRANSPARENT
                | WS_EX_LAYERED
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
            )
            set_style(hwnd, GWL_EXSTYLE, style)

            ctypes.windll.user32.SetWindowPos(
                hwnd,
                ctypes.c_void_p(-1),
                0, 0, 0, 0,
                0x0001 | 0x0002 | 0x0010 | 0x0020
            )

        except Exception as error:
            print("Overlay click-through error:", error)

    def get_theme_colors(self):

        if self.theme == "white":
            return {
                "bg": "#F0F0F0",
                "panel": "#FFFFFF",
                "fg": "#171717",
                "accent": "#D6A900",
                "button": "#DDDDDD",
                "border": "#BBBBBB"
            }

        return {
            "bg": "#101010",
            "panel": "#1C1C1C",
            "fg": "#FFFFFF",
            "accent": "#FFD900",
            "button": "#303030",
            "border": "#494949"
        }

    def get_settings_file(self):

        if getattr(sys, "frozen", False):
            folder = os.path.dirname(
                os.path.abspath(sys.executable)
            )
        else:
            folder = os.path.dirname(
                os.path.abspath(__file__)
            )

        settings_folder = os.path.join(
            folder,
            "mouseshine_settings"
        )

        try:
            os.makedirs(settings_folder, exist_ok=True)

            return os.path.join(
                settings_folder,
                "mouseshine_settings.json"
            )

        except OSError:

            fallback = os.path.join(
                os.environ.get("APPDATA", tempfile.gettempdir()),
                "MouseShine"
            )
            os.makedirs(fallback, exist_ok=True)

            return os.path.join(
                fallback,
                "mouseshine_settings.json"
            )

    def load_settings(self):

        path = self.get_settings_file()

        if not os.path.exists(path):
            return

        try:
            with open(path, "r", encoding="utf-8") as file:
                data = json.load(file)

            radius = int(data.get("radius", 5))
            if 3 <= radius <= 25:
                self.current_radius = radius

            color = data.get("color", "yellow")
            if isinstance(color, str):
                self.active_color = color

            theme = data.get("theme", "black")
            if theme in ("black", "white"):
                self.theme = theme

            self.effects_enabled = bool(
                data.get("effects_enabled", True)
            )

            opacity = int(data.get("trail_opacity", 80))
            self.trail_opacity = max(10, min(100, opacity))

            self.start_with_windows = bool(
                data.get("start_with_windows", False)
            )
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                    0,
                    winreg.KEY_QUERY_VALUE
                ) as startup_key:
                    winreg.QueryValueEx(startup_key, "MouseShine")
                    self.start_with_windows = True
            except FileNotFoundError:
                self.start_with_windows = False
            except OSError:
                pass

            saved_effects = data.get("effects", {})
            if isinstance(saved_effects, dict):
                for name in self.effect_settings:
                    if name in saved_effects:
                        self.effect_settings[name] = bool(
                            saved_effects[name]
                        )

        except Exception as error:
            print("Settings loading error:", error)

    def save_settings(self):

        try:
            data = {
                "radius": self.current_radius,
                "color": self.active_color,
                "theme": self.theme,
                "effects_enabled": self.effects_enabled,
                "trail_opacity": self.trail_opacity,
                "start_with_windows": self.start_with_windows,
                "effects": self.effect_settings
            }

            with open(
                self.get_settings_file(),
                "w",
                encoding="utf-8"
            ) as file:
                json.dump(data, file, indent=4)

        except Exception as error:
            print("Settings saving error:", error)

    def build_interface(self):

        c = self.colors

        outer = tk.Frame(
            self.root,
            bg=c["bg"],
            padx=18,
            pady=14
        )
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=c["bg"])
        header.pack(fill="x", pady=(0, 12))

        header_icon = tk.Canvas(
            header,
            width=32,
            height=32,
            bg=c["bg"],
            highlightthickness=0,
            bd=0
        )
        header_icon.pack(side="left", padx=(0, 10))
        header_icon.create_oval(
            2, 2, 30, 30,
            fill="#FFD900",
            outline="black",
            width=2
        )
        header_icon.create_oval(
            11, 11, 21, 21,
            fill="black",
            outline="black"
        )

        tk.Label(
            header,
            text="MouseShine",
            font=("Segoe UI", 23, "bold"),
            bg=c["bg"],
            fg=c["accent"]
        ).pack(side="left")

        tk.Button(
            header,
            text="Settings",
            command=self.open_settings,
            font=("Segoe UI", 9, "bold"),
            bg=c["button"],
            fg=c["fg"],
            activebackground=c["accent"],
            relief="raised",
            bd=2
        ).pack(side="right", padx=3)

        tk.Label(
            outer,
            text="Make every click shine.",
            font=("Segoe UI", 9),
            bg=c["bg"],
            fg=c["fg"]
        ).pack(anchor="w", pady=(0, 12))

        columns = tk.Frame(outer, bg=c["bg"])
        columns.pack(fill="both", expand=True)

        left = tk.Frame(columns, bg=c["bg"])
        left.pack(
            side="left",
            fill="both",
            expand=True,
            padx=(0, 8)
        )

        right = tk.Frame(columns, bg=c["bg"])
        right.pack(
            side="right",
            fill="both",
            expand=True,
            padx=(8, 0)
        )

        self.size_frame = tk.LabelFrame(
            left,
            text="Size",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=10,
            pady=8,
            bd=2,
            relief="groove"
        )
        self.size_frame.pack(fill="x", pady=(0, 12))

        self.size_var = tk.IntVar(value=self.current_radius)

        self.size_scale = tk.Scale(
            self.size_frame,
            from_=3,
            to=25,
            orient="horizontal",
            variable=self.size_var,
            command=self.on_size_change,
            showvalue=True,
            bg=c["panel"],
            fg=c["fg"],
            troughcolor="#555555",
            highlightthickness=0,
            activebackground=c["accent"],
            font=("Segoe UI", 9)
        )
        self.size_scale.pack(fill="x")

        self.color_frame = tk.LabelFrame(
            left,
            text="Select Color",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=10,
            pady=8,
            bd=2,
            relief="groove"
        )
        self.color_frame.pack(fill="both", expand=True)

        self.color_var = tk.StringVar(value=self.active_color)

        self.preview_row = tk.Frame(
            self.color_frame,
            bg=c["panel"]
        )
        self.preview_row.pack(fill="x", pady=(0, 8))

        self.color_preview = tk.Label(
            self.preview_row,
            text="●",
            font=("Segoe UI", 22),
            bg=c["panel"],
            fg=self.get_preview_color()
        )
        self.color_preview.pack(side="left", padx=(2, 8))

        self.preview_text = tk.Label(
            self.preview_row,
            text="Preview: " + self.active_color.title(),
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"]
        )
        self.preview_text.pack(side="left")

        colors_config = [
            ("White", "white"),
            ("Red", "red"),
            ("Light Blue", "lightblue"),
            ("Yellow", "yellow"),
            ("Green", "green"),
            ("Orange", "orange"),
            ("Pink", "pink"),
            ("Grey", "grey"),
            ("Rainbow", "rainbow")
        ]

        color_grid = tk.Frame(
            self.color_frame,
            bg=c["panel"]
        )
        color_grid.pack(fill="x")

        for i, (label, value) in enumerate(colors_config):

            tk.Radiobutton(
                color_grid,
                text=label,
                value=value,
                variable=self.color_var,
                command=self.update_color,
                font=("Segoe UI", 9),
                bg=c["panel"],
                fg=c["fg"],
                selectcolor="#444444",
                activebackground=c["panel"],
                activeforeground=c["accent"]
            ).grid(
                row=i // 2,
                column=i % 2,
                sticky="w",
                padx=5,
                pady=4
            )

        tk.Button(
            self.color_frame,
            text="Choose Custom Color",
            command=self.choose_custom_color,
            font=("Segoe UI", 9),
            bg=c["button"],
            fg=c["fg"],
            activebackground=c["accent"],
            relief="raised",
            bd=2
        ).pack(fill="x", pady=(10, 0))

        self.effects_frame = tk.LabelFrame(
            right,
            text="Visual Effects",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=10,
            pady=8,
            bd=2,
            relief="groove"
        )
        self.effects_frame.pack(fill="both", expand=True)

        self.effect_vars = {}

        effect_descriptions = {
            "Shine": "Classic expanding ring",
            "Ripple": "Extra expanding rings",
            "Glow": "Expanding coloured glow rings",
            "Sparkles": "Animated star sparkles on click",
            "Pulse": "Click Flash: a quick bright ring",
            "Trail": "Smooth line following movement"
        }

        for name, description in effect_descriptions.items():

            row = tk.Frame(
                self.effects_frame,
                bg=c["panel"]
            )
            row.pack(fill="x", pady=5)

            var = tk.BooleanVar(
                value=self.effect_settings[name]
            )
            self.effect_vars[name] = var

            tk.Checkbutton(
                row,
                text=("Click Flash" if name == "Pulse" else name),
                variable=var,
                command=lambda n=name: self.change_effect(n),
                font=("Segoe UI", 10, "bold"),
                bg=c["panel"],
                fg=c["fg"],
                selectcolor="#444444",
                activebackground=c["panel"],
                activeforeground=c["accent"]
            ).pack(anchor="w")

            tk.Label(
                row,
                text=description,
                font=("Segoe UI", 8),
                bg=c["panel"],
                fg="#AAAAAA"
            ).pack(anchor="w", padx=(25, 0))

        opacity_label = tk.Label(
            self.effects_frame,
            text=f"Trail Opacity: {self.trail_opacity}%",
            font=("Segoe UI", 9, "bold"),
            bg=c["panel"],
            fg=c["accent"]
        )
        opacity_label.pack(anchor="w", pady=(8, 0))

        self.trail_opacity_var = tk.IntVar(value=self.trail_opacity)

        tk.Scale(
            self.effects_frame,
            from_=10,
            to=100,
            orient="horizontal",
            variable=self.trail_opacity_var,
            showvalue=True,
            bg=c["panel"],
            fg=c["fg"],
            troughcolor="#555555",
            highlightthickness=0,
            activebackground=c["accent"],
            font=("Segoe UI", 8),
            command=lambda value: opacity_label.configure(
                text=f"Trail Opacity: {int(float(value))}%"
            )
        ).pack(fill="x")

        bottom = tk.Frame(outer, bg=c["bg"])
        bottom.pack(fill="x", pady=(14, 0))

        tk.Button(
            bottom,
            text="Save Settings",
            command=self.apply_effect_settings,
            font=("Segoe UI", 10, "bold"),
            bg="#F2C500",
            fg="black",
            activebackground="#D6AC00",
            relief="raised",
            bd=3,
            padx=10,
            pady=7
        ).pack(
            side="left",
            fill="x",
            expand=True,
            padx=(0, 5)
        )

        tk.Button(
            bottom,
            text="Exit MouseShine",
            command=self.close,
            font=("Segoe UI", 10, "bold"),
            bg="#B72B2B",
            fg="white",
            activebackground="#922222",
            relief="raised",
            bd=3,
            padx=10,
            pady=7
        ).pack(
            side="right",
            fill="x",
            expand=True,
            padx=(5, 0)
        )

        tk.Label(
            outer,
            text="Close this window to minimise MouseShine to the system tray.",
            font=("Segoe UI", 8),
            bg=c["bg"],
            fg="#999999"
        ).pack(pady=(8, 0))

    def get_preview_color(self):

        if self.active_color == "rainbow":
            return "#00D7FF"

        return self.active_color

    def on_size_change(self, value):

        self.current_radius = int(float(value))
        self.save_settings()

    def update_color(self):

        self.active_color = self.color_var.get()
        self.update_preview()
        self.save_settings()

    def update_preview(self):

        try:
            self.color_preview.configure(
                fg=self.get_preview_color()
            )
            self.preview_text.configure(
                text="Preview: " + self.active_color.title()
            )
        except tk.TclError:
            pass

    def choose_custom_color(self):

        chosen = colorchooser.askcolor(
            title="Choose MouseShine Color"
        )

        if chosen and chosen[1]:
            self.active_color = chosen[1]
            self.color_var.set(chosen[1])
            self.update_preview()
            self.save_settings()

    def change_effect(self, name):
        pass

    def apply_effect_settings(self):

        for name, variable in self.effect_vars.items():
            self.effect_settings[name] = variable.get()

        if self.trail_opacity_var is not None:
            self.trail_opacity = max(
                10,
                min(100, int(self.trail_opacity_var.get()))
            )

        self.clear_all_effects()
        self.save_settings()

    def schedule_effect(self, delay, callback, *args):

        generation = self.effect_generation
        holder = {}

        def run():
            after_id = holder.get("id")
            if after_id in self.effect_after_ids:
                self.effect_after_ids.discard(after_id)

            if self.closing or generation != self.effect_generation:
                return

            callback(*args)

        after_id = self.window.after(delay, run)
        holder["id"] = after_id
        self.effect_after_ids.add(after_id)
        return after_id

    def clear_all_effects(self):

        self.effect_generation += 1

        for after_id in tuple(self.effect_after_ids):
            try:
                self.window.after_cancel(after_id)
            except tk.TclError:
                pass

        self.effect_after_ids.clear()
        self.clear_trail()

        try:
            self.canvas.delete("all")
        except (tk.TclError, AttributeError):
            pass

        while True:
            try:
                self.event_queue.get_nowait()
            except queue.Empty:
                break

    def open_settings(self):

        if hasattr(self, "settings_window"):
            try:
                if self.settings_window.winfo_exists():
                    self.settings_window.lift()
                    return
            except tk.TclError:
                pass

        c = self.colors

        win = tk.Toplevel(self.root)
        self.settings_window = win
        win.title("MouseShine Settings")
        win.geometry("390x390")
        win.resizable(False, False)
        win.configure(bg=c["bg"])
        win.transient(self.root)

        tk.Label(
            win,
            text="Settings",
            font=("Segoe UI", 17, "bold"),
            bg=c["bg"],
            fg=c["accent"]
        ).pack(pady=12)

        master_frame = tk.LabelFrame(
            win,
            text="MouseShine",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=12,
            pady=10
        )
        master_frame.pack(fill="x", padx=15, pady=7)

        self.master_var = tk.BooleanVar(
            value=self.effects_enabled
        )

        tk.Checkbutton(
            master_frame,
            text="Enable MouseShine",
            variable=self.master_var,
            command=self.toggle_master,
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["fg"],
            selectcolor="#444444",
            activebackground=c["panel"]
        ).pack(anchor="w")

        theme_frame = tk.LabelFrame(
            win,
            text="Appearance",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=12,
            pady=8
        )
        theme_frame.pack(fill="x", padx=15, pady=7)

        self.theme_var = tk.StringVar(value=self.theme)

        tk.Radiobutton(
            theme_frame,
            text="Black Theme",
            value="black",
            variable=self.theme_var,
            command=self.change_theme,
            bg=c["panel"],
            fg=c["fg"],
            selectcolor="#444444"
        ).pack(anchor="w")

        tk.Radiobutton(
            theme_frame,
            text="White Theme",
            value="white",
            variable=self.theme_var,
            command=self.change_theme,
            bg=c["panel"],
            fg=c["fg"],
            selectcolor="#444444"
        ).pack(anchor="w")

        startup_frame = tk.LabelFrame(
            win,
            text="Startup",
            font=("Segoe UI", 10, "bold"),
            bg=c["panel"],
            fg=c["accent"],
            padx=12,
            pady=8
        )
        startup_frame.pack(fill="x", padx=15, pady=7)

        self.startup_var = tk.BooleanVar(
            value=self.start_with_windows
        )

        tk.Checkbutton(
            startup_frame,
            text="Start MouseShine with Windows",
            variable=self.startup_var,
            command=lambda: self.set_windows_startup(
                self.startup_var.get()
            ),
            bg=c["panel"],
            fg=c["fg"],
            selectcolor="#444444"
        ).pack(anchor="w")

        tk.Button(
            win,
            text="About MouseShine",
            command=self.show_about,
            bg=c["button"],
            fg=c["fg"],
            activebackground=c["accent"],
            font=("Segoe UI", 9, "bold"),
            bd=2
        ).pack(fill="x", padx=15, pady=12)

    def toggle_master(self):

        self.effects_enabled = self.master_var.get()
        if not self.effects_enabled:
            self.clear_all_effects()
        self.save_settings()

    def change_theme(self):

        self.theme = self.theme_var.get()
        self.colors = self.get_theme_colors()
        self.save_settings()

        try:
            for widget in self.root.winfo_children():
                widget.destroy()

            self.build_interface()

        except tk.TclError:
            pass

    def show_about(self):

        if hasattr(self, "about_window"):
            try:
                if self.about_window.winfo_exists():
                    self.about_window.deiconify()
                    self.about_window.lift()
                    self.about_window.focus_force()
                    return
            except tk.TclError:
                pass

        c = self.colors
        parent = self.root
        try:
            if hasattr(self, "settings_window") and self.settings_window.winfo_exists():
                parent = self.settings_window
        except tk.TclError:
            parent = self.root

        win = tk.Toplevel(parent)
        self.about_window = win
        win.title("About MouseShine")
        win.geometry("430x440")
        win.resizable(False, False)
        win.configure(bg=c["bg"])
        win.transient(parent)
        win.attributes("-topmost", True)
        win.lift()
        win.focus_force()
        win.after(250, lambda: win.attributes("-topmost", False) if win.winfo_exists() else None)

        tk.Label(
            win,
            text="● MouseShine",
            font=("Segoe UI", 20, "bold"),
            bg=c["bg"],
            fg=c["accent"]
        ).pack(pady=(18, 5))

        tk.Label(
            win,
            text="Version 2.0.0",
            font=("Segoe UI", 9),
            bg=c["bg"],
            fg=c["fg"]
        ).pack()

        description = (
            "MouseShine is a lightweight Windows utility "
            "that displays animated visual effects "
            "at your mouse click positions."
        )

        tk.Label(
            win,
            text=description,
            wraplength=370,
            justify="center",
            font=("Segoe UI", 10),
            bg=c["bg"],
            fg=c["fg"]
        ).pack(pady=15)

        modules = (
            "MODULES USED\n\n"
            "Tkinter - User Interface\n"
            "PyAutoGUI - Mouse position tracking\n"
            "Windows API - Mouse button detection\n"
            "threading - Background tasks\n"
            "ctypes - Windows integration\n"
            "Pillow - Icon creation\n"
            "pystray - System tray\n"
            "winreg - Windows startup"
        )

        tk.Label(
            win,
            text=modules,
            justify="left",
            font=("Segoe UI", 9),
            bg=c["bg"],
            fg=c["fg"]
        ).pack(pady=5)

        tk.Label(
            win,
            text="Developed with AI assistance.",
            font=("Segoe UI", 9, "bold"),
            bg=c["bg"],
            fg=c["accent"]
        ).pack(pady=8)

        email = tk.Label(
            win,
            text="saashahwaiz8@gmail.com",
            font=("Segoe UI", 9, "underline"),
            bg=c["bg"],
            fg="#398BDE",
            cursor="hand2"
        )
        email.pack()

        email.bind(
            "<Button-1>",
            lambda event: self.copy_email()
        )

        tk.Button(
            win,
            text="Close",
            command=win.destroy,
            bg=c["button"],
            fg=c["fg"],
            bd=2
        ).pack(pady=12)

    def copy_email(self):

        self.root.clipboard_clear()
        self.root.clipboard_append(
            "saashahwaiz8@gmail.com"
        )

    def set_windows_startup(self, enabled):
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        value_name = "MouseShine"
        previous_value = self.start_with_windows

        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                key_path,
                0,
                winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
            ) as key:
                if enabled:
                    if getattr(sys, "frozen", False):
                        executable = os.path.abspath(sys.executable)
                        command_parts = [executable]
                    else:
                        script_path = os.path.abspath(__file__)
                        executable = os.path.abspath(sys.executable)
                        executable_dir = os.path.dirname(executable)
                        executable_name = os.path.basename(executable).lower()
                        if executable_name == "python.exe":
                            pythonw_path = os.path.join(executable_dir, "pythonw.exe")
                            if os.path.isfile(pythonw_path):
                                executable = pythonw_path
                        command_parts = [executable, script_path]

                    import subprocess
                    command = subprocess.list2cmdline(command_parts)
                    winreg.SetValueEx(
                        key,
                        value_name,
                        0,
                        winreg.REG_SZ,
                        command
                    )
                    stored_command, stored_type = winreg.QueryValueEx(key, value_name)
                    if stored_type not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or stored_command != command:
                        raise OSError("Windows did not save the startup command correctly.")
                else:
                    try:
                        winreg.DeleteValue(key, value_name)
                    except FileNotFoundError:
                        pass

            self.start_with_windows = bool(enabled)
            if hasattr(self, "startup_var"):
                self.startup_var.set(self.start_with_windows)
            self.save_settings()

        except Exception as error:
            self.start_with_windows = previous_value
            if hasattr(self, "startup_var"):
                self.startup_var.set(previous_value)
            messagebox.showerror(
                "Startup Error",
                "Could not update Windows startup.\n\n" + str(error)
            )

    def poll_mouse(self):
        if self.closing:
            return

        try:
            position = pyautogui.position()
            x, y = int(position.x), int(position.y)

            if self.last_mouse_position != (x, y):
                self.last_mouse_position = (x, y)
                if self.effects_enabled and self.effect_settings["Trail"]:
                    try:
                        self.event_queue.put_nowait(("move", x, y))
                    except queue.Full:
                        pass

            for virtual_key in self.mouse_button_states:
                pressed = bool(ctypes.windll.user32.GetAsyncKeyState(virtual_key) & 0x8000)
                was_pressed = self.mouse_button_states[virtual_key]
                if pressed and not was_pressed and self.effects_enabled:
                    try:
                        self.event_queue.put_nowait(("click", x, y))
                    except queue.Full:
                        pass
                self.mouse_button_states[virtual_key] = pressed

        except Exception as error:
            print("PyAutoGUI mouse polling error:", error)

        if not self.closing:
            self.mouse_poll_after_id = self.root.after(8, self.poll_mouse)

    def process_event_queue(self):

        if self.closing:
            return

        try:
            while True:
                event = self.event_queue.get_nowait()

                kind, x, y = event

                if not self.effects_enabled:
                    continue

                if kind == "click":
                    self.create_click_effects(x, y)

                elif kind == "move":
                    self.create_trail(x, y)

        except queue.Empty:
            pass

        try:
            self.root.after(15, self.process_event_queue)
        except tk.TclError:
            pass

    def get_effect_color(self):

        if self.active_color == "rainbow":

            color = self.rainbow_palette[
                self.rainbow_index
            ]

            self.rainbow_index = (
                self.rainbow_index + 1
            ) % len(self.rainbow_palette)

            return color

        return self.active_color

    def create_click_effects(self, x, y):

        if not self.effects_enabled:
            return

        color = self.get_effect_color()

        if self.effect_settings["Shine"]:
            self.create_shine(x, y, color)

        if self.effect_settings["Ripple"]:
            self.create_ripple(x, y, color)

        if self.effect_settings["Glow"]:
            self.create_glow(x, y, color)

        if self.effect_settings["Sparkles"]:
            self.create_sparkles(x, y, color)

        if self.effect_settings["Pulse"]:
            self.create_pulse(x, y, color)

    def create_shine(self, x, y, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Shine"]:
            return

        radius = self.current_radius

        bg_id = self.canvas.create_oval(
            x - radius, y - radius,
            x + radius, y + radius,
            outline="#111111",
            width=2
        )

        shine_id = self.canvas.create_oval(
            x - radius, y - radius,
            x + radius, y + radius,
            outline=color,
            width=3
        )

        self.animate_shine(
            shine_id,
            bg_id,
            x,
            y,
            radius,
            color
        )

    def animate_shine(
        self, shine_id, bg_id, x, y, radius, color
    ):

        if self.closing or not self.effects_enabled or not self.effect_settings["Shine"]:
            return

        max_size = self.current_radius + 45

        if radius < max_size:

            radius += 4

            width = 3 if radius < max_size - 15 else 1

            self.canvas.itemconfig(
                shine_id,
                outline=color,
                width=width
            )

            self.canvas.itemconfig(
                bg_id,
                outline="#111111",
                width=2
            )

            self.canvas.coords(
                shine_id,
                x - radius, y - radius,
                x + radius, y + radius
            )

            self.canvas.coords(
                bg_id,
                x - radius, y - radius,
                x + radius, y + radius
            )

            self.schedule_effect(
                20,
                self.animate_shine,
                shine_id,
                bg_id,
                x,
                y,
                radius,
                color
            )

        else:
            self.canvas.delete(shine_id)
            self.canvas.delete(bg_id)

    def create_ripple(self, x, y, color):

        for delay in (0, 90):

            self.schedule_effect(
                delay,
                self.start_ripple,
                x,
                y,
                color
            )

    def start_ripple(self, x, y, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Ripple"]:
            return

        item = self.canvas.create_oval(
            x, y, x, y,
            outline=color,
            width=2
        )

        self.animate_ripple(
            item, x, y, 2, color
        )

    def animate_ripple(
        self, item, x, y, radius, color
    ):

        if self.closing or not self.effects_enabled or not self.effect_settings["Ripple"]:
            return

        if radius < 38:

            radius += 3

            self.canvas.coords(
                item,
                x - radius, y - radius,
                x + radius, y + radius
            )

            self.canvas.itemconfig(
                item,
                width=max(1, 3 - radius // 18)
            )

            self.schedule_effect(
                18,
                self.animate_ripple,
                item,
                x,
                y,
                radius,
                color
            )

        else:
            self.canvas.delete(item)

    def create_glow(self, x, y, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Glow"]:
            return

        for delay, width in ((0, 6), (35, 4), (70, 2)):
            self.schedule_effect(
                delay,
                self.start_glow_ring,
                x,
                y,
                color,
                width
            )

    def start_glow_ring(self, x, y, color, width):

        if self.closing or not self.effects_enabled or not self.effect_settings["Glow"]:
            return

        item = self.canvas.create_oval(
            x - 7,
            y - 7,
            x + 7,
            y + 7,
            outline=color,
            width=width
        )
        self.animate_glow_ring(item, x, y, 7, color, width)

    def animate_glow_ring(self, item, x, y, radius, color, width):

        if self.closing or not self.effects_enabled or not self.effect_settings["Glow"]:
            return

        if radius < 48:
            radius += 4
            self.canvas.coords(
                item,
                x - radius,
                y - radius,
                x + radius,
                y + radius
            )
            self.canvas.itemconfig(
                item,
                outline=color,
                width=max(1, width - radius // 24)
            )
            self.schedule_effect(
                18,
                self.animate_glow_ring,
                item,
                x,
                y,
                radius,
                color,
                width
            )
        else:
            self.canvas.delete(item)

    def create_sparkles(self, x, y, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Sparkles"]:
            return

        stars = []

        for _ in range(6):
            angle = random.uniform(0, math.tau)
            distance = random.randint(12, 25)
            size = random.randint(5, 9)
            sx = x + math.cos(angle) * distance
            sy = y + math.sin(angle) * distance

            points = [
                sx, sy - size,
                sx + size * 0.28, sy - size * 0.28,
                sx + size, sy,
                sx + size * 0.28, sy + size * 0.28,
                sx, sy + size,
                sx - size * 0.28, sy + size * 0.28,
                sx - size, sy,
                sx - size * 0.28, sy - size * 0.28
            ]

            item = self.canvas.create_polygon(
                points,
                fill=color,
                outline=color
            )

            vx = math.cos(angle) * 1.8
            vy = math.sin(angle) * 1.8
            stars.append((item, vx, vy))

        self.animate_sparkles(stars, 0)

    def animate_sparkles(self, stars, frame):

        if self.closing or not self.effects_enabled or not self.effect_settings["Sparkles"]:
            return

        if frame >= 10:
            self.remove_items([item for item, _, _ in stars])
            return

        for item, vx, vy in stars:
            self.canvas.move(item, vx, vy)

        self.schedule_effect(
            24,
            self.animate_sparkles,
            stars,
            frame + 1
        )

    def create_pulse(self, x, y, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Pulse"]:
            return

        item = self.canvas.create_oval(
            x - 4, y - 4,
            x + 4, y + 4,
            outline=color,
            width=3
        )

        self.animate_pulse(item, x, y, 4, color)

    def animate_pulse(self, item, x, y, radius, color):

        if self.closing or not self.effects_enabled or not self.effect_settings["Pulse"]:
            return

        if radius < 22:

            radius += 3

            self.canvas.coords(
                item,
                x - radius, y - radius,
                x + radius, y + radius
            )

            self.schedule_effect(
                15,
                self.animate_pulse,
                item,
                x,
                y,
                radius,
                color
            )

        else:
            self.canvas.delete(item)

    def trail_stipple(self):

        if self.trail_opacity >= 95:
            return ""
        if self.trail_opacity >= 75:
            return "gray75"
        if self.trail_opacity >= 50:
            return "gray50"
        if self.trail_opacity >= 30:
            return "gray25"
        return "gray12"

    def create_trail(self, x, y):

        if (
            self.closing
            or not self.effects_enabled
            or not self.effect_settings["Trail"]
        ):
            return

        color = self.get_effect_color()

        if self.trail_points:
            last_x = self.trail_points[-2]
            last_y = self.trail_points[-1]

            if math.hypot(x - last_x, y - last_y) > 90:
                self.clear_trail()

        if not self.trail_points:
            self.trail_points = [x, y, x, y]
            self.trail_item = self.canvas.create_line(
                *self.trail_points,
                fill=color,
                width=6,
                capstyle=tk.ROUND,
                joinstyle=tk.ROUND,
                smooth=True,
                stipple=self.trail_stipple()
            )
        else:
            self.trail_points.extend([x, y])

            if len(self.trail_points) > 162:
                self.trail_points = self.trail_points[-160:]

            if self.trail_item is not None:
                self.canvas.coords(self.trail_item, *self.trail_points)
                self.canvas.itemconfig(
                    self.trail_item,
                    fill=color,
                    stipple=self.trail_stipple()
                )

        if self.trail_after_id is None:
            self.trail_last_tick = time.perf_counter()
            self.trail_after_id = self.window.after(16, self.retract_trail)

    def retract_trail(self):

        self.trail_after_id = None

        if (
            self.closing
            or self.trail_item is None
            or not self.effects_enabled
            or not self.effect_settings["Trail"]
        ):
            self.clear_trail()
            return

        now = time.perf_counter()
        elapsed = max(0.0, now - self.trail_last_tick)
        self.trail_last_tick = now
        distance_to_remove = self.trail_speed * elapsed

        while len(self.trail_points) >= 4 and distance_to_remove > 0:
            x1, y1, x2, y2 = self.trail_points[:4]
            segment_length = math.hypot(x2 - x1, y2 - y1)

            if segment_length <= 0.001:
                del self.trail_points[:2]
                continue

            if segment_length <= distance_to_remove:
                distance_to_remove -= segment_length
                del self.trail_points[:2]
            else:
                ratio = distance_to_remove / segment_length
                new_x = x1 + (x2 - x1) * ratio
                new_y = y1 + (y2 - y1) * ratio
                self.trail_points[0] = new_x
                self.trail_points[1] = new_y
                distance_to_remove = 0

        if len(self.trail_points) >= 4:
            self.canvas.coords(self.trail_item, *self.trail_points)
            self.trail_after_id = self.window.after(16, self.retract_trail)
        else:
            self.clear_trail()

    def clear_trail(self):

        if self.trail_after_id is not None:
            try:
                self.window.after_cancel(self.trail_after_id)
            except tk.TclError:
                pass

        self.trail_after_id = None

        if self.trail_item is not None:
            try:
                self.canvas.delete(self.trail_item)
            except tk.TclError:
                pass

        self.trail_item = None
        self.trail_points = []
        self.trail_last_tick = time.perf_counter()

    def remove_items(self, items):

        if self.closing:
            return

        for item in items:
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass

    def create_tray_image(self):

        image = Image.new(
            "RGBA",
            (64, 64),
            (0, 0, 0, 0)
        )

        draw = ImageDraw.Draw(image)

        draw.ellipse(
            (7, 7, 57, 57),
            fill="yellow",
            outline="black",
            width=3
        )

        draw.ellipse(
            (23, 23, 41, 41),
            fill="black"
        )

        return image

    def _apply_taskbar_icon(self):

        try:
            path = os.path.join(
                tempfile.gettempdir(),
                "mouseshine_icon.ico"
            )

            self.icon_image.save(
                path,
                format="ICO",
                sizes=[(16, 16), (32, 32), (48, 48), (64, 64)]
            )

            self.root.update_idletasks()

            hwnd = self.root.winfo_id()
            hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd

            LR_LOADFROMFILE = 0x0010
            IMAGE_ICON = 1
            WM_SETICON = 0x0080

            big = ctypes.windll.user32.LoadImageW(
                0, path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE
            )
            small = ctypes.windll.user32.LoadImageW(
                0, path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE
            )

            ctypes.windll.user32.SendMessageW(
                hwnd, WM_SETICON, 1, big
            )
            ctypes.windll.user32.SendMessageW(
                hwnd, WM_SETICON, 0, small
            )

        except Exception as error:
            print("Taskbar icon error:", error)

    def setup_tray(self):

        with self.tray_start_lock:
            if self.tray_started or self.closing:
                return
            self.tray_started = True

        menu = pystray.Menu(
            pystray.MenuItem(
                "MouseShine",
                lambda icon, item: self.open_control_window(),
                default=True
            ),
            pystray.MenuItem(
                "Exit MouseShine",
                lambda icon, item: self.close_from_tray()
            )
        )

        self.tray_icon = pystray.Icon(
            "MouseShine",
            self.icon_image,
            "MouseShine",
            menu
        )

        if not self.closing:
            try:
                self.tray_icon.run()
            finally:
                try:
                    self.tray_icon.stop()
                except Exception:
                    pass

    def open_control_window(self):

        if not self.closing:
            self.root.after(
                0,
                self.show_control_window
            )

    def show_control_window(self):

        if self.closing:
            return

        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self._apply_taskbar_icon()

    def minimize_to_tray(self):

        self.root.withdraw()

    def close_from_tray(self):

        if not self.closing:
            self.root.after(0, self.close)

    def close(self):

        if self.closing:
            return

        self.closing = True
        self.clear_all_effects()
        self.save_settings()

        try:
            if self.mouse_poll_after_id is not None:
                self.root.after_cancel(self.mouse_poll_after_id)
        except Exception:
            pass

        try:
            if self.tray_icon:
                self.tray_icon.stop()
        except Exception:
            pass

        try:
            self.window.destroy()
        except Exception:
            pass

        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self):

        self.root.mainloop()


if __name__ == "__main__":

    single_instance_mutex = None

    try:
        if sys.platform != "win32":
            raise RuntimeError("MouseShine is designed for Windows.")

        set_dpi_awareness()

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "MouseShine.App.1"
        )

        single_instance_mutex = prevent_multiple_instances()
        app = MouseShine()
        app.run()

    except SystemExit:
        raise

    except Exception:
        error_text = traceback.format_exc()
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                "MouseShine could not start.\n\n" + error_text[-3000:],
                "MouseShine Startup Error",
                0x00000010
            )
        except Exception:
            pass

    finally:
        if single_instance_mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(
                    single_instance_mutex
                )
            except Exception:
                pass
