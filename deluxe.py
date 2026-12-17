#!/usr/bin/python3
"""Croppy Deluxe: crop and draw, one image or many."""
import colorsys, math, os, shutil, subprocess, sys
import tkinter as tk
from tkinter import messagebox
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageTk
sys.path.insert(0, "/usr/lib/croppy-deluxe")
import core

core.CONFIG = os.path.expanduser("~/.config/croppy-deluxe/settings.json")
core.DEFAULTS.update(ink="#ff3b30", width=6, opacity=100, font="Sans")
BG, PANEL, BTN, ON, FG = "#111111", "#1c1c1f", "#2c2c31", "#3b82f6", "#f2f2f2"
TOOLS = ("Crop", "Brush", "Highlight", "Eraser", "Fill", "Line", "Arrow", "Box", "Oval", "Text")


def button(parent, text, command, **kw):
    return tk.Button(parent, text=text, command=command, bg=BTN, fg=FG, relief="flat", bd=0,
                     activebackground=ON, activeforeground=FG, highlightthickness=0,
                     padx=10, pady=4, **kw)


class Slider(tk.Canvas):
    """Flat slider with one round knob; click or drag anywhere."""
    def __init__(self, parent, label, lo, hi, value, command):
        super().__init__(parent, width=150, height=40, bg=PANEL, highlightthickness=0)
        self.label, self.lo, self.hi, self.command = label, lo, hi, command
        self.bind("<Button-1>", self.pick)
        self.bind("<B1-Motion>", self.pick)
        self.set(value)

    def set(self, value):
        self.value = max(self.lo, min(self.hi, int(value)))
        x = 8 + 134 * (self.value - self.lo) / (self.hi - self.lo)
        self.delete("all")
        self.create_text(4, 9, text=f"{self.label}: {self.value}", fill=FG, anchor="w")
        self.create_line(8, 29, 142, 29, fill=BTN, width=6, capstyle="round")
        self.create_line(8, 29, x, 29, fill=ON, width=6, capstyle="round")
        self.create_oval(x - 7, 22, x + 7, 36, fill=FG, outline="")

    def pick(self, e):
        self.set(round(self.lo + (e.x - 8) / 134 * (self.hi - self.lo)))
        self.command(self.value)


def rainbow(w=256, h=150):
    img = Image.new("RGB", (w, h))
    for x in range(w):
        for y in range(h):
            t = y / (h - 1)  # top is white, middle is pure color, bottom is black
            rgb = colorsys.hsv_to_rgb(x / w, min(1, 2 * t), min(1, 2 - 2 * t))
            img.putpixel((x, y), tuple(round(c * 255) for c in rgb))
    return img


def pick_color(parent, start, done):
    win = tk.Toplevel(parent, bg=PANEL, padx=14, pady=12)
    win.title("Color")
    win.transient(parent)
    preview = tk.Label(win, height=3)
    preview.pack(fill="x")
    chosen = [start]

    def put(color):
        chosen[0] = color
        light = sum(int(color[i:i + 2], 16) for i in (1, 3, 5)) > 380
        preview.config(bg=color, text=color, fg="black" if light else "white")

    img = rainbow()
    cv = tk.Canvas(win, width=img.width, height=img.height, highlightthickness=0, cursor="crosshair")
    cv.photo = ImageTk.PhotoImage(img)
    cv.create_image(0, 0, image=cv.photo, anchor="nw")
    cv.pack(pady=8)

    def drag(e):
        x, y = max(0, min(e.x, img.width - 1)), max(0, min(e.y, img.height - 1))
        put("#%02x%02x%02x" % img.getpixel((x, y)))
        cv.delete("mark")
        cv.create_oval(x - 5, y - 5, x + 5, y + 5, outline="white", width=2, tags="mark")

    cv.bind("<Button-1>", drag)
    cv.bind("<B1-Motion>", drag)
    row = tk.Frame(win, bg=PANEL)
    row.pack()
    for c in "#000000 #808080 #ffffff #ff3b30 #ffcc00 #34c759 #007aff #af52de".split():
        tk.Button(row, bg=c, activebackground=c, width=2, relief="flat", highlightthickness=0,
                  command=lambda c=c: put(c)).pack(side="left", padx=2)
    put(start)
    button(win, "Use this color", lambda: (done(chosen[0]), win.destroy())).pack(pady=(10, 0))


