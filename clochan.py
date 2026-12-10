#!/usr/bin/env python3
"""Clochan - one-command Basalt launcher + single-screen monitor (Textual TUI).

Combines everything the Basalt web dashboard spreads across tabs (overview,
experts, hardware, requests, history, totals) into ONE scrollable screen,
with btop-like area charts, switchable themes (key `t`), and total-memory readout.

Copy: uses the terminal's native selection (Textual mouse capture is left at its
default). No pause/hack is applied.

Usage:
  .venv/bin/python clochan.py            # monitor an already-running server
  .venv/bin/python clochan.py --launch   # start Basalt (detached) then monitor
  .venv/bin/python clochan.py --url http://host:port

Read-only: only GETs /metrics and /health. --launch spawns Basalt detached so it
outlives this UI; quitting the UI never kills Basalt.
"""
import argparse
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request

from rich.text import Text
from textual.app import App, ComposeResult
from textual.color import Color
from textual.containers import Horizontal, Vertical
from textual.widgets import Static, Button

# Arch (2026-12-10): clochan's own version, shown in the title bar next to BASALT's.
CLOCHAN_VERSION = "0.1.0"

# Color profile: truecolor terminals get the hex palette, plain ttys get 16-color names.
# Do NOT force COLORTERM here; detect it honestly so tty falls back to the 16-color profile.
# Arch (2026-12-10): dual colour profile.
# WHAT: TRUECOLOR + C() choose hex (guake) vs 16-color ANSI names (plain tty).
# WHY: Mike's tty degrades/merges hex colours; guake is truecolor.
# TRIED-REJECTED: forcing COLORTERM=truecolor (broke tty); single hex palette (tty mush).
TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")


def C(true, tty):
    return true if TRUECOLOR else tty


# ---- inlined parsers/formatters (moved from panel.py so clochan is a single file) ----
Z_EXP, Z_KV, Z_OTH, Z_FREE = "experts", "kv", "other", "free"
TIER_NAME = {0: "VRAM", 1: "peer/PCIe", 2: "CPU·RAM", 3: "SSD"}


def _get(url):
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _fetch_snapshot(url):
    base = url.rstrip("/")
    metrics = _get(base + "/metrics")
    try:
        health = _get(base + "/health")
    except Exception:
        health = {}
    return metrics, health


def _model_name(m, h):
    eng = m.get("engine") or {}
    if eng.get("model"):
        return eng["model"]
    ms = m.get("models") or []
    if ms:
        return ms[0].get("id", "?")
    return h.get("model", "?")


def _gpu_mem_zones(g):
    parts = g.get("vram_parts") or {}
    return g.get("mem_total") or 0, [
        (Z_EXP, parts.get("experts") or 0),
        (Z_KV, parts.get("kv") or 0),
        (Z_OTH, parts.get("other") or 0),
    ]


def _ram_zones(hw):
    parts = hw.get("ram_parts") or {}
    return hw.get("ram_total") or 0, [
        (Z_EXP, parts.get("experts") or 0),
        (Z_KV, parts.get("page_cache") or 0),
        (Z_OTH, parts.get("other") or 0),
    ]


def _fi(n):
    try:
        return f"{int(n):,}"
    except Exception:
        return "-"


def _gib(b):
    try:
        return f"{b / 2 ** 30:.1f}G"
    except Exception:
        return "-"


def _f1(n):
    try:
        return f"{float(n):.1f}"
    except Exception:
        return "-"


def _uptime_str(m):
    t = (m.get("totals") or {}).get("since")
    if not t:
        return "-"
    sec = time.time() - t
    d, rem = divmod(int(sec), 86400)
    h, rem = divmod(rem, 3600)
    mn, _ = divmod(rem, 60)
    return (f"{d}d " if d else "") + f"{h}h {mn}m"


def _expert_map(m):
    em = m.get("experts_map") or {}
    return em.get("tier") or [], em.get("routed") or []

URL_DEFAULT = "http://127.0.0.1:8080"
BASALT_BIN = "/data/basalt/bin/basalt"
BASALT_CONFIG = "/data/LLM/models/Basalt/basalt_config.json"
LAUNCH_LOG = os.path.expanduser("~/projects/clochan/basalt_launch.log")

# first-run settings: paths are collected once by the wizard, then read from this file
CONFIG_DIR = os.path.expanduser("~/.config/clochan")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

# Arch (2026-12-10): usage accounting - tokens used while clochan runs.
# WHAT: SQLite store of /metrics totals deltas; [u] panel shows today/session/recent days.
# WHY: basalt Totals are since-engine-start, not per-day/session; Mike wants clochan-usage.
USAGE_FIELDS = ("requests", "prompt", "reused", "written", "prompt_ms", "decode_ms")


def _usage_db():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    con = sqlite3.connect(os.path.join(CONFIG_DIR, "usage.db"))
    con.execute("CREATE TABLE IF NOT EXISTS usage("
                "ts REAL, day TEXT, requests INTEGER, prompt INTEGER, reused INTEGER,"
                "written INTEGER, prompt_ms REAL, decode_ms REAL)")
    con.commit()
    return con


def _usage_write(delta):
    if not delta:
        return
    con = _usage_db()
    con.execute("INSERT INTO usage(ts,day,requests,prompt,reused,written,prompt_ms,decode_ms)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (time.time(), time.strftime("%Y-%m-%d"),
                 delta.get("requests", 0), delta.get("prompt", 0), delta.get("reused", 0),
                 delta.get("written", 0), delta.get("prompt_ms", 0), delta.get("decode_ms", 0)))
    con.commit()
    con.close()
