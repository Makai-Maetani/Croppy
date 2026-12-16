#!/usr/bin/python3
"""Croppy: open an image, drag the box, apply."""
import json, os, shutil, subprocess, sys, tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageOps, ImageTk

CONFIG = os.path.expanduser("~/.config/croppy/settings.json")
DEFAULTS = {"mode": "copy", "crop_suffix": "_cropped", "old_suffix": "_old",
            "trash": True, "close": False, "square": False}
TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff")
PAD, GRAB = 16, 14  # canvas margin, handle grab distance (pixels)


def load_settings():
    try:
        with open(CONFIG) as f:
            return {**DEFAULTS, **json.load(f)}
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def free_name(path, suffix):
    """path + suffix, numbered if needed so nothing gets overwritten."""
    stem, ext = os.path.splitext(path)
    new, n = f"{stem}{suffix}{ext}", 2
    while os.path.exists(new):
        new, n = f"{stem}{suffix}_{n}{ext}", n + 1
    return new


def save_crop(img, path, box, s):
    """Crop img (loaded from path) and save per settings. Returns saved path."""
    out = img.crop(box)
    ext = os.path.splitext(path)[1]
    fd, tmp = tempfile.mkstemp(suffix=ext, dir=os.path.dirname(path))
    os.close(fd)
    try:
        opts = {k: img.info[k] for k in ("icc_profile", "exif", "transparency")
                if k in img.info}
        if ext.lower() in (".jpg", ".jpeg", ".webp"):
            opts["quality"] = 95
        out.save(tmp, **opts)  # write fully before touching the original
        shutil.copymode(path, tmp)
        if s["mode"] == "copy":
            dest = free_name(path, s["crop_suffix"])
            os.rename(tmp, dest)
            return dest
        if s["mode"] == "keep_old":
            old = free_name(path, s["old_suffix"])
            os.rename(path, old)
            try:
                os.rename(tmp, path)
            except OSError:
                os.rename(old, path)
                raise
            return path
        if s["trash"]:
            subprocess.run(["gio", "trash", "--", path], check=True,
                           capture_output=True)
        os.replace(tmp, path)
        return path
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class App:
    def __init__(self, root):
        self.root, self.s = root, load_settings()
        self.img = self.path = self.drag = None
        bar = tk.Frame(root, bg="#222", pady=8)
        bar.pack(side="bottom", fill="x")
        tk.Button(bar, text="Apply Crop", command=self.apply, padx=20).pack(side="left", expand=True, anchor="e", padx=6)
        tk.Button(bar, text="Settings", command=self.settings, padx=20).pack(side="left", expand=True, anchor="w", padx=6)
        self.cv = tk.Canvas(root, bg="#111", highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self.rescale())
        self.cv.bind("<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.move)
        self.cv.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.cv.bind("<Motion>", self.hover)
        self.cv.bind("<Configure>", lambda e: self.rescale() if self.img else self.welcome())
        self.enable_drop()
        root.bind("<Return>", lambda e: self.apply())
        root.bind("<Escape>", lambda e: (self.reset(), self.draw()))

    def welcome(self):
        self.cv.delete("all")
        text = "Click to choose a photo"
        if self.can_drop:
            text += "\nor drag one here"
        self.cv.create_text(self.cv.winfo_width() // 2, self.cv.winfo_height() // 2,
                            text=text, fill="#ccc", font=("sans", 16), justify="center")

    def choose(self):
        patterns = " ".join(f"*{t} *{t.upper()}" for t in TYPES)
        path = filedialog.askopenfilename(filetypes=[("Images", patterns)])
        if path:
            self.open(path)

    def enable_drop(self):
        try:
            self.root.tk.eval("package require tkdnd")
        except tk.TclError:
            self.can_drop = False
            return
        self.can_drop = True
        self.root.tk.call("tkdnd::drop_target", "register", self.cv, "DND_Files")
        cmd = self.root.register(self.dropped)
        self.root.tk.call("bind", self.cv, "<<Drop:DND_Files>>", cmd + " %D")

    def dropped(self, data):
        paths = self.root.tk.splitlist(data)
        if paths:  # open after the drop finishes, so the file manager isn't stuck
            self.root.after(10, self.open, paths[0])
        return "copy"

    def open(self, path):
        path = os.path.realpath(path)
        try:
            if os.path.splitext(path)[1].lower() not in TYPES:
                raise ValueError("Unsupported file type.")
            with Image.open(path) as f:
                if getattr(f, "n_frames", 1) > 1:
                    raise ValueError("Animated or multi-page images aren't supported.")
                img = ImageOps.exif_transpose(f)  # respect phone rotation
                img.load()
        except Exception as e:
            messagebox.showerror("Can't open image", str(e))
            return False
        self.img, self.path = img, path
        self.root.title(f"{os.path.basename(path)} - Croppy")
        self.reset()
        self.rescale()
        return True

    def reset(self):
        if not self.img:
            return
        w, h = self.img.size
        if self.s["square"]:
            d = min(w, h)
            x, y = (w - d) // 2, (h - d) // 2
            self.box = [x, y, x + d, y + d]
        else:
            self.box = [0, 0, w, h]

    def rescale(self):
        if not self.img:
            return
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        w, h = self.img.size
        self.k = max(min((cw - 2 * PAD) / w, (ch - 2 * PAD) / h, 1), 0.01)
        size = max(int(w * self.k), 1), max(int(h * self.k), 1)
        self.bright = self.img.convert("RGBA").resize(size, Image.LANCZOS)
        black = Image.new("RGBA", size, (0, 0, 0, 255))
        self.bright = Image.alpha_composite(black, self.bright).convert("RGB")
        self.dim = self.bright.point(lambda p: p * 35 // 100)
        self.ox, self.oy = (cw - size[0]) // 2, (ch - size[1]) // 2
        self.draw()

    def screen_box(self):
        return [v * self.k + (self.ox if i % 2 == 0 else self.oy)
                for i, v in enumerate(self.box)]

    def draw(self):
        if not self.img:
            return
        area = tuple(round(v * self.k) for v in self.box)
        view = self.dim.copy()
        view.paste(self.bright.crop(area), area[:2])
        self.photo = ImageTk.PhotoImage(view)
        self.cv.delete("all")
        self.cv.create_image(self.ox, self.oy, image=self.photo, anchor="nw")
        x1, y1, x2, y2 = self.screen_box()
        self.cv.create_rectangle(x1, y1, x2, y2, outline="white", width=2)
        for x in (x1, (x1 + x2) / 2, x2):
            for y in (y1, (y1 + y2) / 2, y2):
                if (x, y) != ((x1 + x2) / 2, (y1 + y2) / 2):
                    self.cv.create_rectangle(x - 5, y - 5, x + 5, y + 5, fill="white", outline="#333")

    def hit(self, x, y):
        """Which part of the box is under the pointer: n/s/e/w combo or 'move'."""
        x1, y1, x2, y2 = self.screen_box()
        if not (x1 - GRAB <= x <= x2 + GRAB and y1 - GRAB <= y <= y2 + GRAB):
            return ""
        v = min((abs(y - y1), "n"), (abs(y - y2), "s"))
        h = min((abs(x - x1), "w"), (abs(x - x2), "e"))
        edge = (v[1] if v[0] <= GRAB else "") + (h[1] if h[0] <= GRAB else "")
        return edge or "move"

    def hover(self, e):
        if not self.img:
            return
        cursors = {"n": "top_side", "s": "bottom_side", "w": "left_side", "e": "right_side",
                   "nw": "top_left_corner", "ne": "top_right_corner",
                   "sw": "bottom_left_corner", "se": "bottom_right_corner", "move": "fleur"}
        self.cv.config(cursor=cursors.get(self.hit(e.x, e.y), ""))

    def press(self, e):
        if not self.img:
            return self.choose()
        part = self.hit(e.x, e.y) if self.img else ""
        self.drag = (part, e.x, e.y, list(self.box)) if part else None

    def move(self, e):
        if not self.drag:
            return
        part, sx, sy, start = self.drag
        self.box = self.resize_box(part, (e.x - sx) / self.k, (e.y - sy) / self.k, start)
        self.draw()

    def resize_box(self, part, dx, dy, start):
        W, H = self.img.size
        x1, y1, x2, y2 = start
        dx, dy = round(dx), round(dy)
        if part == "move":
            dx = max(-x1, min(dx, W - x2))
            dy = max(-y1, min(dy, H - y2))
            return [x1 + dx, y1 + dy, x2 + dx, y2 + dy]
        if "w" in part: x1 = max(0, min(x1 + dx, x2 - 1))
        if "e" in part: x2 = min(W, max(x2 + dx, x1 + 1))
        if "n" in part: y1 = max(0, min(y1 + dy, y2 - 1))
        if "s" in part: y2 = min(H, max(y2 + dy, y1 + 1))
        if not self.s["square"]:
            return [x1, y1, x2, y2]
        # Square lock: the opposite side (or the center line) stays put.
        cx, cy = (start[0] + start[2]) // 2, (start[1] + start[3]) // 2
        room_w = x2 if "w" in part else W - x1 if "e" in part else 2 * min(cx, W - cx)
        room_h = y2 if "n" in part else H - y1 if "s" in part else 2 * min(cy, H - cy)
        if len(part) == 2:
            d = max(x2 - x1, y2 - y1)
        else:
            d = x2 - x1 if part in "we" else y2 - y1
        d = max(1, min(d, room_w, room_h))
        x1 = x2 - d if "w" in part else x1 if "e" in part else max(0, cx - d // 2)
        y1 = y2 - d if "n" in part else y1 if "s" in part else max(0, cy - d // 2)
        return [x1, y1, x1 + d, y1 + d]

    def apply(self):
        if not self.img:
            return
        if self.box == [0, 0, *self.img.size]:
            self.root.title("Drag a side of the box first - Croppy")
            return
        try:
            saved = save_crop(self.img, self.path, tuple(self.box), self.s)
        except Exception as e:
            messagebox.showerror("Crop not saved", str(e))
            return
        if self.s["close"]:
            self.root.destroy()
            return
        if self.s["mode"] == "copy":
            self.reset()
            self.draw()
        else:
            self.open(saved)
        self.root.title(f"Saved {os.path.basename(saved)} - Croppy")

    def settings(self):
        win = tk.Toplevel(self.root, padx=16, pady=12)
        win.title("Settings")
        win.transient(self.root)
        v = {k: (tk.BooleanVar if isinstance(d, bool) else tk.StringVar)(win, self.s[k])
             for k, d in DEFAULTS.items()}
        add = lambda w: w.pack(anchor="w")
        add(tk.Label(win, text="When I press Apply Crop:"))
        for value, text in (("copy", "Save a cropped copy (keep original)"),
                            ("keep_old", "Rename original as old, crop takes its name"),
                            ("replace", "Replace original with the crop")):
            add(tk.Radiobutton(win, text=text, variable=v["mode"], value=value))
        for key, text in (("crop_suffix", "Copy suffix"), ("old_suffix", "Old-file suffix")):
            add(tk.Label(win, text=text))
            add(tk.Entry(win, textvariable=v[key]))
        add(tk.Checkbutton(win, text="When replacing, move original to Trash", variable=v["trash"]))
        add(tk.Checkbutton(win, text="Close after applying", variable=v["close"]))
        add(tk.Checkbutton(win, text="Lock crop box to a square", variable=v["square"]))

        def done():
            new = {k: var.get() for k, var in v.items()}
            for k in ("crop_suffix", "old_suffix"):
                new[k] = new[k].replace("/", "").strip() or DEFAULTS[k]
            relock = new["square"] != self.s["square"]
            self.s = new
            try:
                os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
                with open(CONFIG, "w") as f:
                    json.dump(new, f)
            except OSError as e:
                messagebox.showerror("Settings not saved", str(e), parent=win)
            if relock:
                self.reset()
                self.draw()
            win.destroy()

        tk.Button(win, text="Save", command=done).pack(pady=(10, 0))


def main():
    root = tk.Tk(className="Croppy")
    root.title("Croppy")
    root.geometry(f"{int(root.winfo_screenwidth() * .7)}x{int(root.winfo_screenheight() * .75)}")
    root.minsize(360, 300)
    app = App(root)
    root.update()
    if len(sys.argv) > 1:
        app.open(sys.argv[1])
    root.mainloop()


if __name__ == "__main__":
    main()
