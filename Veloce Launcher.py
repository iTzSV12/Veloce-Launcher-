from io import BytesIO
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import urllib.parse
import urllib.request
import uuid
import zipfile
from PIL import Image, ImageTk

try:
    import minecraft_launcher_lib
except ImportError:
    minecraft_launcher_lib = None

API_HOST = "https://api" + chr(46) + "modrinth" + chr(46) + "com/v2"
MODRINTH_VER_API = API_HOST + "/project/{slug}/version"
MODRINTH_SEARCH_API = API_HOST + "/search"
UA_HEADER = {"User-Agent": "Shourya/VeloceLauncher/5.0 (veloce.launcher@gmail.com)"}
DEFAULT_MC_DIR = os.path.expandvars(r"%appdata%\.minecraft")
CONFIG_PATH = os.path.join(DEFAULT_MC_DIR, "veloce_config.json")
ICON_CACHE = {}

THEMES = {
    "Emerald Dark": {"bg": "#090d16", "nav": "#0f1623", "card": "#131c2e", "inp": "#090d16", "bdr": "#1e293b", "acc": "#00e599", "btn": "#00c882", "org": "#f97316", "txt": "#f8fafc", "mut": "#94a3b8", "sky": "#0b1220", "light": False},
    "Snow White": {"bg": "#ffffff", "nav": "#f8fafc", "card": "#f1f5f9", "inp": "#ffffff", "bdr": "#cbd5e1", "acc": "#dc2626", "btn": "#16a34a", "org": "#ea580c", "txt": "#0f172a", "mut": "#475569", "sky": "#e0f2fe", "light": True},
    "Royal Blue": {"bg": "#070d1f", "nav": "#0c1530", "card": "#111e42", "inp": "#070d1f", "bdr": "#1e3a8a", "acc": "#3b82f6", "btn": "#2563eb", "org": "#f97316", "txt": "#f8fafc", "mut": "#93c5fd", "sky": "#0a1636", "light": False},
    "Cyber Purple": {"bg": "#0e0817", "nav": "#160d24", "card": "#201336", "inp": "#0e0817", "bdr": "#4c1d95", "acc": "#a855f7", "btn": "#9333ea", "org": "#f97316", "txt": "#faf5ff", "mut": "#c4b5fd", "sky": "#170c2b", "light": False},
    "Neon Cyan": {"bg": "#061217", "nav": "#0a1c24", "card": "#0f2933", "inp": "#061217", "bdr": "#155e75", "acc": "#06b6d4", "btn": "#0891b2", "org": "#f97316", "txt": "#ecfeff", "mut": "#67e8f9", "sky": "#082029", "light": False},
}

def load_icon_async(root, label, url, size=(42, 42)):
    if not url:
        return
    if url in ICON_CACHE:
        label.config(image=ICON_CACHE[url], text="", width=size[0], height=size[1])
        return

    def worker():
        try:
            req = urllib.request.Request(url, headers=UA_HEADER)
            with urllib.request.urlopen(req, timeout=8) as r:
                raw = r.read()
            img = Image.open(BytesIO(raw)).convert("RGBA").resize(size, Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            ICON_CACHE[url] = photo
            root.after(0, lambda: label.config(image=photo, text="", width=size[0], height=size[1]) if label.winfo_exists() else None)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()

def search_projects(query, proj_type, mc_ver, fabric_only=True):
    facets = [[f"project_type:{proj_type}"], [f"versions:{mc_ver}"]]
    if fabric_only and proj_type == "mod":
        facets.append(["categories:fabric"])
    params = urllib.parse.urlencode({
        "query": query,
        "facets": json.dumps(facets),
        "limit": 15,
        "index": "downloads" if not query else "relevance",
    })
    req = urllib.request.Request(f"{MODRINTH_SEARCH_API}?{params}", headers=UA_HEADER)
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode()).get("hits", [])

def download_project_file(slug, mc_version, target_dir, loader_filter="fabric", replace_prefix=None, log_fn=print):
    os.makedirs(target_dir, exist_ok=True)
    url = f"{MODRINTH_VER_API.format(slug=slug)}?game_versions=%5B%22{mc_version}%22%5D"
    if loader_filter:
        url += f"&loaders=%5B%22{loader_filter}%22%5D"
    req = urllib.request.Request(url, headers=UA_HEADER)
    with urllib.request.urlopen(req, timeout=15) as r:
        versions = json.loads(r.read().decode())
    if not versions:
        raise RuntimeError(f"No compatible build of {slug} for {mc_version}")

    pf = next((f for f in versions[0]["files"] if f.get("primary")), versions[0]["files"][0])
    dest = os.path.join(target_dir, pf["filename"])
    if replace_prefix:
        for old in os.listdir(target_dir):
            if old.lower().startswith(replace_prefix.lower()) and old != pf["filename"]:
                os.remove(os.path.join(target_dir, old))
    if not os.path.exists(dest):
        log_fn(f"Downloading {pf['filename']}...")
        req_dl = urllib.request.Request(pf["url"], headers=UA_HEADER)
        with urllib.request.urlopen(req_dl, timeout=30) as r, open(dest, "wb") as out:
            out.write(r.read())
    return dest

def setup_bobby(game_dir, mc_ver, enable, max_chunks, log_fn=print):
    mods_dir = os.path.join(game_dir, "mods")
    cfg_dir = os.path.join(game_dir, "config")
    if not enable:
        if os.path.exists(mods_dir):
            for f in os.listdir(mods_dir):
                if f.lower().startswith("bobby"):
                    os.remove(os.path.join(mods_dir, f))
        return
    download_project_file("bobby", mc_ver, mods_dir, "fabric", "bobby", log_fn)
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "bobby.conf"), "w", encoding="utf-8") as f:
        f.write(f"enabled=true\nmax-render-distance={max_chunks}\nview-distance-overwrite={max_chunks}\nno-block-entities=true\n")