CFG = {"basalt_bin": BASALT_BIN, "basalt_config": BASALT_CONFIG, "url": URL_DEFAULT}

# ---- theme (mutable globals so poll() re-renders with the active palette) ----
THEMES = [
    {"name": "tokyo",   "bg": "#1a1b26", "border": "#414868", "fg": "#c0caf5", "dim": "#565f89", "acc": "#7aa2f7"},
    {"name": "nord",    "bg": "#2e3440", "border": "#4c566a", "fg": "#d8dee9", "dim": "#616e88", "acc": "#88c0d0"},
    {"name": "dracula", "bg": "#282a36", "border": "#44475a", "fg": "#f8f8f2", "dim": "#6272a4", "acc": "#bd93f9"},
    {"name": "gruvbox", "bg": "#282828", "border": "#504945", "fg": "#ebdbb2", "dim": "#928374", "acc": "#83a598"},
    {"name": "monokai", "bg": "#272822", "border": "#49483e", "fg": "#f8f8f2", "dim": "#75715e", "acc": "#a6e22e"},
    # high-contrast / bright set
    {"name": "contrast", "bg": "#000000", "border": "#ffffff", "fg": "#ffffff", "dim": "#9e9e9e", "acc": "#00e5ff"},
    {"name": "light",    "bg": "#ffffff", "border": "#000000", "fg": "#000000", "dim": "#616161", "acc": "#0000cc"},
    {"name": "neon",     "bg": "#0d0221", "border": "#ff2a6d", "fg": "#05d9e8", "dim": "#8a7fb0", "acc": "#d1f7ff"},
]
THEME_I = 0
FG = THEMES[0]["fg"]
DIM = "#9aa5ce"  # lighter gray for labels (readability); theme dim was too dark
ACC = THEMES[0]["acc"]

TIER_COL = {0: C("#9ece6a", "green"), 1: C("#7aa2f7", "blue"),
            2: C("#565f89", "dim white"), 3: C("#f7768e", "red")}  # CPU·RAM is the biggest tier: keep it dim gray, not bright
COL = {Z_EXP: C("#9ece6a", "green"), Z_KV: C("#7aa2f7", "blue"),
       Z_OTH: C("#e0af68", "yellow"), Z_FREE: C("#565f89", "white")}
SPARK = "▁▂▃▄▅▇█"


def apply_theme(app):
    global FG, DIM, ACC
    th = THEMES[THEME_I]
    FG, ACC = th["fg"], th["acc"]
    DIM = "#9aa5ce"  # keep labels light for readability across themes
    try:
        app.screen.styles.background = Color.parse(th["bg"])
        for w in getattr(app, "panels", []):
            w.styles.border = ("round", Color.parse(th["border"]))
    except Exception:
        pass
    if hasattr(app, "_update_foot"):
        app._update_foot()
    return th["name"]


def http_json(url, timeout=1.5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def health(url):
    try:
        import json
        return json.loads(http_json(url.rstrip("/") + "/health"))
    except Exception:
        return {}


def server_up(url):
    return bool(health(url).get("loaded"))


# Arch (2026-12-10): first-run setup.
# WHAT: basalt paths/url saved to ~/.config/clochan/config.json; wizard prompts only when keys missing.
# WHY: Mike wants one-time setup, then plain reads from the config file.
def load_config():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except Exception:
        return {}


def save_config():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(CFG, f, indent=2)


def first_run_wizard():
    print("=== clochan first-run setup ===")
    print("paths are saved to %s and reused on later launches" % CONFIG_PATH)
    for key, prompt in (("basalt_bin", "basalt binary"),
                        ("basalt_config", "basalt config"),
                        ("url", "basalt url")):
        val = input(f"{prompt} [{CFG[key]}]: ").strip()
        if val:
            CFG[key] = val
    save_config()


def launch_basalt():
    if server_up(CFG["url"]):
        return None
    log = open(LAUNCH_LOG, "ab")
    return subprocess.Popen([CFG["basalt_bin"], "serve", "--config", CFG["basalt_config"]],
                            stdout=log, stderr=log, start_new_session=True)


# Arch (2026-12-10): adopt an externally-started basalt.
# WHAT: _port_pid finds the listener on the metrics port (ss, fallback lsof); _pid_alive checks liveness.
# WHY: the exit prompt must also cover a basalt clochan did not spawn.
# TRIED-REJECTED: reading pid from /metrics (not exposed there).
def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _port_pid(port=8080):
    """PID of the process listening on `port` (ss, fallback lsof). None if not found."""
    try:
        out = subprocess.run(["ss", "-ltnp"], capture_output=True, text=True, timeout=2).stdout
        for line in out.splitlines():
            if f":{port} " in line or line.rstrip().endswith(f":{port}"):
                m = re.search(r"pid=(\d+)", line)
                if m:
                    return int(m.group(1))
    except Exception:
        pass
    try:
        out = subprocess.run(["lsof", "-ti", f":{port}"], capture_output=True,
                             text=True, timeout=2).stdout.strip()
        if out:
            return int(out.split()[0])
    except Exception:
        pass
    return None


def wait_ready(url, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if server_up(url):
            return True
        time.sleep(1.0)
    return False


def short_name(n):
    return (n or "gpu").replace("NVIDIA GeForce ", "").replace("NVIDIA ", "")


def _spark(vals, width):
    vals = [v for v in vals if isinstance(v, (int, float))]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    return "".join(SPARK[int((v - lo) / rng * (len(SPARK) - 1))] for v in vals[-width:])


def _dark(hexcol, f=0.55):
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i+2], 16) for i in (0, 2, 4))
    return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"


