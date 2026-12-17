#!/usr/bin/python3
"""Croppy: open an image, drag the box, apply."""
import json, os, shutil, subprocess, sys, tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageDraw, ImageOps, ImageTk

CONFIG = os.path.expanduser("~/.config/croppy/settings.json")
DEFAULTS = {"mode": "copy", "crop_suffix": "_cropped", "old_suffix": "_old",
            "trash": True, "close": False, "square": False, "view": "classic",
            "color": "#ffffff", "invert": False}
TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff")
EDGE = 8  # room around the preview for handles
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


def load(path):
    """Open an image the right way up, or raise ValueError."""
    if os.path.splitext(path)[1].lower() not in TYPES:
        raise ValueError("Unsupported file type.")
    with Image.open(path) as f:
        if getattr(f, "n_frames", 1) > 1:
            raise ValueError("Animated or multi-page images aren't supported.")
        img = ImageOps.exif_transpose(f)
        img.load()
    return img


def offset(size, canvas):
    """Where an image of this size sits when centered on the canvas."""
    return (canvas[0] - size[0]) // 2, (canvas[1] - size[1]) // 2


class App:
    def __init__(self, root):
        self.root, self.s = root, load_settings()
        self.img = self.path = self.drag = None
        self.files = []
        self.asking = False
        bar = tk.Frame(root, bg="#222", pady=8)
        bar.pack(side="bottom", fill="x")
        tk.Button(bar, text="Apply Crop", command=self.apply, padx=20).pack(side="left", expand=True, anchor="e", padx=6)
        tk.Button(bar, text="Bulk Crop", command=self.bulk_menu, padx=20).pack(side="left", padx=6)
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

    def ask(self, args, then, fallback):
        """Run a zenity dialog without freezing the window."""
        if self.asking:
            return
        if not shutil.which("zenity"):
            result = fallback()
            if result:
                then(result)
            return
        self.asking = True
        out = tempfile.TemporaryFile("w+")
        proc = subprocess.Popen(["zenity", *args], stdout=out, stderr=subprocess.DEVNULL, text=True)

        def wait():
            if proc.poll() is None:
                return self.root.after(100, wait)
            self.asking = False
            out.seek(0)
            text = out.read().rstrip("\n")
            out.close()
            if proc.returncode == 0 and text:
                then(text)

        wait()

    def pick(self, then, multiple=False, folder=False):
        args = ["--file-selection", "--title=Choose"]
        types = [("Images", " ".join(f"*{t} *{t.upper()}" for t in TYPES))]
        if folder:
            args.append("--directory")
            fallback = filedialog.askdirectory
        else:
            args.append("--file-filter=Images | " + types[0][1])
            fallback = lambda: (filedialog.askopenfilenames if multiple
                                else filedialog.askopenfilename)(filetypes=types)
        if multiple:
            args += ["--multiple", "--separator=\n"]
        self.ask(args, then, fallback)

    def choose(self):
        self.pick(self.open)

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
        # open after the drop finishes, so the file manager isn't stuck
        if len(paths) == 1 and not os.path.isdir(paths[0]):
            self.root.after(10, self.open, paths[0])
        elif paths:
            self.root.after(10, self.open_bulk, paths)
        return "copy"

    def bulk_menu(self):
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Choose images...", command=self.bulk_files)
        menu.add_command(label="Choose a folder...", command=self.bulk_folder)
        try:
            menu.tk_popup(*self.root.winfo_pointerxy())
        finally:
            menu.grab_release()  # otherwise the menu can block clicks

    def bulk_files(self):
        self.pick(lambda r: self.open_bulk(r.split("\n") if isinstance(r, str) else r),
                  multiple=True)

    def bulk_folder(self):
        self.pick(lambda r: self.open_bulk([r]), folder=True)

    def open_bulk(self, paths):
        found = []
        made = (self.s["crop_suffix"], self.s["old_suffix"])
        for p in paths:
            if os.path.isdir(p):  # skip files Croppy made earlier
                found += [os.path.join(p, n) for n in sorted(os.listdir(p))
                          if os.path.splitext(n)[1].lower() in TYPES
                          and not os.path.splitext(n)[0].endswith(made)]
            else:
                found.append(p)
        files, bad = [], 0
        for p in dict.fromkeys(os.path.realpath(f) for f in found):
            try:
                files.append((p, load(p).size))  # one at a time to save RAM
            except Exception:
                bad += 1
            self.root.title(f"Loading {len(files)}... - Croppy")
            self.root.update_idletasks()
        if not files:
            self.root.title("Croppy")
            return messagebox.showerror("Bulk crop", "No images could be opened.")
        size = tuple(max(f[1][i] for f in files) for i in (0, 1))
        # Preview blends up to 20 images; all of them still get cropped.
        sample = files[::-(-len(files) // 20)]
        mix = Image.new("RGB", size)
        for n, (p, dims) in enumerate(sample, 1):
            layer = Image.new("RGB", size)
            layer.paste(load(p).convert("RGB"), offset(dims, size))
            mix = Image.blend(mix, layer, 1 / n)
        self.files, self.img, self.path = files, mix, None
        note = f", {bad} skipped" if bad else ""
        self.root.title(f"Bulk: {len(files)} images{note} - Croppy")
        self.reset()
        self.rescale()

    def apply_bulk(self):
        count = len(self.files)
        msg = f"Crop {count} images?"
        if len({f[1] for f in self.files}) > 1:
            msg += "\n\nSizes differ. They are centered, so check the results."
        if self.s["mode"] == "replace":
            msg += "\n\nOriginals will be replaced" + (
                " (moved to Trash)." if self.s["trash"] else " and permanently deleted.")
        if not messagebox.askokcancel("Bulk crop", msg):
            return
        done, same, failed = 0, 0, []
        x1, y1, x2, y2 = self.box
        for n, (path, _) in enumerate(self.files, 1):
            self.root.title(f"Cropping {n}/{count} - Croppy")
            self.root.update_idletasks()
            try:
                img = load(path)
                (w, h), (ox, oy) = img.size, offset(img.size, self.img.size)
                box = (max(x1 - ox, 0), max(y1 - oy, 0), min(x2 - ox, w), min(y2 - oy, h))
                if box[0] >= box[2] or box[1] >= box[3]:
                    raise ValueError("outside the crop box")
                if box == (0, 0, w, h):
                    same += 1
                    continue
                save_crop(img, path, box, self.s)
                done += 1
            except Exception as e:
                failed.append(f"{os.path.basename(path)}: {e}")
        report = f"Cropped {done} of {count}."
        if same:
            report += f"\n{same} needed no change."
        if failed:
            report += "\n\nFailed:\n" + "\n".join(failed[:8])
        messagebox.showinfo("Bulk crop", report)
        if self.s["close"]:
            return self.root.destroy()
        self.img, self.files = None, []
        self.root.title("Croppy")
        self.welcome()

    def uninstall(self):
        if not messagebox.askokcancel("Uninstall Croppy",
                "Remove Croppy from this computer?\nYour photos are not touched."):
            return
        try:
            subprocess.run(["pkexec", "apt-get", "remove", "-y", "croppy"],
                           check=True, capture_output=True)
        except Exception:
            return messagebox.showerror("Not uninstalled",
                                        "Run this in a terminal:\nsudo apt remove croppy")
        shutil.rmtree(os.path.dirname(CONFIG), ignore_errors=True)
        messagebox.showinfo("Croppy", "Croppy was uninstalled.")
        self.root.destroy()

    def open(self, path):
        path = os.path.realpath(path)
        try:
            img = load(path)
        except Exception as e:
            messagebox.showerror("Can't open image", str(e))
            return False
        self.files = []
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
        full = Image.new("RGB", (view.width + 2 * EDGE, view.height + 2 * EDGE), "#111111")
        full.paste(view, (EDGE, EDGE))
        mask = Image.new("L", full.size)
        pen = ImageDraw.Draw(mask)
        x1, y1, x2, y2 = [v + EDGE for v in area]
        pen.rectangle((x1, y1, x2, y2), outline=255, width=2)
        if self.s["view"] == "grid":
            i, j = min(28, (x2 - x1) // 3), min(28, (y2 - y1) // 3)
            for x in (x1 + i, x2 - i):
                pen.line((x, y1, x, y2), fill=255)
            for y in (y1 + j, y2 - j):
                pen.line((x1, y, x2, y), fill=255)
        else:
            mx, my = (x1 + x2) // 2, (y1 + y2) // 2
            for x in (x1, mx, x2):
                for y in (y1, my, y2):
                    if (x, y) != (mx, my):
                        pen.rectangle((x - 5, y - 5, x + 5, y + 5), fill=255)
        ink = ImageOps.invert(full) if self.s["invert"] else self.s["color"]
        full.paste(ink, (0, 0), mask)
        self.photo = ImageTk.PhotoImage(full)
        self.cv.delete("all")
        self.cv.create_image(self.ox - EDGE, self.oy - EDGE, image=self.photo, anchor="nw")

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
        if self.files:
            return self.apply_bulk()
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

        add(tk.Label(win, text="Crop box style:"))
        for value, text in (("classic", "Handles"), ("grid", "Corner squares")):
            add(tk.Radiobutton(win, text=text, variable=v["view"], value=value))

        def set_color(value):
            if value.startswith("rgb"):  # zenity format: rgb(r,g,b)
                nums = value[value.index("(") + 1:value.index(")")].split(",")
                value = "#%02x%02x%02x" % tuple(int(n) for n in nums[:3])
            v["color"].set(value)
            swatch.config(bg=value)

        def pick_color():
            from tkinter import colorchooser
            self.ask(["--color-selection", "--color=" + v["color"].get()], set_color,
                     lambda: colorchooser.askcolor(v["color"].get(), parent=win)[1])

        add(tk.Label(win, text="Crop tool color (click to change):"))
        swatch = tk.Button(win, bg=v["color"].get(), width=8, command=pick_color)
        add(swatch)
        add(tk.Checkbutton(win, text="Invert colors under the crop tool", variable=v["invert"]))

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
        tk.Button(win, text="Uninstall Croppy", fg="#b00", command=self.uninstall).pack(pady=(14, 0))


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