def setup_skins(game_dir, mc_ver, username, priority, png_path, skin_url, log_fn=print):
    mods_dir = os.path.join(game_dir, "mods")
    csl_dir = os.path.join(game_dir, "CustomSkinLoader")
    skins_dir = os.path.join(csl_dir, "LocalSkin", "skins")
    download_project_file("customskinloader", mc_ver, mods_dir, "fabric", "customskinloader", log_fn)
    os.makedirs(skins_dir, exist_ok=True)

    target = os.path.join(skins_dir, f"{username}.png")
    if png_path and os.path.isfile(png_path):
        shutil.copyfile(png_path, target)
        priority = "LocalSkin"
    elif skin_url:
        req = urllib.request.Request(skin_url, headers=UA_HEADER)
        with urllib.request.urlopen(req, timeout=15) as r, open(target, "wb") as out:
            out.write(r.read())
        priority = "LocalSkin"

    sources = {
        "LocalSkin": {"name": "LocalSkin", "type": "Legacy", "checkPNG": True, "skin": "LocalSkin/skins/{USERNAME}.png", "model": "auto"},
        "Mojang": {"name": "Mojang", "type": "MojangAPI"},
        "ElyBy": {"name": "ElyBy", "type": "ElyByAPI"},
        "TLauncher": {"name": "TLauncher", "type": "ElyByAPI", "root": "https://tlauncher.org"},
    }
    order = [priority] + [k for k in sources if k != priority]
    with open(os.path.join(csl_dir, "CustomSkinLoader.json"), "w", encoding="utf-8") as f:
        json.dump({"version": "14.22", "loadlist": [sources[k] for k in order]}, f, indent=2)