def area_chart(vals, width, height, color):
    """btop-like area chart as a rich Text."""
    vals = [v for v in vals if isinstance(v, (int, float))][-width:]
    t = Text()
    if not vals:
        return t
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    grid = [[" "] * width for _ in range(height)]
    for x, v in enumerate(vals):
        h = int((v - lo) / rng * (height - 1)) + 1
        for y in range(h):
            grid[height - 1 - y][x] = "█"
    for y, row in enumerate(grid):
        if y:
            t.append("\n")
        t.append("".join(row), style=color)
    return t


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i+2], 16) for i in (0, 2, 4))


def _lerp(a, b, t):
    ra, ga, ba = _hex(a); rb, gb, bb = _hex(b)
    return f"#{int(ra+(rb-ra)*t):02x}{int(ga+(gb-ga)*t):02x}{int(ba+(bb-ba)*t):02x}"


# single-hue light->dark gradient (no traffic-light hues)
def _shade(base, t):
    t = max(0.0, min(1.0, t))
    light = _lerp(base, "#c0caf5", 0.55)
    dark = _lerp(base, "#16161e", 0.55)
    return _lerp(light, dark, t)


def mem_line(label, total, zones, used, width=30, base="#7aa2f7"):
    t = Text()
    # pad label so every bar starts at the same column (labels differ in length)
    t.append(f"{label:<12}  ", style=f"bold {FG}")
    used_cells = int(round((used / total) * width)) if total else 0
    for x in range(width):
        if x < used_cells:
            # Arch (2026-12-10): flip gradient to match ctx_line (dark left -> light right),
            # so a low-usage bar reads dark and a high one brightens. Was light->dark.
            tt = 1 - (x / used_cells) if used_cells else 0
            t.append("█", style=_shade(base, tt) if TRUECOLOR else base)
        else:
            t.append("░", style=DIM)
    t.append(f" {_gib(used)}", style=f"bold {FG}")
    t.append(" / ", style=DIM)
    t.append(f"{_gib(total)}  ", style=DIM)
    pct = min(100, int(used / total * 100)) if total else 0
    t.append(f"{pct}%", style=f"bold {C('#bb9af7', 'magenta')}")
    return t


# Arch (2026-12-10): context gradient bar (VRAM-style).
# WHAT: fill = usage%; gradient runs dark(left) -> light(right) so a small context reads dark
#   and a large one brightens. WHY: Mike wants context as a gradient, "the less the darker".
# TRIED-REJECTED: plain text line (magnitude not visible at a glance).
def ctx_line(ptok, maxtok, width=20, base=None):
    base = base or C("#9ece6a", "green")
    t = Text()
    t.append("context  ", style=f"bold {FG}")
    frac = (ptok / maxtok) if maxtok else 0.0
    used = int(round(frac * width))
    for x in range(width):
        if x < used:
            tt = 1 - (x / used) if used else 0  # left dark -> right light
            t.append("█", style=_shade(base, tt) if TRUECOLOR else base)
        else:
            t.append("░", style=DIM)
    t.append(f" {ptok/1000:.1f}K / {maxtok/1000:.0f}K", style=DIM)
    t.append(f" · {int(frac*100)}%\n", style=f"bold {C('#bb9af7','magenta')}")
    return t


TIER_GLYPH = {0: "■", 1: "■", 2: "■", 3: "■"}  # filled square; colour encodes tier (legend)


def expert_map_text(m, cols=64):
    tiers, _ = _expert_map(m)
    t = Text()
    for i, tier in enumerate(tiers):
        if i and i % cols == 0:
            t.append("\n")
        t.append(TIER_GLYPH.get(tier, "●"), style=TIER_COL.get(tier, "#ffffff"))
    return t