KEYS = dict(zip("cbheflarot", TOOLS))
HELP = """C Crop    B Brush    H Highlight
E Eraser    F Fill    L Line
A Arrow    R Box    O Oval    T Text
[ and ]    Brush size
S    Show or hide sidebar
Ctrl+O    Import
Ctrl+E or Enter    Export
Ctrl+Z    Undo
Esc    Cancel text / reset crop
Shift + drag    Horizontal or vertical
Ctrl+Shift + drag    Straight line, any angle
Shift + Box or Oval    Square or circle

While typing text: drag to move,
drag the corner to resize,
Enter to place it."""


class Deluxe(core.App):
    def __init__(self, root):
        self.root, self.s = root, core.load_settings()
        self.img = self.path = self.drag = self.layer = self.owner = None
        self.files, self.undo, self.asking, self.tool = [], [], False, "Crop"
        self.float = self.stroke = self.grab = self.mouse = None
        self.s["square"] = False  # always start unlocked
        root.configure(bg=PANEL)
        top = tk.Frame(root, bg=PANEL, padx=8, pady=6)
        top.pack(side="top", fill="x")
        button(top, "Import", self.bulk_menu).pack(side="left")
        self.quick = tk.Frame(top, bg=PANEL)
        button(top, "Export", self.apply).pack(side="right")
        button(top, "Settings", self.settings).pack(side="right", padx=6)
        side = tk.Frame(root, bg=PANEL, padx=8)
        self.side, self.open_side = side, False
        self.buttons = {}
        for i, name in enumerate(TOOLS):
            b = button(side, name, lambda n=name: self.select(n), width=6)
            b.grid(row=i // 2, column=i % 2, padx=2, pady=2)
            self.buttons[name] = b
        self.swatch = tk.Button(side, text="Color", relief="flat", highlightthickness=0, command=self.ink)
        self.swatch.grid(row=5, column=0, columnspan=2, sticky="ew", pady=6)
        self.swatch.config(bg=self.s["ink"], activebackground=self.s["ink"])
        self.s.setdefault("textsize", 48)
        self.sliders = {}
        for row, (key, label, lo, hi) in enumerate((("width", "Thickness", 1, 72),
                ("opacity", "Opacity %", 5, 100), ("textsize", "Text size", 8, 300)), 6):
            sl = Slider(side, label, lo, hi, self.s[key], lambda v, k=key: self.change(k, v))
            sl.grid(row=row, column=0, columnspan=2)
            self.sliders[key] = sl
        self.font = tk.StringVar(root, self.s["font"])
        self.font.trace_add("write", lambda *a: self.draw())
        fonts = tk.OptionMenu(side, self.font, "Sans", "Serif", "Monospace")
        fonts.config(bg=BTN, fg=FG, relief="flat", highlightthickness=0, activebackground=ON)
        fonts["menu"].config(bg=BTN, fg=FG, activebackground=ON)
        fonts.grid(row=9, column=0, columnspan=2, sticky="ew", pady=4)
        button(side, "Undo", self.back).grid(row=10, column=0, columnspan=2, sticky="ew", pady=2)
        button(side, "\u00ab Hide", self.toggle).grid(row=11, column=0, columnspan=2, sticky="ew")
        self.mini = {}
        for name in ("Crop", "Brush"):
            self.mini[name] = button(self.quick, name, lambda n=name: self.select(n))
            self.mini[name].pack(side="left", padx=2)
        button(self.quick, "\u2630 Sidebar", self.toggle).pack(side="left", padx=2)
        self.quick.pack(side="left", padx=8)
        self.cv = tk.Canvas(root, bg=BG, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self.rescale() if self.img else self.welcome())
        self.cv.bind("<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.move)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.cv.bind("<Motion>", self.hover)
        self.enable_drop()
        self.cv.bind("<Leave>", lambda e: (setattr(self, "mouse", None), self.cv.delete("ring")))
        root.bind("<Key>", self.key)
        self.select("Crop")

    def toggle(self):
        self.open_side = not self.open_side
        if self.open_side:
            self.quick.pack_forget()
            self.side.pack(side="left", fill="y", before=self.cv)
        else:
            self.side.pack_forget()
            self.quick.pack(side="left", padx=8)

    def change(self, key, value):
        self.s[key] = value
        self.draw()

    def key(self, e):
        ctrl, k = e.state & 4, e.keysym.lower()
        if ctrl:
            action = {"z": self.back, "o": self.bulk_menu, "e": self.apply}.get(k)
            return action() if action else None
        if self.float:
            if k == "return":
                return self.finish()
            if k == "escape":
                self.float = None
            elif k == "backspace":
                self.float["words"] = self.float["words"][:-1]
            elif e.char and e.char.isprintable():
                self.float["words"] += e.char
            return self.draw()
        if k in KEYS:
            self.select(KEYS[k])
        elif k == "s":
            self.toggle()
        elif k in ("bracketleft", "bracketright"):
            self.sliders["width"].set(self.s["width"] + (2 if k == "bracketright" else -2))
            self.s["width"] = self.sliders["width"].value
            self.ring()
        elif k == "return":
            self.apply()
        elif k == "escape":
            self.reset()
            self.draw()

    def welcome(self):
        self.cv.delete("all")
        text = "Click to choose a photo"
        if self.can_drop:
            text += "\nor drag one here\n\nDrag in several files (or a folder) to edit in bulk"
        self.cv.create_text(self.cv.winfo_width() // 2, self.cv.winfo_height() // 2,
                            text=text, fill="#ccc", font=("sans", 14), justify="center")

    def select(self, name):
        self.finish()
        self.tool = name
        for buttons in (self.buttons, self.mini):
            for n, b in buttons.items():
                b.config(bg=ON if n == name else BTN)
        self.draw()

    def ink(self):
        def done(c):
            self.s["ink"] = c
            self.swatch.config(bg=c, activebackground=c)
            self.draw()
        pick_color(self.root, self.s["ink"], done)

    def discard(self):
        if (self.undo or self.float) and not messagebox.askokcancel("Croppy Deluxe", "Discard unexported drawing?"):
            return False
        self.undo, self.float = [], None
        return True

    def open(self, path):
        return self.discard() and super().open(path)

    def open_bulk(self, paths):
        if self.discard():
            super().open_bulk(paths)

    # ---- preview ----
    def rescale(self):
        if not self.img:
            return
        if self.owner is not self.img:  # new picture: fresh drawing layer
            self.owner, self.undo = self.img, []
            self.layer = Image.new("RGBA", self.img.size)
        super().rescale()
        self.base = self.bright
        self.compose()

    def compose(self):
        top = self.layer.resize(self.base.size, Image.BILINEAR)
        self.bright = self.base.copy()
        self.bright.paste(top, (0, 0), top)
        self.dim = self.bright.point(lambda p: p * 35 // 100)
        self.draw()

    def draw(self):
        if not self.img or not hasattr(self, "base"):
            return
        if self.tool == "Crop":
            super().draw()
        else:  # no crop handles in the way while drawing
            area = tuple(round(v * self.k) for v in self.box)
            view = self.dim.copy()
            view.paste(self.bright.crop(area), area[:2])
            self.photo = ImageTk.PhotoImage(view)
            self.cv.delete("all")
            self.cv.create_image(self.ox, self.oy, image=self.photo, anchor="nw")
        self.show_float()
        self.ring()

    def ring(self):
        self.cv.delete("ring")
        if not (self.img and self.mouse and self.tool in ("Brush", "Highlight", "Eraser")):
            return
        x, y = self.mouse
        r = max(1, self.width() * self.k / 2)
        for extra, color in ((1, "black"), (0, "white")):
            self.cv.create_oval(x - r - extra, y - r - extra, x + r + extra, y + r + extra,
                                outline=color, tags="ring")

    def hover(self, e):
        self.mouse = (e.x, e.y)
        cursor = "left_ptr"
        if self.float and self.on_handle(e):
            cursor = "bottom_right_corner"
        elif self.tool == "Crop" and self.img and self.hit(e.x, e.y) not in ("", "move"):
            super().hover(e)
            return
        self.cv.config(cursor=cursor)
        self.ring()

    def get_font(self):
        key = (self.font.get(), self.s["textsize"])
        if getattr(self, "font_key", None) != key:
            try:
                path = subprocess.check_output(["fc-match", "-f", "%{file}", key[0]], text=True)
                self.face = ImageFont.truetype(path, key[1])
            except Exception:
                self.face = ImageFont.load_default(key[1])
            self.font_key = key
        return self.face

    def show_float(self):
        f = self.float
        if not f:
            return
        font, words = self.get_font(), f["words"] + "|"
        box = font.getbbox(words)
        art = Image.new("RGBA", (max(1, int(box[2])), max(1, int(box[3]))))
        ImageDraw.Draw(art).text((0, 0), words, font=font, fill=self.s["ink"])
        art = art.resize((max(1, int(art.width * self.k)), max(1, int(art.height * self.k))))
        x, y = f["x"] * self.k + self.ox, f["y"] * self.k + self.oy
        self.float_photo = ImageTk.PhotoImage(art)
        self.cv.create_image(x, y, image=self.float_photo, anchor="nw")
        self.frame = (x - 4, y - 4, x + art.width + 4, y + art.height + 4)
        self.cv.create_rectangle(*self.frame, outline="white", dash=(4, 3))
        cx, cy = self.frame[2:]
        self.cv.create_rectangle(cx - 6, cy - 6, cx + 6, cy + 6, fill=ON, outline="white")

    def on_handle(self, e):
        return abs(e.x - self.frame[2]) <= 10 and abs(e.y - self.frame[3]) <= 10

    def finish(self):
        """Stamp the floating text onto the drawing layer."""
        f, self.float = self.float, None
        if not f:
            return
        if not f["words"].strip():
            return self.draw()
        mask = Image.new("L", self.img.size)
        ImageDraw.Draw(mask).text((f["x"], f["y"]), f["words"], fill=255, font=self.get_font())
        self.commit(mask)

    def point(self, e):
        return (e.x - self.ox) / self.k, (e.y - self.oy) / self.k

    def press(self, e):
        self.stroke = self.grab = None
        if not self.img:
            return self.choose()
        self.cv.focus_set()
        if self.float:
            x1, y1, x2, y2 = self.frame
            if self.on_handle(e):
                self.grab = ("size", e.y, self.s["textsize"], y2 - y1)
            elif x1 <= e.x <= x2 and y1 <= e.y <= y2:
                self.grab = ("move", e.x, e.y, self.float["x"], self.float["y"])
            else:
                self.finish()
            return
        if self.tool == "Crop":
            return core.App.press(self, e)
        if self.tool == "Fill":
            return self.fill(self.point(e))
        if self.tool == "Text":
            x, y = self.point(e)
            self.float = {"x": x, "y": y, "words": ""}
            return self.draw()
        self.stroke, self.screen = [self.point(e)], [(e.x, e.y)]

    def move(self, e):
        self.mouse = (e.x, e.y)
        if self.grab:
            if self.grab[0] == "move":
                _, sx, sy, x, y = self.grab
                self.float.update(x=x + (e.x - sx) / self.k, y=y + (e.y - sy) / self.k)
            else:
                _, sy, size, height = self.grab
                self.sliders["textsize"].set(size * max(.1, (height + e.y - sy) / height))
                self.s["textsize"] = self.sliders["textsize"].value
            return self.draw()
        if self.tool == "Crop":
            return core.App.move(self, e)
        if not self.stroke:
            return
        shift, ctrl = e.state & 1, e.state & 4
        (ax, ay), x, y = self.screen[0], e.x, e.y
        shape = self.tool in ("Box", "Oval")
        if shift and shape:
            d = max(abs(x - ax), abs(y - ay))
            x, y = ax + math.copysign(d, x - ax), ay + math.copysign(d, y - ay)
        elif shift and not ctrl:
            x, y = (x, ay) if abs(x - ax) >= abs(y - ay) else (ax, y)
        end = ((x - self.ox) / self.k, (y - self.oy) / self.k)
        if self.tool in ("Brush", "Highlight", "Eraser") and not shift:
            self.stroke.append(end)
            self.screen.append((x, y))
        else:
            self.stroke[1:], self.screen[1:] = [end], [(x, y)]
        self.cv.delete("live")
        color = "#999999" if self.tool == "Eraser" else self.s["ink"]
        wide = max(1, self.width() * self.k)
        if shape:
            make = self.cv.create_rectangle if self.tool == "Box" else self.cv.create_oval
            make(ax, ay, x, y, outline=color, width=wide, tags="live")
        else:
            self.cv.create_line(*[v for p in self.screen for v in p], fill=color, width=wide,
                                tags="live", capstyle="round",
                                arrow="last" if self.tool == "Arrow" else "none")
        self.ring()

    def width(self):
        return max(self.s["width"], 18) if self.tool == "Highlight" else self.s["width"]

    def release(self, e):
        self.drag = None
        if self.tool == "Crop" or not getattr(self, "stroke", None):
            return
        pts, w, self.stroke = self.stroke, self.width(), None
        mask = Image.new("L", self.img.size)
        pen = ImageDraw.Draw(mask)
        a, b = pts[0], pts[-1]
        if self.tool in ("Box", "Oval"):
            r = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
            (pen.rectangle if self.tool == "Box" else pen.ellipse)(r, outline=255, width=w)
        else:
            pen.line(pts, fill=255, width=w, joint="curve")
            for x, y in (a, b):
                pen.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)
            if self.tool == "Arrow":
                t, n = math.atan2(b[1] - a[1], b[0] - a[0]), max(14, w * 4)
                pen.polygon([b] + [(b[0] - n * math.cos(t + d), b[1] - n * math.sin(t + d))
                                   for d in (.5, -.5)], fill=255)
        self.commit(mask)

    def commit(self, mask):
        area = mask.getbbox()
        if not area:
            return self.draw()
        old = self.layer.crop(area)
        self.undo = self.undo[-29:] + [(area, old)]
        m = mask.crop(area)
        if self.tool == "Eraser":
            new = old.copy()
            new.putalpha(ImageChops.subtract(old.getchannel("A"), m))
        else:
            alpha = 40 if self.tool == "Highlight" else self.s["opacity"]
            top = Image.new("RGBA", old.size, self.s["ink"])
            top.putalpha(m.point(lambda p: p * alpha // 100))
            new = Image.alpha_composite(old, top)
        self.layer.paste(new, area[:2])
        self.compose()

    def fill(self, p):
        # Flood fill on a small copy so large photos stay quick.
        W, H = self.img.size
        k = min(1, 1200 / max(W, H))
        small = self.img.convert("RGBA")
        small.alpha_composite(self.layer)
        small = small.convert("RGB").resize((max(1, int(W * k)), max(1, int(H * k))))
        x, y = int(p[0] * k), int(p[1] * k)
        if not (0 <= x < small.width and 0 <= y < small.height):
            return
        px = small.getpixel((x, y))
        after = small.copy()
        ImageDraw.floodfill(after, (x, y), (px[0] ^ 128, px[1], px[2]), thresh=40)
        r, g, b = ImageChops.difference(after, small).split()
        mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v else 0)
        self.commit(mask.resize((W, H), Image.NEAREST))

    def back(self):
        if self.float:
            self.float = None
            self.draw()
        elif self.undo:
            area, old = self.undo.pop()
            self.layer.paste(old, area[:2])
            self.compose()

    # ---- export ----
    def apply(self):
        if not self.img:
            return
        self.finish()
        drawn = self.layer.getbbox()
        if not drawn and self.box == [0, 0, *self.img.size]:
            return messagebox.showinfo("Export", "Nothing to export yet. Draw or crop first.")
        items = [p for p, _ in self.files] or [self.path]
        if self.files or self.s["mode"] == "replace":
            note = " Originals will be replaced." if self.s["mode"] == "replace" else ""
            if not messagebox.askokcancel("Export", f"Export {len(items)} image(s)?{note}"):
                return
        opts = dict(self.s, crop_suffix="_draw" if drawn else self.s["crop_suffix"])
        saved, failed = [], []
        x1, y1, x2, y2 = self.box
        for n, path in enumerate(items, 1):
            self.root.title(f"Exporting {n}/{len(items)} - Croppy Deluxe")
            self.root.update_idletasks()
            try:
                img = core.load(path)
                (w, h), (ox, oy) = img.size, core.offset(img.size, self.img.size)
                box = (max(x1 - ox, 0), max(y1 - oy, 0), min(x2 - ox, w), min(y2 - oy, h))
                if box[0] >= box[2] or box[1] >= box[3]:
                    raise ValueError("outside the crop box")
                out = img
                if drawn:
                    clear = img.mode in ("RGBA", "LA", "P")
                    out = img.convert("RGBA")
                    out.alpha_composite(self.layer.crop((ox, oy, ox + w, oy + h)))
                    out = out if clear else out.convert("RGB")
                    out.info = {k: v for k, v in img.info.items() if k != "transparency"}
                elif box == (0, 0, w, h):
                    continue
                saved.append(core.save_crop(out, path, box, opts))
            except Exception as e:
                failed.append(f"{os.path.basename(path)}: {e}")
        if failed:
            messagebox.showerror("Export", "\n".join(failed[:8]))
            return self.root.title("Croppy Deluxe")
        self.undo = []
        if self.s["close"]:
            return self.root.destroy()
        messagebox.showinfo("Export", f"Saved {len(saved)} image(s).")
        if self.s["mode"] != "copy":  # reload so edits aren't applied twice
            if self.files:
                self.img, self.files = None, []
                self.welcome()
            else:
                self.open(saved[0]) if saved else None
        self.root.title("Croppy Deluxe")

    # ---- settings ----
    def settings(self):
        win = tk.Toplevel(self.root, bg=PANEL, padx=16, pady=12)
        win.title("Settings")
        win.transient(self.root)
        left = tk.Frame(win, bg=PANEL)
        left.pack(side="left", anchor="n")
        tk.Label(win, text="Keyboard shortcuts\n\n" + HELP, justify="left", bg=PANEL,
                 fg=FG).pack(side="left", anchor="n", padx=(24, 0))
        look = dict(bg=PANEL, fg=FG, selectcolor=BTN, activebackground=BTN,
                    activeforeground=FG, highlightthickness=0, bd=0)
        keys = ("mode", "view", "trash", "close", "square", "invert")
        v = {k: (tk.BooleanVar if isinstance(self.s[k], bool) else tk.StringVar)(win, self.s[k])
             for k in keys}
        for key, title, choices in (
                ("mode", "When I export:", (("copy", "Save a copy (_draw or _cropped)"),
                                            ("keep_old", "Keep the original as _old"),
                                            ("replace", "Replace the original"))),
                ("view", "Crop box style:", (("classic", "Handles"), ("grid", "Corner squares")))):
            tk.Label(left, text=title, bg=PANEL, fg=ON).pack(anchor="w", pady=(6, 2))
            for value, text in choices:
                tk.Radiobutton(left, text=text, variable=v[key], value=value, **look).pack(anchor="w")
        for key, text in (("trash", "Move replaced originals to Trash"), ("close", "Close after export"),
                          ("square", "Square crop"), ("invert", "Invert crop tool colors")):
            tk.Checkbutton(left, text=text, variable=v[key], **look).pack(anchor="w")

        def recolor(c):
            self.s["color"] = c
            swatch.config(bg=c, activebackground=c)

        swatch = tk.Button(left, relief="flat", text="Crop tool color", command=lambda: pick_color(win, self.s["color"], recolor))
        recolor_start = self.s["color"]
        swatch.config(bg=recolor_start)
        swatch.pack(fill="x", pady=4)

        def done():
            relock = v["square"].get() != self.s["square"]
            self.s.update({k: var.get() for k, var in v.items()}, font=self.font.get())
            try:
                os.makedirs(os.path.dirname(core.CONFIG), exist_ok=True)
                with open(core.CONFIG, "w") as f:
                    core.json.dump(self.s, f)
            except OSError as e:
                messagebox.showerror("Settings not saved", str(e), parent=win)
            if relock:
                self.reset()
            self.draw()
            win.destroy()

        button(left, "Save", done).pack(fill="x", pady=(8, 0))
        button(left, "Uninstall Croppy Deluxe", self.uninstall).pack(fill="x", pady=(14, 0))

    def uninstall(self):
        if not messagebox.askokcancel("Uninstall", "Remove Croppy Deluxe? Your photos are not touched."):
            return
        try:
            subprocess.run(["pkexec", "apt-get", "remove", "-y", "croppy-deluxe"], check=True,
                           capture_output=True)
        except Exception:
            return messagebox.showerror("Not uninstalled", "Run: sudo apt remove croppy-deluxe")
        shutil.rmtree(os.path.dirname(core.CONFIG), ignore_errors=True)
        self.root.destroy()


def main():
    root = tk.Tk(className="CroppyDeluxe")
    root.title("Croppy Deluxe")
    root.geometry(f"{int(root.winfo_screenwidth() * .75)}x{int(root.winfo_screenheight() * .8)}")
    root.minsize(640, 600)
    app = Deluxe(root)
    root.update()
    if len(sys.argv) > 1:
        app.open(sys.argv[1])
    root.mainloop()


if __name__ == "__main__":
    main()