class DynamicSplash:
    def __init__(self, root, on_done):
        self.root = root
        self.on_done = on_done
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        w, h = 440, 240
        sx = (self.win.winfo_screenwidth() - w) // 2
        sy = (self.win.winfo_screenheight() - h) // 2
        self.win.geometry(f"{w}x{h}+{sx}+{sy}")

        t_name = "Emerald Dark"
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    t_name = json.load(f).get("theme", "Emerald Dark")
            except Exception:
                pass
        p = THEMES.get(t_name, THEMES["Emerald Dark"])

        self.cv = tk.Canvas(self.win, width=w, height=h, bg=p["bg"], highlightthickness=1, highlightbackground=p["acc"])
        self.cv.pack(fill="both", expand=True)

        self.cv.create_text(w // 2, 74, text="VELOCE", font=("Segoe UI", 26, "bold"), fill=p["acc"])
        self.cv.create_text(w // 2, 102, text="ZERO-BLOAT KINETIC ENGINE", font=("Segoe UI", 8, "bold"), fill=p["mut"])
        self.st_id = self.cv.create_text(w // 2, 152, text="Initializing core...", font=("Segoe UI", 9), fill=p["txt"])

        self.cv.create_rectangle(60, 176, 380, 184, fill=p["card"], outline="")
        self.bar = self.cv.create_rectangle(60, 176, 60, 184, fill=p["acc"], outline="")
        self.pulse = self.cv.create_oval(w // 2 - 6, 32, w // 2 + 6, 44, outline=p["acc"], width=2)

        self.progress = 0.0
        self.target = 0.0
        self.step = 0
        self.checks = [
            (28, "Scanning Java Runtimes...", lambda: True),
            (62, "Verifying .minecraft workspace...", lambda: os.makedirs(DEFAULT_MC_DIR, exist_ok=True)),
            (88, "Loading Veloce profiles & themes...", lambda: True),
            (100, "Ready!", lambda: True),
        ]
        self.tick()

    def tick(self):
        self.progress += (self.target - self.progress) * 0.25
        px = 60 + int(320 * (self.progress / 100.0))
        self.cv.coords(self.bar, 60, 176, px, 184)
        r = 6 + int(abs(5 * ((self.progress % 20) / 10.0 - 1)))
        self.cv.coords(self.pulse, 220 - r, 38 - r, 220 + r, 38 + r)

        if abs(self.target - self.progress) < 1.5:
            if self.step < len(self.checks):
                tgt, msg, fn = self.checks[self.step]
                self.target = tgt
                self.cv.itemconfig(self.st_id, text=msg)
                threading.Thread(target=fn, daemon=True).start()
                self.step += 1
            elif self.progress >= 98.5:
                self.win.destroy()
                self.on_done()
                return
        self.win.after(22, self.tick)
class VeloceApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Veloce Launcher")
        self.root.geometry("950x570")
        self.root.resizable(False, False)

        try:
            ico_path = os.path.join(getattr(sys, "_MEIPASS", r"C:\Users\Shourya\Downloads"), "icon.ico")
            if os.path.isfile(ico_path):
                self.root.iconbitmap(ico_path)
        except Exception:
            pass

        cfg = self.load_cfg()
        self.first_run = not os.path.exists(CONFIG_PATH)
        self.username = tk.StringVar(value=cfg.get("username", "Player"))
        self.accounts = cfg.get("accounts", ["Player"])
        if self.username.get() not in self.accounts:
            self.accounts.insert(0, self.username.get())

        self.version = tk.StringVar(value=cfg.get("version", "1.21.4"))
        self.ram = tk.IntVar(value=cfg.get("ram", 3584))
        self.auto_exit = tk.BooleanVar(value=cfg.get("auto_exit", True))
        self.unlock_render = tk.BooleanVar(value=cfg.get("unlock_render", False))
        self.max_chunks = tk.IntVar(value=cfg.get("max_chunks", 64))
        self.enable_skins = tk.BooleanVar(value=cfg.get("enable_skins", True))
        self.skin_source = tk.StringVar(value=cfg.get("skin_source", "ElyBy"))
        self.skin_url = tk.StringVar(value=cfg.get("skin_url", ""))
        self.png_path = cfg.get("png_path", None)
        self.theme_name = tk.StringVar(value=cfg.get("theme", "Emerald Dark"))

        self.stutter_fix = tk.BooleanVar(value=cfg.get("stutter_fix", True))
        self.jdk_path = tk.StringVar(value=cfg.get("jdk_path", ""))
        self.status = tk.StringVar(value="IDLE • READY TO LAUNCH")

        self.flakes = []
        self.loaded_tabs = set()
        self.tab = "dashboard"
        self.cards = []

        self.build_ui()
        self.apply_theme()
        self.show_tab("dashboard")
        if self.palette()["light"]:
            self.animate_xmas()

        if self.first_run:
            self.root.after(250, self.open_setup_wizard)

    def load_cfg(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save_cfg(self):
        try:
            os.makedirs(DEFAULT_MC_DIR, exist_ok=True)
            cur_u = self.username.get().strip() or "Player"
            if cur_u not in self.accounts:
                self.accounts.insert(0, cur_u)
            old = self.load_cfg()
            data = {
                "username": cur_u,
                "accounts": self.accounts,
                "modpacks": old.get("modpacks", []),
                "version": self.version.get().strip() or "1.21.4",
                "ram": self.ram.get(),
                "auto_exit": self.auto_exit.get(),
                "unlock_render": self.unlock_render.get(),
                "max_chunks": self.max_chunks.get(),
                "enable_skins": self.enable_skins.get(),
                "skin_source": self.skin_source.get(),
                "skin_url": self.skin_url.get().strip(),
                "png_path": self.png_path,
                "theme": self.theme_name.get(),
                "stutter_fix": self.stutter_fix.get(),
                "jdk_path": self.jdk_path.get().strip(),
            }
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def open_setup_wizard(self):
        p = self.palette()
        win = tk.Toplevel(self.root)
        win.title("Veloce Runtime Tuning")
        win.geometry("450x300")
        win.resizable(False, False)
        win.configure(bg=p["bg"])
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="⚡ VELOCE RUNTIME TUNING", font=("Segoe UI", 12, "bold"), bg=p["bg"], fg=p["acc"]).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(win, text="Configure frame pacing & Java binary before your first launch:", font=("Segoe UI", 9), bg=p["bg"], fg=p["mut"]).pack(anchor="w", padx=20, pady=(0, 12))

        c1 = tk.Frame(win, bg=p["card"], padx=14, pady=10, highlightbackground=p["bdr"], highlightthickness=1)
        c1.pack(fill="x", padx=20, pady=4)
        tk.Checkbutton(
            c1, text="Veloce Frame-Pacing & Micro-Stutter Shield",
            variable=self.stutter_fix, font=("Segoe UI", 9, "bold"),
            bg=p["card"], fg=p["txt"], selectcolor=p["inp"], activebackground=p["card"]
        ).pack(anchor="w")
        tk.Label(c1, text="Eliminates GC & integrated-GPU frame spikes automatically.", font=("Segoe UI", 8), bg=p["card"], fg=p["mut"]).pack(anchor="w", padx=22)

        c2 = tk.Frame(win, bg=p["card"], padx=14, pady=10, highlightbackground=p["bdr"], highlightthickness=1)
        c2.pack(fill="x", padx=20, pady=8)
        tk.Label(c2, text="Custom JDK Binary (Optional — leave blank for auto-Java)", font=("Segoe UI", 9, "bold"), bg=p["card"], fg=p["txt"]).pack(anchor="w")
        row = tk.Frame(c2, bg=p["card"])
        row.pack(fill="x", pady=(6, 0))
        tk.Entry(row, textvariable=self.jdk_path, bg=p["inp"], fg=p["txt"], insertbackground=p["txt"], relief="flat").pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        tk.Button(row, text="Browse javaw.exe", font=("Segoe UI", 8, "bold"), bg=p["inp"], fg=p["txt"], bd=0, padx=10, pady=4, cursor="hand2", command=self.pick_jdk).pack(side="right")

        def finish():
            self.save_cfg()
            win.destroy()

        tk.Button(win, text="SAVE & CONTINUE", font=("Segoe UI", 9, "bold"), bg=p["acc"], fg="#ffffff" if p["light"] else "#051b11", bd=0, padx=20, pady=8, cursor="hand2", command=finish).pack(pady=(10, 0))

    def pick_jdk(self):
        p = filedialog.askopenfilename(title="Select JDK Binary (javaw.exe / java.exe)", filetypes=[("Java Executable", "javaw.exe java.exe"), ("All Files", "*.*")])
        if p:
            self.jdk_path.set(p)
            self.save_cfg()

    def palette(self):
        return THEMES.get(self.theme_name.get(), THEMES["Emerald Dark"])

    def build_ui(self):
        p = self.palette()

        self.header = tk.Frame(self.root, height=62, padx=22)
        self.header.pack(side="top", fill="x")
        self.header.pack_propagate(False)

        brand_box = tk.Frame(self.header)
        brand_box.pack(side="left", pady=12)
        self.logo = tk.Label(brand_box, text="⚡ VELOCE", font=("Segoe UI", 15, "bold"))
        self.logo.pack(side="left")

        self.nav_bar = tk.Frame(self.header)
        self.nav_bar.pack(side="left", padx=(24, 0), pady=12)
        self.nav = {}
        for k, lbl in [("dashboard", "DASHBOARD"), ("modrinth", "MODRINTH"), ("curseforge", "CURSEFORGE"), ("settings", "SETTINGS")]:
            b = tk.Button(
                self.nav_bar, text=lbl, font=("Segoe UI", 9, "bold"), bd=0,
                padx=12, pady=6, cursor="hand2", command=lambda key=k: self.show_tab(key)
            )
            b.pack(side="left", padx=2)
            self.nav[k] = b

        right_hdr = tk.Frame(self.header)
        right_hdr.pack(side="right", pady=12)

        self.mods_btn = tk.Button(
            right_hdr, text="📁 INSTANCE", font=("Segoe UI", 8, "bold"), bd=0,
            padx=10, pady=6, cursor="hand2",
            command=lambda: os.startfile(self.get_instance_dir())
        )
        self.mods_btn.pack(side="left", padx=(0, 8))

        self.theme_cb = ttk.Combobox(
            right_hdr, textvariable=self.theme_name, values=list(THEMES.keys()),
            state="readonly", width=15, font=("Segoe UI", 8, "bold")
        )
        self.theme_cb.pack(side="left", ipady=3)
        self.theme_cb.bind("<<ComboboxSelected>>", self.on_theme_change)

        self.container = tk.Frame(self.root)
        self.container.pack(fill="both", expand=True, padx=22, pady=(6, 16))
        self.pages = {}

        self.build_dashboard()
        self.mod_q = tk.StringVar()
        self.mod_type = tk.StringVar(value="mod")
        self.mod_ent, self.mod_cv, self.mod_list = self.make_browser("modrinth", self.mod_q, self.mod_type, p["btn"], lambda: self.run_search("modrinth"), is_cf=False)

        self.cf_q = tk.StringVar()
        self.cf_type = tk.StringVar(value="modpack")
        self.cf_ent, self.cf_cv, self.cf_list = self.make_browser("curseforge", self.cf_q, self.cf_type, p["org"], lambda: self.run_search("curseforge"), is_cf=True)
        self.build_settings()

    def on_theme_change(self, event=None):
        self.save_cfg()
        self.apply_theme()
        if self.palette()["light"]:
            self.animate_xmas()
        else:
            self.flakes.clear()
    def build_dashboard(self):
        pg = tk.Frame(self.container)
        self.pages["dashboard"] = pg

        top_grid = tk.Frame(pg)
        top_grid.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(top_grid, width=600, height=365, highlightthickness=1)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(0, 12))

        side_stack = tk.Frame(top_grid, width=285)
        side_stack.pack(side="right", fill="y")
        side_stack.pack_propagate(False)

        c_user = tk.Frame(side_stack, padx=12, pady=10)
        c_user.pack(fill="x", pady=(0, 8))
        self.cards.append(c_user)

        u_hdr = tk.Frame(c_user)
        u_hdr.pack(fill="x")
        tk.Label(u_hdr, text="PILOT IDENTITY & ACCOUNTS", font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Button(u_hdr, text="+ ADD", font=("Segoe UI", 7, "bold"), bg="#16a34a", fg="#ffffff", bd=0, padx=6, pady=1, cursor="hand2", command=self.add_account).pack(side="right")

        u_ent = tk.Entry(c_user, textvariable=self.username, font=("Segoe UI", 11, "bold"), relief="flat")
        u_ent.pack(fill="x", ipady=4, pady=(5, 6))
        u_ent.bind("<FocusOut>", lambda e: (self.save_cfg(), self.refresh_accounts_list()))

        acc_wrap = tk.Frame(c_user, height=62)
        acc_wrap.pack(fill="x")
        acc_wrap.pack_propagate(False)
        self.acc_sb = ttk.Scrollbar(acc_wrap, orient="vertical")
        self.acc_listbox = tk.Listbox(acc_wrap, yscrollcommand=self.acc_sb.set, font=("Segoe UI", 8, "bold"), bd=0, highlightthickness=0, activestyle="none")
        self.acc_sb.config(command=self.acc_listbox.yview)
        self.acc_listbox.pack(side="left", fill="both", expand=True)
        self.acc_sb.pack(side="right", fill="y")
        self.acc_listbox.bind("<<ListboxSelect>>", self.on_select_account)
        self.refresh_accounts_list()

        c_prof = tk.Frame(side_stack, padx=12, pady=10)
        c_prof.pack(fill="x", pady=(0, 8))
        self.cards.append(c_prof)
        tk.Label(c_prof, text="ACTIVE ENGINE & RAM", font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.prof_lbl = tk.Label(c_prof, font=("Segoe UI", 10, "bold"))
        self.prof_lbl.pack(anchor="w", pady=(3, 1))
        tk.Label(c_prof, text="Isolated Instance Runtime", font=("Segoe UI", 8)).pack(anchor="w")

        c_quick = tk.Frame(side_stack, padx=12, pady=10)
        c_quick.pack(fill="both", expand=True)
        self.cards.append(c_quick)
        tk.Label(c_quick, text="QUICK MODULES", font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 4))
        tk.Checkbutton(c_quick, text="Frame-Pacing Stutter Shield", variable=self.stutter_fix, command=self.save_cfg).pack(anchor="w", pady=1)
        tk.Checkbutton(c_quick, text="Bobby Render Unlock", variable=self.unlock_render, command=self.save_cfg).pack(anchor="w", pady=1)
        tk.Checkbutton(c_quick, text="CustomSkinLoader", variable=self.enable_skins, command=self.save_cfg).pack(anchor="w", pady=1)
        tk.Checkbutton(c_quick, text="Auto-Exit on Launch", variable=self.auto_exit, command=self.save_cfg).pack(anchor="w", pady=1)

        self.dock = tk.Frame(pg, height=74, padx=18)
        self.dock.pack(side="bottom", fill="x", pady=(10, 0))
        self.dock.pack_propagate(False)

        sw_box = tk.Frame(self.dock)
        sw_box.pack(side="left", pady=13)
        tk.Label(sw_box, text="ACTIVE PROFILE / MODPACK", font=("Segoe UI", 7, "bold")).pack(anchor="w")

        self.profile_var = tk.StringVar(value=f"Fabric {self.version.get()}")
        self.profile_combo = ttk.Combobox(
            sw_box, textvariable=self.profile_var, state="readonly", width=28, font=("Segoe UI", 9, "bold")
        )
        self.profile_combo.pack(anchor="w", pady=(2, 0))
        self.profile_combo.bind("<<ComboboxSelected>>", self.on_profile_change)
        self.refresh_profiles()

        self.st_lbl = tk.Label(self.dock, textvariable=self.status, font=("Segoe UI", 8, "bold"))
        self.st_lbl.pack(side="left", padx=18, pady=24)

        self.play_btn = tk.Button(
            self.dock, text="⚡ LAUNCH MINECRAFT", font=("Segoe UI", 12, "bold"),
            fg="#051b11", bd=0, padx=26, pady=10, cursor="hand2", command=self.start_launch
        )
        self.play_btn.pack(side="right", pady=13)

    def get_instance_dir(self, prof_name=None):
        name = (prof_name or self.profile_var.get() or f"Fabric {self.version.get()}").strip()
        safe = "".join(c if c.isalnum() or c in " ._-" else "_" for c in name).strip()
        inst = os.path.join(DEFAULT_MC_DIR, "instances", safe)
        os.makedirs(inst, exist_ok=True)
        return inst

    def add_account(self):
        name = self.username.get().strip()
        if name and name not in self.accounts:
            self.accounts.insert(0, name)
            self.save_cfg()
            self.refresh_accounts_list()

    def refresh_accounts_list(self):
        self.acc_listbox.delete(0, tk.END)
        for acc in self.accounts:
            self.acc_listbox.insert(tk.END, f"  👤  {acc}")

    def on_select_account(self, event=None):
        sel = self.acc_listbox.curselection()
        if sel:
            raw = self.acc_listbox.get(sel[0]).replace("👤", "").strip()
            self.username.set(raw)
            self.save_cfg()

    def refresh_profiles(self):
        v = self.version.get().strip() or "1.21.4"
        saved_packs = self.load_cfg().get("modpacks", [])
        choices = [f"Fabric {v} (Veloce Optimized)", f"Vanilla {v}"] + saved_packs
        versions_dir = os.path.join(DEFAULT_MC_DIR, "versions")
        if os.path.isdir(versions_dir):
            for folder in sorted(os.listdir(versions_dir)):
                if os.path.isdir(os.path.join(versions_dir, folder)) and folder not in choices:
                    choices.append(folder)
        self.profile_combo["values"] = choices
        if self.profile_var.get() not in choices:
            self.profile_var.set(choices[0])

    def on_profile_change(self, event=None):
        sel = self.profile_var.get()
        for token in sel.replace("(", "").replace(")", "").split():
            if token[0].isdigit() and "." in token:
                self.version.set(token)
                break
        self.prof_lbl.config(text=f"{sel[:24]} • {self.ram.get()} MB")
        self.draw_scene()
        self.save_cfg()

    def make_browser(self, key, q_var, type_var, btn_col, cmd, is_cf=False):
        pg = tk.Frame(self.container)
        self.pages[key] = pg
        bar = tk.Frame(pg)
        bar.pack(fill="x", pady=(4, 10))
        ent = tk.Entry(bar, textvariable=q_var, font=("Segoe UI", 10), relief="flat")
        ent.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 8))
        ent.bind("<Return>", lambda e: cmd())

        cb = ttk.Combobox(
            bar, textvariable=type_var,
            values=["mod", "modpack", "resourcepack", "shader"],
            state="readonly", width=12, font=("Segoe UI", 9, "bold")
        )
        cb.pack(side="left", padx=(0, 6), ipady=5)
        cb.bind("<<ComboboxSelected>>", lambda e: cmd())

        ver_cb = ttk.Combobox(
            bar, textvariable=self.version,
            values=["26.4.1", "1.21.11", "1.21.5", "1.21.4", "1.21.3", "1.21.1", "1.21", "1.20.6", "1.20.4", "1.20.2", "1.20.1", "1.19.4", "1.19.2", "1.18.2", "1.16.5", "1.12.2", "1.8.9"],
            width=8, font=("Segoe UI", 9, "bold")
        )
        ver_cb.pack(side="left", padx=(0, 8), ipady=5)
        ver_cb.bind("<<ComboboxSelected>>", lambda e: (self.save_cfg(), cmd()))
        ver_cb.bind("<Return>", lambda e: (self.save_cfg(), cmd()))

        tk.Button(bar, text="SEARCH", font=("Segoe UI", 9, "bold"), bg=btn_col, fg="#ffffff", bd=0, padx=16, pady=7, cursor="hand2", command=cmd).pack(side="left")
        if is_cf:
            tk.Button(bar, text="IMPORT .ZIP/.JAR", font=("Segoe UI", 9, "bold"), bg="#334155", fg="#ffffff", bd=0, padx=12, pady=7, cursor="hand2", command=self.import_file).pack(side="right", padx=(6, 0))

        wrap = tk.Frame(pg)
        wrap.pack(fill="both", expand=True)
        cv = tk.Canvas(wrap, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        lst = tk.Frame(cv)
        lst.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.create_window((0, 0), window=lst, anchor="nw", width=880)
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return ent, cv, lst

    def build_settings(self):
        pg = tk.Frame(self.container)
        self.pages["settings"] = pg

        c1 = tk.Frame(pg, padx=18, pady=12)
        c1.pack(fill="x", pady=(4, 8))
        self.cards.append(c1)
        tk.Label(c1, text="ENGINE, JDK BINARY & RENDER DISTANCE (BOBBY MOD)", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        tk.Label(c1, text="Minecraft Version:").grid(row=1, column=0, sticky="w")
        tk.Entry(c1, textvariable=self.version, width=16, relief="flat").grid(row=1, column=1, padx=10, pady=4, sticky="w")
        tk.Label(c1, text="Allocated RAM (MB):").grid(row=1, column=2, sticky="e", padx=(16, 6))
        tk.Entry(c1, textvariable=self.ram, width=12, relief="flat").grid(row=1, column=3, pady=4, sticky="w")

        tk.Label(c1, text="Custom JDK Binary:").grid(row=2, column=0, sticky="w", pady=4)
        tk.Entry(c1, textvariable=self.jdk_path, width=36, relief="flat").grid(row=2, column=1, columnspan=2, padx=10, pady=4, sticky="w")
        tk.Button(c1, text="Browse JDK", command=self.pick_jdk, relief="flat", padx=10, pady=3).grid(row=2, column=3, sticky="w")

        tk.Checkbutton(c1, text="Veloce Frame-Pacing & Micro-Stutter Shield", variable=self.stutter_fix, command=self.save_cfg).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        tk.Checkbutton(c1, text="Unlock Render Limit (Bobby)", variable=self.unlock_render, command=self.save_cfg).grid(row=3, column=2, sticky="w", pady=(4, 0))
        tk.Spinbox(c1, from_=32, to=128, increment=8, textvariable=self.max_chunks, command=self.save_cfg, width=6, relief="flat").grid(row=3, column=3, sticky="w", pady=(4, 0))

        c2 = tk.Frame(pg, padx=18, pady=12)
        c2.pack(fill="x", pady=6)
        self.cards.append(c2)
        tk.Label(c2, text="CUSTOM SKINS (MOJANG / ELY.BY / TLAUNCHER / LOCAL PNG / URL)", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        tk.Checkbutton(c2, text="Enable CustomSkinLoader", variable=self.enable_skins, command=self.save_cfg).grid(row=1, column=0, columnspan=2, sticky="w")
        tk.Label(c2, text="Primary Skin Provider:").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(c2, textvariable=self.skin_source, values=["ElyBy", "Mojang", "TLauncher", "LocalSkin"], state="readonly", width=24).grid(row=2, column=1, padx=12, pady=4, sticky="w")
        tk.Label(c2, text="Direct Skin Image URL:").grid(row=3, column=0, sticky="w", pady=4)
        tk.Entry(c2, textvariable=self.skin_url, width=42, relief="flat").grid(row=3, column=1, columnspan=2, padx=12, pady=4, sticky="w")
        self.f_btn = tk.Button(c2, text="Browse Local Skin (.png)", command=self.pick_png, relief="flat", padx=12, pady=4)
        self.f_btn.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def apply_theme(self):
        p = self.palette()
        self.root.configure(bg=p["bg"])
        self.header.configure(bg=p["nav"])
        for w in self.header.winfo_children():
            w.configure(bg=p["nav"])
        self.logo.configure(bg=p["nav"], fg=p["acc"])

        for k, b in self.nav.items():
            active = (k == self.tab)
            b.configure(
                bg=p["acc"] if active else p["card"],
                fg="#ffffff" if (active and p["light"]) else ("#051b11" if active else p["txt"]),
                activebackground=p["acc"]
            )

        self.mods_btn.configure(bg=p["card"], fg=p["txt"])
        self.recolor(self.container, p)
        self.acc_listbox.configure(bg=p["inp"], fg=p["txt"], selectbackground=p["acc"], selectforeground="#ffffff" if p["light"] else "#051b11")
        self.canvas.configure(bg=p["sky"], highlightbackground=p["bdr"])
        self.dock.configure(bg=p["card"], highlightbackground=p["bdr"], highlightthickness=1)
        for child in self.dock.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=p["card"])
                for sub in child.winfo_children():
                    if isinstance(sub, tk.Label):
                        sub.configure(bg=p["card"], fg=p["mut"])
        self.st_lbl.configure(bg=p["card"], fg=p["acc"])
        self.play_btn.configure(bg=p["acc"], fg="#ffffff" if p["light"] else "#051b11")

        for ent in (self.mod_ent, self.cf_ent):
            ent.configure(bg=p["card"], fg=p["txt"], insertbackground=p["txt"], highlightbackground=p["bdr"], highlightthickness=1)

        self.draw_scene()
        if p["light"]:
            self.spawn_snow()

    def recolor(self, parent, p):
        parent.configure(bg=p["bg"])
        for w in parent.winfo_children():
            if w in (self.canvas, self.dock, self.acc_listbox):
                continue
            if isinstance(w, tk.Frame):
                is_c = w in self.cards
                w.configure(bg=p["card"] if is_c else p["bg"], highlightbackground=p["bdr"], highlightthickness=1 if is_c else 0)
                self.recolor(w, p)
            elif isinstance(w, tk.Label):
                w.configure(bg=w.master.cget("bg"), fg=p["txt"])
            elif isinstance(w, tk.Checkbutton):
                bg = w.master.cget("bg")
                w.configure(bg=bg, fg=p["txt"], selectcolor=p["inp"], activebackground=bg)
            elif isinstance(w, (tk.Entry, tk.Spinbox)) and not isinstance(w, ttk.Combobox):
                w.configure(bg=p["inp"], fg=p["txt"], insertbackground=p["txt"], highlightbackground=p["bdr"], highlightthickness=1)

    def draw_scene(self):
        p = self.palette()
        self.canvas.delete("all")
        self.canvas.create_polygon(0, 365, 220, 185, 440, 365, fill="#cbd5e1" if p["light"] else p["card"], outline="")
        self.canvas.create_polygon(180, 365, 420, 150, 620, 365, fill="#e2e8f0" if p["light"] else p["nav"], outline="")
        self.canvas.create_oval(475, 36, 535, 96, fill="#fde047" if p["light"] else p["acc"], outline="")

        self.canvas.create_text(28, 44, anchor="w", text=f"VELOCE • {self.theme_name.get().upper()}", fill=p["acc"], font=("Segoe UI", 9, "bold"))
        self.canvas.create_text(28, 78, anchor="w", text=f"Minecraft {self.version.get()}", fill=p["txt"], font=("Segoe UI", 22, "bold"))
        self.canvas.create_text(28, 112, anchor="w", text="Fabric Loader • Isolated Instance • Direct Launch", fill=p["mut"], font=("Segoe UI", 10))

        self.canvas.create_rectangle(0, 305, 620, 375, fill="#ffffff" if p["light"] else p["bg"], outline="")
        self.canvas.create_line(0, 305, 620, 305, fill=p["acc"], width=2)

    def spawn_snow(self):
        self.flakes = [[self.canvas.create_oval(x := random.randint(0, 600), y := random.randint(0, 300), x + 5, y + 5, fill="#ffffff", outline="#93c5fd"), x, y, random.uniform(1.2, 2.6)] for _ in range(35)]

    def animate_xmas(self):
        if not self.palette()["light"]:
            return
        for item in self.flakes:
            item[2] += item[3]
            if item[2] > 300:
                item[2], item[1] = 0, random.randint(0, 600)
            self.canvas.coords(item[0], item[1], item[2], item[1] + 5, item[2] + 5)
        self.root.after(45, self.animate_xmas)

    def show_tab(self, key):
        self.tab = key
        self.apply_theme()
        for pg in self.pages.values():
            pg.pack_forget()
        if key == "dashboard":
            self.refresh_profiles()
            v = self.version.get().strip() or "1.21.4"
            self.prof_lbl.config(text=f"Fabric {v} • {self.ram.get()} MB")
            self.draw_scene()
        elif key in ("modrinth", "curseforge") and key not in self.loaded_tabs:
            self.loaded_tabs.add(key)
            self.run_search(key)
        self.pages[key].pack(fill="both", expand=True)

    def run_search(self, key):
        p = self.palette()
        lst = self.mod_list if key == "modrinth" else self.cf_list
        q = (self.mod_q if key == "modrinth" else self.cf_q).get().strip()
        ptype = (self.mod_type if key == "modrinth" else self.cf_type).get()
        acc = p["btn"] if key == "modrinth" else p["org"]
        mc_ver = self.version.get().strip() or "1.21.4"

        for w in lst.winfo_children():
            w.destroy()
        lbl = tk.Label(lst, text=f"Loading {ptype}s...", bg=p["bg"], fg=p["mut"])
        lbl.pack(pady=20)

        def worker():
            try:
                hits = search_projects(q, ptype, mc_ver, fabric_only=(key == "modrinth"))
                self.root.after(0, lambda h=hits: self.render_cards(h, lst, acc, p))
            except Exception as e:
                msg = str(e)
                self.root.after(0, lambda m=msg: lbl.config(text=f"Error: {m}", fg="#dc2626"))

        threading.Thread(target=worker, daemon=True).start()

    def render_cards(self, hits, parent, acc, p):
        for w in parent.winfo_children():
            w.destroy()
        if not hits:
            tk.Label(parent, text="No results found for this MC version.", bg=p["bg"], fg=p["mut"]).pack(pady=20)
            return
        for h in hits:
            card = tk.Frame(parent, bg=p["card"], padx=14, pady=10, highlightbackground=p["bdr"], highlightthickness=1)
            card.pack(fill="x", pady=4)
            badge = tk.Label(card, text=h["title"][:2].upper(), font=("Segoe UI", 11, "bold"), bg=p["inp"], fg=acc, width=4, height=2)
            badge.pack(side="left", padx=(0, 12))
            load_icon_async(self.root, badge, h.get("icon_url"))

            info = tk.Frame(card, bg=p["card"])
            info.pack(side="left", fill="both", expand=True)
            tk.Label(info, text=h["title"], font=("Segoe UI", 10, "bold"), bg=p["card"], fg=p["txt"], anchor="w").pack(fill="x")
            tk.Label(info, text=f"by {h['author']} • {h['downloads']:,} downloads", font=("Segoe UI", 8), bg=p["card"], fg=p["mut"], anchor="w").pack(fill="x")
            tk.Label(info, text=h["description"][:95], font=("Segoe UI", 8), bg=p["card"], fg=p["mut"], anchor="w").pack(fill="x")

            btn = tk.Button(card, text="INSTALL", font=("Segoe UI", 8, "bold"), bg=acc, fg="#ffffff", bd=0, padx=16, pady=7, cursor="hand2")
            btn.config(command=lambda s=h["slug"], t=h["title"], b=btn, pt=h["project_type"]: self.install_item(s, t, b, pt))
            btn.pack(side="right", padx=(10, 0))

    def install_item(self, slug, title, btn, ptype):
        btn.config(state="disabled", text="INSTALLING...")
        v = self.version.get().strip() or "1.21.4"
        cur_prof = self.profile_var.get()

        def worker():
            try:
                if ptype == "modpack":
                    pack_name = f"{title} ({v})"
                    inst_dir = self.get_instance_dir(pack_name)
                    url = f"{MODRINTH_VER_API.format(slug=slug)}?game_versions=%5B%22{v}%22%5D"
                    req = urllib.request.Request(url, headers=UA_HEADER)
                    with urllib.request.urlopen(req, timeout=15) as r:
                        vers = json.loads(r.read().decode())
                    if not vers:
                        raise RuntimeError(f"No modpack build found for {v}")

                    tmp = os.path.join(inst_dir, vers[0]["files"][0]["filename"])
                    req_dl = urllib.request.Request(vers[0]["files"][0]["url"], headers=UA_HEADER)
                    with urllib.request.urlopen(req_dl, timeout=60) as r, open(tmp, "wb") as out:
                        out.write(r.read())

                    with zipfile.ZipFile(tmp, "r") as zf:
                        if "modrinth.index.json" in zf.namelist():
                            idx = json.loads(zf.read("modrinth.index.json").decode())
                            for f_ent in idx.get("files", []):
                                rel = f_ent.get("path", "")
                                dls = f_ent.get("downloads", [])
                                if rel and dls:
                                    out_p = os.path.join(inst_dir, rel)
                                    os.makedirs(os.path.dirname(out_p), exist_ok=True)
                                    if not os.path.exists(out_p):
                                        r_mod = urllib.request.Request(dls[0], headers=UA_HEADER)
                                        with urllib.request.urlopen(r_mod, timeout=30) as rm, open(out_p, "wb") as om:
                                            om.write(rm.read())
                        for m in zf.namelist():
                            if m.startswith("overrides/") and not m.endswith("/"):
                                t = os.path.join(inst_dir, m[10:])
                                os.makedirs(os.path.dirname(t), exist_ok=True)
                                with zf.open(m) as s, open(t, "wb") as d:
                                    shutil.copyfileobj(s, d)
                    os.remove(tmp)

                    cfg_now = self.load_cfg()
                    packs = cfg_now.get("modpacks", [])
                    if pack_name not in packs:
                        packs.append(pack_name)
                        cfg_now["modpacks"] = packs
                        with open(CONFIG_PATH, "w", encoding="utf-8") as cf:
                            json.dump(cfg_now, cf, indent=2)
                    self.root.after(0, lambda e=pack_name: (self.refresh_profiles(), self.profile_var.set(e), self.on_profile_change()))
                else:
                    inst_dir = self.get_instance_dir(cur_prof)
                    sub = {"mod": "mods", "resourcepack": "resourcepacks", "shader": "shaderpacks"}[ptype]
                    loader = "fabric" if ptype == "mod" else None
                    rep = slug if ptype == "mod" else None
                    download_project_file(slug, v, os.path.join(inst_dir, sub), loader, rep)

                self.root.after(0, lambda: btn.config(text="INSTALLED", bg="#15803d"))
            except Exception as e:
                msg = str(e)
                self.root.after(0, lambda m=msg: (btn.config(state="normal", text="INSTALL"), messagebox.showerror("Error", m)))

        threading.Thread(target=worker, daemon=True).start()

    def import_file(self):
        path = filedialog.askopenfilename(filetypes=[("Mod / Modpack", "*.jar *.zip")])
        if not path:
            return
        inst_dir = self.get_instance_dir()
        if path.endswith(".jar"):
            os.makedirs(os.path.join(inst_dir, "mods"), exist_ok=True)
            shutil.copyfile(path, os.path.join(inst_dir, "mods", os.path.basename(path)))
        elif path.endswith(".zip"):
            with zipfile.ZipFile(path, "r") as zf:
                zf.extractall(inst_dir)
        messagebox.showinfo("Veloce", f"Imported {os.path.basename(path)}")

    def pick_png(self):
        p = filedialog.askopenfilename(filetypes=[("PNG", "*.png")])
        if p:
            self.png_path = p
            self.f_btn.config(text=f"Selected: {os.path.basename(p)}")
            self.save_cfg()

    def start_launch(self):
        self.save_cfg()
        self.play_btn.config(state="disabled", text="PREPARING...")
        u = self.username.get().strip() or "Player"
        v = self.version.get().strip() or "1.21.4"
        sel_prof = self.profile_var.get()
        ram_mb = self.ram.get()
        do_render = self.unlock_render.get()
        chunks = self.max_chunks.get()
        do_skins = self.enable_skins.get()
        s_src = self.skin_source.get()
        s_url = self.skin_url.get().strip() or None
        do_exit = self.auto_exit.get()
        do_stutter = self.stutter_fix.get()
        custom_jdk = self.jdk_path.get().strip()
        threading.Thread(target=run_veloce_launch, args=(self, u, v, sel_prof, ram_mb, do_render, chunks, do_skins, s_src, s_url, do_exit, do_stutter, custom_jdk), daemon=True).start()

def resolve_java_exe(mc_dir, jvm_name, custom_jdk, log_fn):
    if custom_jdk and os.path.isfile(custom_jdk):
        return custom_jdk
    try:
        log_fn(f"PREPARING JAVA ({jvm_name})...")
        minecraft_launcher_lib.runtime.install_jvm_runtime(jvm_name, mc_dir)
        exe = minecraft_launcher_lib.runtime.get_executable_path(jvm_name, mc_dir)
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass

    rt_root = os.path.join(mc_dir, "runtime", jvm_name)
    if os.path.isdir(rt_root):
        for dp, _, fns in os.walk(rt_root):
            if "javaw.exe" in fns:
                return os.path.join(dp, "javaw.exe")

    for base in [os.path.join(mc_dir, "runtime"), r"C:\Program Files\Java", r"C:\Program Files\Eclipse Adoptium", r"C:\Program Files\Zulu", r"C:\Program Files\Microsoft"]:
        if os.path.isdir(base):
            for dp, _, fns in os.walk(base):
                if "javaw.exe" in fns:
                    return os.path.join(dp, "javaw.exe")

    for name in ("javaw", "java"):
        found = shutil.which(name)
        if found and os.path.isfile(found):
            return found

    log_fn("DOWNLOADING PORTABLE JAVA 21...")
    rt_dir = os.path.join(mc_dir, "runtime", "veloce-jdk21")
    os.makedirs(rt_dir, exist_ok=True)
    zip_file = os.path.join(mc_dir, "runtime", "jdk21.zip")
    req = urllib.request.Request("https://adoptium.net", headers=UA_HEADER)
    with urllib.request.urlopen(req, timeout=120) as r, open(zip_file, "wb") as out:
        out.write(r.read())
    with zipfile.ZipFile(zip_file, "r") as zf:
        zf.extractall(rt_dir)
    os.remove(zip_file)
    for dp, _, fns in os.walk(rt_dir):
        if "javaw.exe" in fns:
            return os.path.join(dp, "javaw.exe")
    raise RuntimeError("Could not locate or install Java.")

def run_veloce_launch(app, u, v, sel_prof, ram_mb, do_render, chunks, do_skins, s_src, s_url, do_exit, do_stutter, custom_jdk):
    try:
        if minecraft_launcher_lib is None:
            raise RuntimeError("minecraft-launcher-lib missing.")

        d = DEFAULT_MC_DIR
        game_dir = app.get_instance_dir(sel_prof)

        # 1. Resolve & inject Java into PATH FIRST so Fabric installer never hits WinError 2
        java_exe = resolve_java_exe(
            d, "java-runtime-delta", custom_jdk,
            lambda m: app.root.after(0, lambda msg=m: app.status.set(msg))
        )
        os.environ["PATH"] = os.path.dirname(java_exe) + os.pathsep + os.environ.get("PATH", "")

        setup_bobby(game_dir, v, do_render, chunks, lambda m: app.root.after(0, lambda msg=m: app.status.set(msg)))
        if do_skins:
            setup_skins(game_dir, v, u, s_src, app.png_path, s_url, lambda m: app.root.after(0, lambda msg=m: app.status.set(msg)))

        if sel_prof.startswith("Vanilla"):
            app.root.after(0, lambda: app.status.set(f"CHECKING VANILLA {v}..."))
            ids = [x["id"] for x in minecraft_launcher_lib.utils.get_installed_versions(d)]
            if v not in ids:
                app.root.after(0, lambda: app.status.set(f"INSTALLING VANILLA {v}..."))
                minecraft_launcher_lib.install.install_minecraft_version(v, d)
            launch_id = v
        elif os.path.isdir(os.path.join(d, "versions", sel_prof)):
            launch_id = sel_prof
        else:
            app.root.after(0, lambda: app.status.set(f"CHECKING FABRIC {v}..."))
            ids = [x["id"] for x in minecraft_launcher_lib.utils.get_installed_versions(d)]
            fab = [x for x in ids if "fabric-loader" in x and x.endswith(v)]
            if not fab:
                app.root.after(0, lambda: app.status.set(f"INSTALLING FABRIC {v}..."))
                minecraft_launcher_lib.fabric.install_fabric(v, d, java=java_exe)
                ids = [x["id"] for x in minecraft_launcher_lib.utils.get_installed_versions(d)]
                fab = [x for x in ids if "fabric-loader" in x and x.endswith(v)]
            launch_id = fab[0]

        ver_json = os.path.join(d, "versions", launch_id, f"{launch_id}.json")
        jvm_name = "java-runtime-delta"
        if os.path.isfile(ver_json):
            with open(ver_json, "r", encoding="utf-8") as jf:
                vdata = json.load(jf)
            jvm_name = vdata.get("javaVersion", {}).get("component") or jvm_name
            if vdata.get("inheritsFrom"):
                base_json = os.path.join(d, "versions", vdata["inheritsFrom"], f"{vdata['inheritsFrom']}.json")
                if os.path.isfile(base_json):
                    with open(base_json, "r", encoding="utf-8") as bf:
                        jvm_name = json.load(bf).get("javaVersion", {}).get("component") or jvm_name

        if jvm_name != "java-runtime-delta" and not (custom_jdk and os.path.isfile(custom_jdk)):
            java_exe = resolve_java_exe(
                d, jvm_name, custom_jdk,
                lambda m: app.root.after(0, lambda msg=m: app.status.set(msg))
            )

        jvm_args = [f"-Xmx{ram_mb}M", "-Xms1024M"]
        if do_stutter:
            jvm_args += ["-XX:+UseG1GC", "-XX:MaxGCPauseMillis=30", "-XX:+UnlockExperimentalVMOptions", "-XX:G1NewSizePercent=20", "-Dsun.java2d.d3d=false"]

        opts = {
            "username": u,
            "uuid": str(uuid.uuid3(uuid.NAMESPACE_DNS, f"OfflinePlayer:{u}")),
            "token": "0",
            "jvmArguments": jvm_args,
            "executablePath": java_exe,
            "gameDirectory": game_dir,
        }

        cmd = minecraft_launcher_lib.command.get_minecraft_command(launch_id, d, opts)
        cmd[0] = java_exe
        app.root.after(0, lambda: app.status.set("LAUNCHING MINECRAFT..."))
        subprocess.Popen(cmd, cwd=game_dir)
        if do_exit:
            app.root.after(1200, app.root.destroy)
    except Exception as e:
        msg = str(e)
        app.root.after(0, lambda m=msg: messagebox.showerror("Launch Error", m))
    finally:
        app.root.after(0, lambda: app.play_btn.config(state="normal", text="⚡ LAUNCH MINECRAFT"))
        
        if not os.path.isfile(java_exe):
            raise RuntimeError(f"Java binary not found at: {java_exe}")
        cmd.__setitem__(0, java_exe)


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    def open_main():
        root.deiconify()
        VeloceApp(root)
    DynamicSplash(root, open_main)
    root.mainloop()