class Clochan(App):
    CSS = """
    Screen { background: #1a1b26; }
    .panel { border: round #414868; border-title-color: #7aa2f7;
             border-title-style: bold; padding: 0 1; margin: 0 1 1 1;
             height: auto; width: 100%; }
    .col { width: 1fr; height: auto; }
    #body { width: 100%; }
    #head { background: #16161e; color: #c0caf5; padding: 0 2; height: 3; }
    #foot { background: #16161e; color: #c0caf5; padding: 0 2; height: 1; }
    Static { height: auto; }
    #dialog { display: none; position: absolute; width: 100%; height: 100%;
              align: center middle; }
    #dialog.on { display: block; }
    #dialog-box { width: 62; height: auto; border: round #7aa2f7;
                  background: #1a1b26; padding: 1 2; }
    #dialog-btns { height: auto; width: 100%; align: center middle; margin-top: 1; }
    #usage { display: none; position: absolute; width: 100%; height: 100%;
             align: center middle; }
    #usage.on { display: block; }
    #usage-box { width: 80; height: auto; max-height: 92%; border: round #7aa2f7;
                 background: #1a1b26; padding: 1 2; }
    """
    BINDINGS = [("q", "quit", "Quit"), ("t", "theme", "Theme"),
                ("l", "launch", "Launch basalt"), ("k", "stop", "Stop basalt"),
                ("left", "nav_left", ""), ("right", "nav_right", ""),
                ("u", "usage", "Usage"), ("escape", "dismiss_usage", "")]

    def __init__(self, url, **kw):
        super().__init__(**kw)
        self.url = url
        self.proc = None  # basalt process we spawned (so we may stop it on exit)
        self.ext_pid = None  # pid of an already-running basalt, detected at mount
        self.basalt_ver = None  # engine.version from /metrics, shown in the title
        self._ready_notified = False  # fire "basalt ready" notify once on load complete
        # Arch (2026-12-10): usage accounting state.
        self._cur_totals = None       # latest totals snapshot (set in poll)
        self._last_totals = None      # baseline for deltas; first totals on start
        self._app_start = time.time()  # session start, for "since clochan launched"

    def _title_text(self):
        # Arch (2026-12-10): clochan version next to the basalt version so Mike can tell builds apart.
        v = getattr(self, "basalt_ver", None)
        base = f"BASALT  v{v}" if v else "BASALT"
        return f"clochan v{CLOCHAN_VERSION}  ·  {base}"

    # Arch (2026-12-10): custom footer bar.
    # WHAT: bottom line "[q] Quit  [t] Theme (name)  [l] Launch  [k] Stop"; theme name lives here.
    # WHY: Textual Footer stripped the [t]/[q] brackets as markup; Mike wanted theme moved down.
    def _update_foot(self):
        t = Text()
        t.append("[q] Quit   [t] Theme (", style=DIM)
        t.append(THEMES[THEME_I]["name"], style=ACC)
        t.append(")   [l] Launch   [k] Stop basalt   [u] Usage", style=DIM)
        try:
            self.query_one("#foot").update(t)
        except Exception:
            pass

    def compose(self) -> ComposeResult:
        try:
            w0 = os.get_terminal_size().columns
        except Exception:
            w0 = 80
        self.two = w0 >= 110

        def panel(pid, title):
            w = Static("", id=pid, classes="panel")
            w.border_title = title
            return w

        with Horizontal(id="head"):
            yield Static(self._title_text(), id="title")
        if self.two:
            with Horizontal(id="body"):
                with Vertical(classes="col"):
                    yield panel("p-over", "OVERVIEW")
                    yield panel("p-slot", "SLOT")
                    yield panel("p-mem", "MEMORY")
                    yield panel("p-gpu", "HARDWARE")
                    yield panel("p-req", "REQUESTS")
                with Vertical(classes="col"):
                    yield panel("p-exp", "EXPERTS")
                    yield panel("p-map", "EXPERT MAP")
                    yield panel("p-ram", "RAM")
                    yield panel("p-hist", "GRAPHS")
                    yield panel("p-tot", "TOTALS")
        else:
            with Vertical(id="body"):
                yield panel("p-over", "OVERVIEW")
                yield panel("p-slot", "SLOT")
                yield panel("p-mem", "MEMORY")
                yield panel("p-exp", "EXPERTS")
                yield panel("p-gpu", "HARDWARE")
                yield panel("p-ram", "RAM")
                yield panel("p-req", "REQUESTS")
                yield panel("p-map", "EXPERT MAP")
                yield panel("p-hist", "GRAPHS")
                yield panel("p-tot", "TOTALS")
        with Vertical(id="dialog"):
            with Vertical(id="dialog-box"):
                yield Static("", id="dialog-msg")
                with Horizontal(id="dialog-btns"):
                    yield Button("leave running", id="leave", variant="primary")
                    yield Button("stop basalt", id="stop", variant="error")
        # Arch (2026-12-10): Usage overlay panel, toggled by [u], closed by Esc.
        with Vertical(id="usage"):
            with Vertical(id="usage-box"):
                yield Static("", id="usage-body")
        yield Static("", id="foot")

    def on_mount(self):
        ids = {"OVERVIEW": "#p-over", "MEMORY": "#p-mem", "HARDWARE": "#p-gpu",
               "REQUESTS": "#p-req", "EXPERTS": "#p-exp", "EXPERT MAP": "#p-map",
               "RAM": "#p-ram", "GRAPHS": "#p-hist", "TOTALS": "#p-tot",
               "SLOT": "#p-slot"}
        self.p = {k: self.query_one(v) for k, v in ids.items()}
        self.panels = list(self.p.values())
        self._update_foot()
        # Arch (2026-12-10): adopt external basalt pid at mount so the exit prompt covers it.
        if self.proc is None and server_up(self.url):
            self.ext_pid = _port_pid()
        self.set_interval(1.0, self.poll)
        self.set_interval(15.0, self._flush_usage)  # Arch: persist usage deltas periodically
        self.poll()

    def action_launch(self):
        if server_up(self.url):
            self.notify("basalt already running")
            return
        p = launch_basalt()
        if p is None:
            self.notify("basalt already running")
        else:
            self.proc = p
            self.notify(f"launched basalt pid={p.pid}")

    # Arch (2026-12-10): which pid is ours to stop.
    # WHAT: prefer the spawned proc, else the adopted external pid.
    # WHY: [k] and the exit dialog must stop whichever basalt clochan owns.
    def _owned_pid(self):
        if self.proc is not None and self.proc.poll() is None:
            return self.proc.pid
        if self.ext_pid and _pid_alive(self.ext_pid):
            return self.ext_pid
        return None

    def _stop_proc(self):
        pid = self._owned_pid()
        if pid is None:
            return False
        if self.proc is not None and self.proc.pid == pid:
            try:
                self.proc.terminate()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
            return True
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
        for _ in range(50):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
        self.ext_pid = None
        return True

    def action_stop(self):
        if self._stop_proc():
            self.notify("basalt stopped")
        else:
            self.notify("no basalt to stop")

    # Arch (2026-12-10): overlay exit dialog (replaces ModalScreen).
    # WHAT: on [q], if a basalt is ours show an in-screen overlay asking leave/stop; arrows move focus.
    # WHY: Mike rejected the full-page ModalScreen; wants a popup over the main page.
    # TRIED-REJECTED: ModalScreen (stretched to whole page).
    def action_quit(self):
        # overlay dialog (on the main screen) if a basalt is ours to stop
        pid = self._owned_pid()
        if pid is not None:
            self.query_one("#dialog-msg").update(
                f"basalt is running (pid {pid}).\nLeave it in background, or stop it now?")
            self.query_one("#dialog").add_class("on")
            self.query_one("#leave").focus()
        else:
            self._flush_usage()
            self.exit()

    def action_nav_left(self):
        if "on" in (self.query_one("#dialog").classes or []):
            self._focus_dialog_btn(-1)

    def action_nav_right(self):
        if "on" in (self.query_one("#dialog").classes or []):
            self._focus_dialog_btn(1)

    def _focus_dialog_btn(self, step):
        btns = [self.query_one("#leave"), self.query_one("#stop")]
        cur = self.focused
        i = btns.index(cur) if cur in btns else 0
        btns[(i + step) % len(btns)].focus()

    def on_button_pressed(self, ev):
        if ev.button.id == "leave":
            self.query_one("#dialog").remove_class("on")
            self._flush_usage()
            self.exit()
        elif ev.button.id == "stop":
            self._stop_proc()
            self.query_one("#dialog").remove_class("on")
            self._flush_usage()
            self.exit()

    def action_theme(self):
        global THEME_I
        THEME_I = (THEME_I + 1) % len(THEMES)
        apply_theme(self)
        self.query_one("#title").update(self._title_text())
        self.poll()

    def _set(self, title, content):
        w = self.p.get(title)
        if w is not None:
            w.update(content)

    # Arch (2026-12-10): usage accounting - delta flush, [u] panel, aggregates.
    def _flush_usage(self):
        cur, last = self._cur_totals, self._last_totals
        if not cur or last is None:
            return
        delta = {}
        for f in USAGE_FIELDS:
            try:
                d = max(0.0, float(cur.get(f, 0)) - float(last.get(f, 0)))
            except (TypeError, ValueError):
                d = 0.0
            if d:
                delta[f] = d
        if delta:
            try:
                _usage_write(delta)
            except Exception:
                pass
        self._last_totals = dict(cur)

    def action_usage(self):
        u = self.query_one("#usage")
        if "on" in (u.classes or []):
            u.remove_class("on")
        else:
            self._refresh_usage()
            u.add_class("on")

    def action_dismiss_usage(self):
        u = self.query_one("#usage")
        if "on" in (u.classes or []):
            u.remove_class("on")

    def _refresh_usage(self):
        t = Text()
        try:
            con = _usage_db()
        except Exception as e:
            self.query_one("#usage-body").update(f"usage db error: {e}")
            return
        today = time.strftime("%Y-%m-%d")
        agg = ("SELECT COALESCE(SUM(requests),0),COALESCE(SUM(prompt),0),COALESCE(SUM(reused),0),"
               "COALESCE(SUM(written),0),COALESCE(SUM(prompt_ms),0),COALESCE(SUM(decode_ms),0) ")
        sess_row = con.execute(agg + "FROM usage WHERE ts>=?", (self._app_start,)).fetchone()
        day_row = con.execute(agg + "FROM usage WHERE day=?", (today,)).fetchone()
        t.append("USAGE  (tokens used while clochan runs)\n\n", style=f"bold {ACC}")
        t.append(f"today {today}\n", style=FG)
        self._usage_line(t, day_row)
        t.append(f"\nsession (since {time.strftime('%H:%M', time.localtime(self._app_start))})\n",
                 style=FG)
        self._usage_line(t, sess_row)
        t.append("\nrecent days\n", style=FG)
        try:
            rows = con.execute("SELECT day,SUM(requests),SUM(prompt),SUM(written) FROM usage"
                               " GROUP BY day ORDER BY day DESC LIMIT 7").fetchall()
            for day, rq, pr, wr in rows:
                t.append(f"  {day}  ", style=DIM)
                t.append(f"prompt {pr/1e6:6.2f}M   out {wr/1e3:7.1f}K   req {rq}\n", style=FG)
        except Exception:
            pass
        con.close()
        t.append("\n[esc] close   [u] toggle", style=DIM)
        try:
            self.query_one("#usage-body").update(t)
        except Exception:
            pass

    @staticmethod
    def _usage_line(t, row):
        rq, pr, reused, wr, pms, dms = row
        t.append(f"req {rq}   ", style=FG)
        t.append(f"prompt {pr/1e6:.2f}M   ", style=FG)
        t.append(f"out {wr/1e3:.1f}K   ", style=FG)
        t.append(f"cache {reused/1e6:.2f}M\n", style=DIM)
        t.append(f"read {pms/3.6e6:.2f}h   gen {dms/3.6e6:.2f}h   ", style=DIM)
        # Arch (2026-12-10): average speeds, same formulas as basalt web Totals:
        #   read = (prompt - reused) / prompt_ms,   gen = written / decode_ms.
        rs = (pr - reused) * 1000.0 / pms if pms > 0 else 0.0
        gs = wr * 1000.0 / dms if dms > 0 else 0.0
        t.append(f"read {rs:,.0f} tok/s   gen {gs:,.1f} tok/s\n", style=FG)

    def poll(self):
        try:
            m, h = _fetch_snapshot(self.url)
        except Exception as e:
            self._set("OVERVIEW", f"unreachable: {e}")
            return
        live = m.get("live") or {}
        hw = m.get("hardware") or {}
        eng = m.get("engine") or {}
        # Arch (2026-12-10): refresh the title with the basalt version when it changes.
        ver = eng.get("version")
        if ver is not None and str(ver) != str(self.basalt_ver):
            self.basalt_ver = ver
            try:
                self.query_one("#title").update(self._title_text())
            except Exception:
                pass
        tot = m.get("totals") or {}
        # Arch (2026-12-10): snapshot totals for usage deltas; first snapshot is the baseline.
        self._cur_totals = tot
        if self._last_totals is None:
            self._last_totals = dict(tot)
        reqs = m.get("requests") or []
        # Arch (2026-12-10): load badge. WHAT: LOADING… until startup.state=="ready" and no warm
        # state, then READY + one-time notify. WHY: Mike couldn't tell when expert loading ended.
        st0 = str(live.get("state", "-")).lower()
        su = (m.get("startup") or {}).get("state")
        busy = st0 in ("reading", "loading", "warmup") or (su is not None and su != "ready")
        if not busy and su == "ready" and not self._ready_notified:
            self._ready_notified = True
            self.notify("basalt ready")
        # Arch (2026-12-10): identify GPUs by index (matches the basalt config) and sort by it.
        # WHAT: name lookup keyed by gpu.index; live gpus sorted ascending by index. WHY: the live
        #   array order is not by index and both cards share a model, so the index is the only
        #   reliable way to tell them apart and map a panel row to a config device.
        name_by_index = {g.get("index"): (g.get("name") or "gpu")
                         for g in ((m.get("hardware_static") or {}).get("gpus") or [])}
        gpus = sorted(enumerate(hw.get("gpus") or []),
                      key=lambda t: (t[1].get("index")
                                     if t[1].get("index") is not None else float("inf")))

        W = self.screen.size.width or 80
        two = W >= 110
        colw = (W // 2 - 6) if two else (W - 6)
        bar_w = max(8, colw - 34)
        map_cols = max(20, colw - 2)
        chart_w = max(20, colw - 12)

        # ---- OVERVIEW ----
        last = reqs[0] if reqs else {}
        dec = last.get("decode_tok_s")
        pre = live.get("prefill_tok_s_mean")
        if pre is None:
            pre = (m.get("best") or {}).get("prefill", {}).get("tok_s")
        load = live.get("load")
        load_s = "-" if load is None else load
        cached = (tot.get("reused") or 0) / (tot.get("prompt") or 1) * 100
        ov = Text()
        ov.append(f"{'LOADING…' if busy else 'READY'}\n",
                  style=f"bold {C('#e0af68','yellow') if busy else C('#9ece6a','green')}")
        ov.append("DECODE  ", style=DIM)
        ov.append(f"{_f1(dec) if dec is not None else '-'}", style=f"bold {C('#9ece6a', 'green')}")
        ov.append(" tok/s   ", style=DIM)
        ov.append("PREFILL ", style=DIM)
        ov.append(f"{_f1(pre) if pre is not None else '-'}", style=f"bold {C('#7aa2f7', 'blue')}")
        ov.append(" tok/s\n", style=DIM)
        sl = live.get("slots") or {}
        slots_s = f"{sl.get('active','-')}/{sl.get('total','-')}" if isinstance(sl, dict) else str(sl)
        st = str(live.get("state", "-")).lower()
        if "prefill" in st:
            st_col = C("#7aa2f7", "blue")
        elif "decode" in st or "generat" in st:
            st_col = C("#9ece6a", "green")
        elif "error" in st:
            st_col = C("#f7768e", "red")
        elif "reading" in st:
            st_col = C("#ff9e64", "yellow")
        elif "loading" in st:
            st_col = C("#e0af68", "magenta")
        elif "warmup" in st:
            st_col = C("#bb9af7", "cyan")
        elif "ready" in st:
            st_col = C("#7dcfff", "white")
        else:
            st_col = C("#ffffff", "white")  # idle / unknown
        ov.append("state ", style=DIM)
        ov.append(st, style=f"bold {st_col}")
        ov.append(f"  queued {live.get('queued','-')}  slots {slots_s}  load {load_s}\n", style=FG)
        ov.append(f"cached {cached:.0f}%  best decode "
                  f"{_f1((m.get('best') or {}).get('decode', {}).get('tok_s'))} tok/s", style=DIM)
        # (context + drafting moved to the SLOT panel, mirrors web "Slots" tab)
        self._set("OVERVIEW", ov)

        # ---- MEMORY (with totals) ----
        mem = Text()
        vram_total = sum((g.get("mem_total") or 0) for _, g in gpus)
        mem.append(f"total: VRAM {_gib(vram_total)}  RAM {_gib(hw.get('ram_total') or 0)}\n",
                   style=DIM)
        for i, g in gpus:
            idx = g.get("index")
            total, zones = _gpu_mem_zones(g)
            # Arch (2026-12-10): label by GPU index so the bar maps to a config device.
            label = f"GPU{idx}" if idx is not None else short_name(g.get("name") or "gpu")
            mem.append_text(mem_line(label, total, zones, g.get("mem_used") or 0, width=bar_w,
                                     base=C("#9ece6a", "green")))
            mem.append("\n")
        rtotal, rzones = _ram_zones(hw)
        mem.append_text(mem_line("SYSTEM RAM", rtotal, rzones, hw.get("ram_used") or 0,
                                 width=bar_w, base=C("#7aa2f7", "blue")))
        self._set("MEMORY", mem)

        # ---- HARDWARE ----
        gp = Text()
        for _idx, (i, g) in enumerate(gpus):
            if _idx:  # dim divider between GPU blocks (no extra blank line)
                gp.append("─" * 46 + "\n", style=DIM)
            gidx = g.get("index")
            nm = short_name(name_by_index.get(gidx, g.get("name") or "gpu"))
            # Arch (2026-12-10): prefix the GPU index so the block maps to a config device.
            tag = f"GPU{gidx}  " if gidx is not None else ""
            parts = g.get("vram_parts") or {}
            gp.append(f"{tag}{nm}  ", style=f"bold {FG}")
            gp.append(f"load {g.get('util','-')}%  ", style=FG)
            pw, pl = g.get("power"), g.get("power_limit")
            gp.append(f"{round(pw,1) if isinstance(pw,(int,float)) else pw}/"
                      f"{round(pl,1) if isinstance(pl,(int,float)) else pl}W  ", style=DIM)
            gp.append(f"{g.get('temp','-')}°C\n", style="#e0af68")
            rx, tx = g.get("pcie_rx_mb"), g.get("pcie_tx_mb")
            # Arch (2026-12-10): show PCIe link width+gen (e.g. "x8 Gen4") beside the traffic.
            # WHAT: pcie_width / pcie_gen from /metrics. WHY: Mike wants the bus in HARDWARE.
            #   (temp and rx/tx traffic were already rendered; this adds the link itself.)
            w, gen = g.get("pcie_width"), g.get("pcie_gen")
            link = f"x{w} Gen{gen}" if w is not None else "-"
            gp.append(f"  gfx {g.get('sm_clock','-')}MHz  mem {g.get('mem_clock','-')}MHz  "
                      f"pcie {link}  "
                      f"rx {round(rx,1) if isinstance(rx,(int,float)) else rx} "
                      f"tx {round(tx,1) if isinstance(tx,(int,float)) else tx}MB\n", style=DIM)
            gp.append(f"  vram {_gib(g.get('mem_used') or 0)}/{_gib(g.get('mem_total') or 0)}  "
                      f"exp {parts.get('experts',0)/2**20:.0f}M kv {parts.get('kv',0)/2**20:.0f}M "
                      f"oth {parts.get('other',0)/2**20:.0f}M\n", style=FG)
        self._set("HARDWARE", gp)

        # ---- EXPERTS (last request's lookup split, same source as web legend) ----
        last = reqs[0] if reqs else {}
        hit = last.get("hit_rate")
        peer = last.get("pcie_share") or 0
        ssd = last.get("ssd_share") or 0
        spill = eng.get("spill") or {}
        ex = Text()
        # Arch (2026-12-10): keep the spill line on its own row when there is no request yet.
        if hit is None:
            ex.append("no request yet\n", style=DIM)
        else:
            vram = hit * (1 - peer)
            cpu = max(0.0, (1 - hit) * (1 - peer) - ssd)
            ent = [(0, "VRAM", vram), (1, "peer/PCIe", peer),
                   (2, "CPU·RAM", cpu), (3, "SSD", ssd)]

            def cell(t, nm, val):
                return [("■ ", TIER_COL[t]), (f"{nm:<10}", FG),
                        (f"{val*100:5.1f}%", FG)]
            # two columns: (VRAM, peer) then (CPU·RAM, SSD)
            for a, b in ((ent[0], ent[1]), (ent[2], ent[3])):
                for part, col in cell(*a):
                    ex.append(part, style=col)
                ex.append("    ", style=DIM)
                for part, col in cell(*b):
                    ex.append(part, style=col)
                ex.append("\n", style="")
        freeram = max(0, (hw.get("ram_total") or 0) - (hw.get("ram_used") or 0))
        if spill:
            ex.append(f"{spill.get('experts')} experts on SSD "
                      f"({_gib(spill.get('bytes'))}) · free {_gib(freeram)} RAM", style=DIM)
        self._set("EXPERTS", ex)

        # ---- MAP ----
        self._set("EXPERT MAP", expert_map_text(m, cols=map_cols))

        # ---- RAM ----
        rp = hw.get("ram_parts") or {}
        ram = Text()
        ram.append(f"used {_gib(hw.get('ram_used') or 0)} / {_gib(hw.get('ram_total') or 0)}\n", style=FG)
        for k in ("experts", "page_cache", "other"):
            if k in rp:
                ram.append(f"  {k:<11} {rp[k]/2**30:6.1f}G\n", style=DIM)
        self._set("RAM", ram)

        # ---- REQUESTS ----
        rq = Text()
        rq.append(f"{'id':<8}{'slot':<5}{'prompt':>9}{'out':>6}{'dec':>7}{'dur':>6}{'hit':>6}\n", style=DIM)
        for r in reqs[:8]:
            rq.append(f"{str(r.get('id','')):<8}{str(r.get('slot','')):<5}"
                      f"{_fi(r.get('prompt_tokens')):>9}{_fi(r.get('output_tokens')):>6}"
                      f"{_f1(r.get('decode_tok_s')):>7}{_f1(r.get('duration_s')):>6}"
                      f"{(r.get('hit_rate') or 0)*100:>5.0f}%\n", style=FG)
        self._set("REQUESTS", rq)

        # ---- GRAPHS (btop-like area charts) ----
        hist = m.get("history") or {}
        gh = hist.get("gpus") or []
        g0 = gh[0] if gh and isinstance(gh[0], (list, tuple)) else []
        gr = Text()
        gr.append("decode tok/s\n", style=DIM)
        gr.append_text(area_chart(hist.get("tok_s") or [], chart_w, 6, "#9ece6a"))
        gr.append("\ngpu0 util %\n", style=DIM)
        gr.append_text(area_chart(g0, chart_w, 6, "#7aa2f7"))
        self._set("GRAPHS", gr)

        # ---- TOTALS ----
        tl = (f"requests {_fi(tot.get('requests'))}  prompt {_fi(tot.get('prompt'))}  "
              f"reused {_fi(tot.get('reused'))}\n"
              f"uptime   {_uptime_str(m)}  v{eng.get('version','-')}\n"
              f"model    {_model_name(m, h)}")
        self._set("TOTALS", tl)

        # ---- SLOT (current request, mirrors web "Slots" tab) ----
        cur = reqs[0] if reqs else {}
        sl = Text()
        dec = cur.get("decode_tok_s")
        sl.append("CURRENT  ", style=DIM)
        sl.append(f"{_f1(dec) if dec is not None else '-'} tok/s", style=f"bold {C('#9ece6a','green')}")
        sl.append(f"   ttft {_f1(cur.get('ttft_s'))}s   elapsed {_f1(live.get('elapsed_s'))}s\n", style=FG)
        sl.append(f"output   {_fi(live.get('generated'))} tok   "
                  f"prompt {_fi(live.get('prompt_tokens') or cur.get('prompt_tokens') or 0)} tok\n",
                  style=FG)
        eng_max = eng.get("max_context") or 0
        # Arch (2026-12-10): context must not blank when idle. live.prompt_tokens resets to 0
        #   between requests; fall back to the last request's prompt_tokens so the bar is sticky.
        ptok = live.get("prompt_tokens") or cur.get("prompt_tokens") or 0
        if eng_max:
            # Arch (2026-12-10): context as gradient bar (dark->light by usage); see ctx_line.
            sl.append_text(ctx_line(ptok, eng_max, width=max(8, colw - 30)))
        # Arch (2026-12-10): cache block, mirrors web Slots "Cache". WHAT: hit=reused/prompt,
        #   prefix=reused, read=prompt-reused, time=prompt_ms. WHY: Mike asked for these fields.
        #   (the old note "reused is cumulative" was wrong — it is the per-request cached prefix.)
        reused = cur.get("reused") or 0
        cptok = cur.get("prompt_tokens") or ptok
        if cptok:
            sl.append(f"cache    {reused / cptok * 100:.0f}% hit   prefix {reused/1000:.0f}K\n",
                      style=FG)
        sl.append(f"read     {max(0, cptok - reused)} tok in "
                  f"{_f1((cur.get('prompt_ms') or 0)/1000)}s\n", style=FG)
        dacc, doff = cur.get("drafts_accepted"), cur.get("drafts_offered")
        if doff:
            sl.append(f"draft    {dacc/doff*100:.0f}% accepted · win {_f1(cur.get('draft_len'))} · "
                      f"{dacc}/{doff} · rej {doff-dacc}\n", style=FG)
        sl.append("lookups  ", style=DIM)
        sl.append(f"{(cur.get('hit_rate') or 0)*100:.1f}% vram · ", style=C('#9ece6a','green'))
        sl.append(f"{(cur.get('pcie_share') or 0)*100:.1f}% peer · ", style=C('#7aa2f7','blue'))
        sl.append(f"{(cur.get('ssd_share') or 0)*100:.1f}% disk", style=C('#f7768e','red'))
        self._set("SLOT", sl)


def main():
    # NOTE: do NOT force COLORTERM=truecolor; TTY profile detection reads it honestly.
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--launch", action="store_true", help="start Basalt then monitor")
    args = ap.parse_args()

    # read saved settings; run the wizard only on the very first launch
    saved = load_config()
    for k in ("basalt_bin", "basalt_config", "url"):
        if saved.get(k):
            CFG[k] = saved[k]
    if not (saved.get("basalt_bin") and saved.get("basalt_config")):
        first_run_wizard()

    url = args.url or CFG.get("url", URL_DEFAULT)
    app = Clochan(url)
    if args.launch:
        p = launch_basalt()
        if p:
            app.proc = p  # app owns it, so exit can offer to stop it
            print(f"launched basalt pid={p.pid}, waiting for /health ...", file=sys.stderr)
            if not wait_ready(url):
                print("basalt did not become ready; opening UI anyway", file=sys.stderr)
        else:
            print("basalt already running", file=sys.stderr)

    app.run()


if __name__ == "__main__":
    main()