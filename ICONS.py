"""
Folder Icon Maker — Standalone (Single + Batch merged)
Generates rounded video-icon.ico from a video frame and writes desktop.ini.
Native Windows chrome, dark titlebar, FTD-style UI.

Requires: ffmpeg, ImageMagick. Run as Administrator if desktop.ini writes fail.
"""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import threading, subprocess, os, random, math, ctypes, sys, json, tempfile, time, shutil
import urllib.request, zipfile
from pathlib import Path

# ── DPI awareness BEFORE Tk (sharper text on HiDPI) ─────────────────────
try:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

# ── Auto-install Pillow if missing (used for previews) ──────────────────
def _ensure(pkg, imp=None):
    try: __import__(imp or pkg)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
_ensure("Pillow", "PIL")
from PIL import Image, ImageTk, ImageDraw, ImageFont, ImageFilter

# ═══════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
APP_ICO     = os.path.join(SCRIPT_DIR, "app.ico")
DATA_ICON   = os.path.join(SCRIPT_DIR, "data", "icon")
ICON_FFMPEG = os.path.join(DATA_ICON, "ff.png")
ICON_MAGICK = os.path.join(DATA_ICON, "magick.png")

CONFIG_DIR  = os.path.join(os.path.expanduser("~"), ".folder_icon_maker")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_FFMPEG = r"D:\useful\ffmpeg\bin\ffmpeg.exe"
DEFAULT_MAGICK = r"D:\useful\magick\ImageMagick-7.1.2-2-portable-Q16-x64\magick.exe"

# Official portable-build download URLs for the "Install Locally?" feature.
# These are standard, redistributable Windows zips containing the .exe binaries.
TOOL_DOWNLOAD_URLS = {
    "ffmpeg": ("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
               ["ffmpeg.exe", "ffprobe.exe"], "~120 MB"),
    "magick": ("https://imagemagick.org/archive/binaries/ImageMagick-7.1.1-47-portable-Q16-x64.zip",
               ["magick.exe"], "~50 MB"),
}

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".mpeg", ".ts", ".m2ts"}

NW = subprocess.CREATE_NO_WINDOW  # suppress all native console popups

# ── Palette (matches FTD, but brighter dim tones for readability) ──────
C = dict(
    bg="#0d0d0f", bg2="#16161a", bg3="#1e1e23", bg4="#26262d",
    border="#3a3a46", accent="#f8f8ff",
    # Brighter accents make small labels still pop on a dark bg
    green="#7ce4a6", yellow="#f0b94d", red="#f06363", teal="#6ec4b4",
    # text3 was 3:1 contrast (unreadable) — now 5.5:1 for AA compliance
    text="#f8f8ff", text2="#d0d0dc", text3="#9a9aa8",
    orange="#f08c3a", hover="#2a2a32", row_hover="#1c1c22",
    purple="#c89cf0", blue="#80b5e8",
    green_dim="#5fcc8a", teal_dim="#5aac9c", yellow_dim="#d1a23f", red_dim="#d05050",
    orange_dim="#d4782c", blue_dim="#6695c8", purple_dim="#a780cc",
    neutral="#9090a0", neutral_dim="#787888",
)
UI_FONT, MONO_FONT = "Segoe UI", "Consolas"
DEFAULT_SCALE = 1.3
SCALE_STEPS   = [0.85, 1.0, 1.15, 1.3, 1.5, 1.75]

# Per-folder color swatches (used as the icon's outer ring tint).
# None = no tint, default subtle black border.
COLOR_SWATCHES = [
    (None,      "—"),       # clear
    ("#e04848", "Red"),
    ("#e07828", "Orange"),
    ("#e0a83a", "Yellow"),
    ("#5fd394", "Green"),
    ("#5ab4a4", "Teal"),
    ("#6fa8e0", "Blue"),
    ("#b88cdc", "Purple"),
    ("#d870b0", "Pink"),
]

# ═══════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════
def _load_cfg():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    d = {"geometry": "1280x880", "scale": DEFAULT_SCALE, "window_state": "normal",
         "ffmpeg_path": DEFAULT_FFMPEG, "magick_path": DEFAULT_MAGICK,
         "last_folder_single": "", "last_folder_batch": "",
         "frame_mode": "random", "skip_existing": True, "show_crop": True,
         "auto_split_videos": True, "compare_existing": False,
         "use_outline": True, "save_alternates": True,
         "vr_auto_crop": True,
         "tab": "single", "batch_queue": []}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f: d.update(json.load(f))
    except Exception: pass
    return d

def _save_cfg(c):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=2)
        os.replace(tmp, CONFIG_FILE)
    except Exception: pass

# ═══════════════════════════════════════════════════════════════════════
# CORE — icon pipeline (shared by Single + Batch)
# ═══════════════════════════════════════════════════════════════════════
def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, creationflags=NW)

def _safe_rm(p):
    try:
        if os.path.exists(p): os.remove(p)
    except Exception: pass

def get_duration(ffprobe, video):
    r = _run([ffprobe, "-v", "error", "-show_entries", "format=duration",
              "-of", "default=noprint_wrappers=1:nokey=1", video])
    try:    return math.floor(float(r.stdout.strip()))
    except Exception: return 0

def extract_frame(ffmpeg, video, out, t):
    _run([ffmpeg, "-ss", str(t), "-i", video, "-frames:v", "1", "-q:v", "1", "-y", out])

def _frame_is_black(path):
    """True if the extracted frame is essentially a black/blank frame
    (fade in/out, scene cut, intro card) so the caller can re-roll a
    different timestamp instead of baking a black icon. Conservative —
    only rejects genuinely dark frames, not merely moody/dim ones:
    flags it black when the average brightness is very low AND even the
    brightest pixel is still nearly black."""
    try:
        im = Image.open(path).convert("L").resize((32, 32), Image.BILINEAR)
    except Exception:
        return False
    px = list(im.getdata())
    if not px:
        return False
    mean = sum(px) / len(px)
    mx   = max(px)
    # mean<10 ≈ flat black; or mx<26 ≈ no pixel brighter than near-black
    # (covers near-black fades that aren't perfectly 0).
    return mean < 10 or mx < 26

def _funscript_stats(folder):
    """Find the first *.funscript file in `folder` and return a dict
    {'speed': float, 'actions': int, 'duration_s': float} or None if there
    is no funscript, the file is malformed, or it has too few points to
    derive a speed. 'speed' is the average travel rate (position units
    per second) — sum of |Δpos| between consecutive actions divided by
    total elapsed time. Action positions are 0..100; speed is therefore
    typically 0..several hundred units/sec for normal scripts."""
    if not folder or not os.path.isdir(folder):
        return None
    try:
        candidates = sorted(f for f in os.listdir(folder)
                            if f.lower().endswith(".funscript"))
    except Exception:
        return None
    for name in candidates:
        path = os.path.join(folder, name)
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                data = json.load(fh)
        except Exception:
            continue
        actions = data.get("actions") or []
        if len(actions) < 2:
            continue
        try:
            actions = sorted(actions, key=lambda a: a.get("at", 0))
            dist = 0
            for i in range(1, len(actions)):
                dist += abs(int(actions[i].get("pos", 0))
                            - int(actions[i - 1].get("pos", 0)))
            t_ms = (actions[-1].get("at", 0) - actions[0].get("at", 0))
            if t_ms <= 0:
                continue
            speed = dist * 1000.0 / t_ms
            return {"speed": speed,
                    "actions": len(actions),
                    "duration_s": t_ms / 1000.0}
        except Exception:
            continue
    return None

def _draw_speed_bubble(img, stats, include_actions=False):
    """Paint a small rounded-pill speed badge into the bottom-left corner of
    `img` (an RGBA PIL Image, modified in place). `stats` is the dict
    returned by _funscript_stats. When `include_actions` is True the badge
    also shows the action count compactly ("85u/s · 1.2k"); otherwise
    just the speed ("85u/s").

    The badge is rendered at supersampled resolution and composited so the
    rounded corners + text stay crisp when the multi-size .ico downscales
    the base image to 16/32/48 etc."""
    if not stats:
        return
    W, H = img.size
    speed = max(0, int(round(stats.get("speed") or 0)))
    txt   = f"{speed}u/s"
    if include_actions:
        n = int(stats.get("actions") or 0)
        if n >= 1000:
            atxt = f"{n/1000:.1f}k"
        else:
            atxt = str(n)
        txt = f"{speed}u/s · {atxt}"
    # Font size scales with the canvas. Sized so the pill stays legible
    # when Windows Explorer renders the .ico at its common thumbnail
    # sizes (256 / 96). ~13% of the canvas edge, NO upper cap — the old
    # 6%-capped-at-28px pill shrank to ~3px in Explorer's "Large icons"
    # view and was completely unreadable.
    pt = max(14, int(W * 0.13))
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    font = None
    for fn in ("CascadiaMono-Bold.ttf", "CascadiaCode-Bold.otf",
               "consolab.ttf", "arialbd.ttf"):
        try:
            font = ImageFont.truetype(os.path.join(win_fonts, fn), pt)
            break
        except Exception: continue
    if font is None:
        try: font = ImageFont.load_default()
        except Exception: return
    try:
        bbox = font.getbbox(txt)
    except Exception:
        bbox = (0, 0, len(txt) * pt // 2, pt)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    pad_x = max(6, int(pt * 0.55))
    pad_y = max(4, int(pt * 0.38))
    pill_w = tw + pad_x * 2
    pill_h = max(int(pt * 1.55), th + pad_y * 2)
    # Bottom-left placement with a margin proportional to the canvas.
    margin = max(4, int(W * 0.035))
    x0 = margin
    y0 = H - margin - pill_h
    x1 = x0 + pill_w
    y1 = y0 + pill_h
    # Build the badge at SS×, then alpha-composite back down so the rounded
    # corners + text don't pixelate even at high source resolution.
    SS = 3
    big = Image.new("RGBA", (pill_w * SS, pill_h * SS), (0, 0, 0, 0))
    bd  = ImageDraw.Draw(big)
    # Dark semi-transparent fill, white text — matches YouTube-style
    # duration overlays which are well-tested for legibility on any video.
    bd.rounded_rectangle([0, 0, pill_w * SS - 1, pill_h * SS - 1],
                          radius=(pill_h * SS) // 2,
                          fill=(0, 0, 0, 238))
    # Brighter inner-edge ring so the pill reads as a distinct chip even
    # on busy/bright frames.
    bd.rounded_rectangle([0, 0, pill_w * SS - 1, pill_h * SS - 1],
                          radius=(pill_h * SS) // 2,
                          outline=(255, 255, 255, 110), width=max(1, SS))
    # Re-render the text at SS using a supersampled font so the glyphs are
    # AA'd cleanly when we downsample.
    try:
        font_big = ImageFont.truetype(font.path, pt * SS)
    except Exception:
        font_big = font
    try:
        bbox_b = font_big.getbbox(txt)
    except Exception:
        bbox_b = (0, 0, tw * SS, th * SS)
    tw_b = max(1, bbox_b[2] - bbox_b[0])
    th_b = max(1, bbox_b[3] - bbox_b[1])
    tx = (pill_w * SS - tw_b) // 2 - bbox_b[0]
    ty = (pill_h * SS - th_b) // 2 - bbox_b[1]
    bd.text((tx, ty), txt, fill=(245, 245, 245, 255), font=font_big)
    pill = big.resize((pill_w, pill_h), Image.LANCZOS)
    img.alpha_composite(pill, (x0, y0))

def _detect_vr_region(frame_path):
    """Detect VR stereoscopic layouts so the icon doesn't come out looking
    like two squished copies of the scene (the classic SBS "split" look).

    VR video is stored one eye per half:
      • Side-by-Side (SBS / LR) — left half ≈ right half  (wide frame)
      • Over-Under  (OU / TB)   — top half  ≈ bottom half  (tall frame)
    A center-crop of the full frame straddles the seam → doubled image.

    Returns an (x, y, w, h) sub-rectangle to use as THE picture (one eye),
    or None when the frame doesn't look stereoscopic. Detection is
    deliberately conservative: it only triggers when one axis is much
    longer AND the two halves are near-identical in the SAME orientation
    (a mirrored/symmetric non-VR shot has a high direct diff, so it won't
    false-positive)."""
    try:
        im = Image.open(frame_path)
    except Exception:
        return None
    return _detect_vr_region_img(im)

def _detect_vr_region_img(pil_img):
    """Image-object form of _detect_vr_region (shared by the icon pipeline
    and the live previews so both show the same de-VR'd picture)."""
    try:
        im = pil_img.convert("L")
    except Exception:
        return None
    W, H = im.size
    if W < 8 or H < 8:
        return None

    def _meandiff(a, b):
        # Average absolute per-pixel difference of two equal-size crops,
        # compared at a small fixed resolution (fast + robust to noise).
        sa = a.resize((48, 48), Image.BILINEAR)
        sb = b.resize((48, 48), Image.BILINEAR)
        pa, pb = sa.load(), sb.load()
        tot = 0
        for yy in range(48):
            for xx in range(48):
                d = pa[xx, yy] - pb[xx, yy]
                tot += d if d >= 0 else -d
        return tot / (48 * 48)

    # SBS: frame noticeably wider than a single 16:9 eye would be.
    if W >= H * 1.6:
        halfw = W // 2
        left  = im.crop((0, 0, halfw, H))
        right = im.crop((W - halfw, 0, W, H))
        if _meandiff(left, right) < 22:
            return (0, 0, halfw, H)          # use the LEFT eye
    # OU: frame noticeably taller (top/bottom stereo).
    if H >= W * 1.6:
        halfh = H // 2
        top    = im.crop((0, 0, W, halfh))
        bottom = im.crop((0, H - halfh, W, H))
        if _meandiff(top, bottom) < 22:
            return (0, 0, W, halfh)           # use the TOP eye
    return None

def make_icon_from_frame(magick, frame, out_ico, tint_hex=None,
                          speed_bubble=None, vr_crop=True):
    """Run the rounded-corner pipeline on a captured frame and emit a multi-size .ico.
    tint_hex: optional '#RRGGBB' — if set, draws a colored ring around the icon
    instead of the default 1px black border, so the user can color-code folders.
    vr_crop: when True (default) auto-detect SBS/OU VR frames and crop to a
    single eye so the icon isn't a doubled/split image.
    speed_bubble: optional dict — when provided, paint a funscript-speed pill
    in the bottom-left BEFORE the .ico encode. Recognised keys:
        'stats'           — dict from _funscript_stats(folder)
        'include_actions' — bool, also show action count in the pill"""
    base = os.path.dirname(out_ico)
    sq   = os.path.join(base, "_tmp_sq.png")
    mask = os.path.join(base, "_tmp_mask.png")
    rnd  = os.path.join(base, "_tmp_rnd.png")
    brd  = os.path.join(base, "_tmp_brd.png")
    try:
        r = _run([magick, "identify", "-format", "%w %h", frame])
        w, h = map(int, r.stdout.strip().split())
        # VR fix: if this frame is stereoscopic (SBS/OU), restrict to one
        # eye's rectangle so the square center-crop below doesn't capture
        # the doubled "split" image.
        rx, ry, rw, rh = 0, 0, w, h
        if vr_crop:
            region = _detect_vr_region(frame)
            if region is not None:
                rx, ry, rw, rh = region
        s   = min(rw, rh)
        x   = rx + (rw - s) // 2
        y   = ry + (rh - s) // 2
        rad = s // 5
        _run([magick, frame, "-crop", f"{s}x{s}+{x}+{y}", "+repage", sq])
        _run([magick, "-size", f"{s}x{s}", "xc:none",
              "-draw", f"roundrectangle 0,0,{s-1},{s-1},{rad},{rad}", mask])
        _run([magick, sq, mask, "-alpha", "set", "-compose", "DstIn", "-composite", rnd])
        # border: default subtle black, or thicker colored ring if tint set.
        #
        # Geometry note — the ring's OUTER edge must coincide with the
        # icon body's rounded edge, otherwise the ring sticks out past the
        # corner while the body curls inside it ("bleed"). With stroke
        # width sw centered on the path:
        #   outer-edge corner radius = path corner radius + sw/2
        # So we want path corner radius = rad - sw/2 → outer = rad. The
        # path itself is inset by sw/2 so the straight edges of the stroke
        # also land on (0..s-1).
        if tint_hex:
            sw       = max(2, s // 40)  # ~2.5% of edge
            path_rad = max(1, rad - sw // 2)
            _run([magick, rnd, "-stroke", tint_hex, "-strokewidth", str(sw),
                  "-fill", "none",
                  "-draw", f"roundrectangle {sw//2},{sw//2},{s-1-sw//2},{s-1-sw//2},{path_rad},{path_rad}",
                  brd])
        else:
            # Subtle 1-px black border — same outer-edge alignment trick
            # (path inset by 1 along each side ⇒ path radius = rad - 1).
            path_rad = max(1, rad - 1)
            _run([magick, rnd, "-stroke", "#00000080", "-strokewidth", "1",
                  "-fill", "none",
                  "-draw", f"roundrectangle 1,1,{s-2},{s-2},{path_rad},{path_rad}",
                  brd])
        # Optional funscript-speed bubble — composite a PIL-rendered pill
        # onto the final big image BEFORE the .ico encode so all sizes the
        # encoder produces (256/128/64/48/32/16) get the bubble scaled
        # along with them.
        if speed_bubble and speed_bubble.get("stats"):
            try:
                im = Image.open(brd).convert("RGBA")
                _draw_speed_bubble(im, speed_bubble["stats"],
                                    include_actions=speed_bubble.get(
                                        "include_actions", False))
                im.save(brd, "PNG")
            except Exception:
                pass
        _run([magick, brd, "-define", "icon:auto-resize=256,128,64,48,32,16",
              "-quality", "100", out_ico])
        return True
    except Exception:
        return False
    finally:
        for p in (sq, mask, rnd, brd): _safe_rm(p)

def write_desktop_ini(folder):
    """Write desktop.ini referring to video-icon.ico, with the proper attribs."""
    desktop_ini = os.path.join(folder, "desktop.ini")
    ini_content = "[.ShellClassInfo]\r\nIconResource=video-icon.ico,0"
    try:
        subprocess.run(["attrib", "-r", "-s", folder], capture_output=True, creationflags=NW)
        if os.path.exists(desktop_ini):
            subprocess.run(["attrib", "-h", "-s", desktop_ini], capture_output=True, creationflags=NW)
        with open(desktop_ini, "w", encoding="ascii") as f:
            f.write(ini_content)
        subprocess.run(["attrib", "+r", "+s", folder], capture_output=True, creationflags=NW)
        subprocess.run(["attrib", "+h", "+s", desktop_ini], capture_output=True, creationflags=NW)
        return True
    except Exception:
        return False

def auto_split_loose_videos(folder, log):
    """If a folder has loose video files (and no subfolder of the same name),
    move each video into its own subfolder named after the video file (sans ext).
    Returns the list of newly-created subfolders.

    Use case: a 'music' folder with 12 loose .mp4s — after this runs, each video
    sits inside its own subfolder ready for icon generation."""
    if not os.path.isdir(folder): return []
    new_dirs = []
    try:
        entries = os.listdir(folder)
    except Exception as ex:
        log(f"⚠  cannot list {folder}: {ex}", "warn")
        return []
    # collect video files at the top level only (we don't recurse here)
    videos = [f for f in entries
              if os.path.isfile(os.path.join(folder, f))
              and os.path.splitext(f)[1].lower() in VIDEO_EXT]
    if not videos:
        return []
    log(f"📁  splitting {len(videos)} loose video(s) into subfolders", "head")
    for vid in videos:
        base = os.path.splitext(vid)[0]
        target = os.path.join(folder, base)
        # avoid clobber if a subfolder with that name already exists
        suffix = 1
        final = target
        while os.path.exists(final):
            final = f"{target} ({suffix})"
            suffix += 1
        try:
            os.makedirs(final, exist_ok=True)
            shutil.move(os.path.join(folder, vid), os.path.join(final, vid))
            new_dirs.append(final)
            log(f"  ↪  {vid}  →  {os.path.basename(final)}/", "dim")
        except Exception as ex:
            log(f"  ✗  failed to move {vid}: {ex}", "err")
    return new_dirs


SOURCE_FRAME_FILENAME = "video-icon-source.png"  # sidecar next to .ico
ALTERNATES_DIR        = "other-icon"             # subfolder for icon history

def _list_alternates(folder):
    """Return a sorted list of (number, ico_path, source_path_or_None) for
    every alternate icon under <folder>/other-icon/. Used by the Single
    tab's OTHERS dialog and by _next_alternate_number()."""
    alt_dir = os.path.join(folder, ALTERNATES_DIR)
    if not os.path.isdir(alt_dir):
        return []
    out = []
    try:
        for f in os.listdir(alt_dir):
            # Match video-icon-<digits>.ico (skip everything else)
            stem, ext = os.path.splitext(f)
            if ext.lower() != ".ico": continue
            if not stem.startswith("video-icon-"): continue
            tail = stem[len("video-icon-"):]
            if not tail.isdigit(): continue
            n = int(tail)
            ico_p = os.path.join(alt_dir, f)
            src_p = os.path.join(alt_dir, f"video-icon-{n}-source.png")
            out.append((n, ico_p, src_p if os.path.exists(src_p) else None))
    except Exception:
        return []
    out.sort(key=lambda r: r[0])
    return out

def _next_alternate_number(folder):
    """Smallest unused integer N for `<folder>/other-icon/video-icon-N.ico`."""
    used = {n for n, _, _ in _list_alternates(folder)}
    n = 1
    while n in used: n += 1
    return n

ALT_STYLES_FILENAME = "styles.json"   # alt-style metadata file under other-icon/

def _alt_styles_path(folder):
    return os.path.join(folder, ALTERNATES_DIR, ALT_STYLES_FILENAME)

def _load_alt_styles(folder):
    """Return {key: dict} where key is 'active' or a string-int alt number.
    Empty dict if the file is missing or unreadable."""
    p = _alt_styles_path(folder)
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _save_alt_styles(folder, styles):
    """Persist styles dict to disk. Creates the other-icon/ folder if
    needed."""
    p = _alt_styles_path(folder)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(styles, f, indent=2)
    except Exception:
        pass

def _set_alt_style(folder, key, style):
    """Update or insert a style entry under `key` (either 'active' or an
    int alt number). Pass style=None to remove the entry."""
    styles = _load_alt_styles(folder)
    if style is None:
        styles.pop(str(key), None)
    else:
        styles[str(key)] = style
    _save_alt_styles(folder, styles)

def _find_alt_matching_style(folder, predicate):
    """Return the int alt number of the first alt whose stored style
    satisfies `predicate(style_dict)` AND whose .ico file still exists on
    disk. None if nothing matches."""
    styles = _load_alt_styles(folder)
    for k, st in styles.items():
        if k == "active": continue
        try: n = int(k)
        except Exception: continue
        if not isinstance(st, dict): continue
        if not predicate(st): continue
        ico = os.path.join(folder, ALTERNATES_DIR, f"video-icon-{n}.ico")
        if os.path.exists(ico):
            return n
    return None

def _swap_active_with_alt_n(folder, n):
    """File-level swap: video-icon.ico ↔ other-icon/video-icon-N.ico
    plus their PNG source sidecars. Returns True on success. Also flips
    the metadata in styles.json so 'active' and 'N' keys reflect what's
    now in each slot. Used by Add/Remove speed bubble to do a fast
    swap-to-cached-variant instead of a full magick rebuild."""
    cur_ico = os.path.join(folder, "video-icon.ico")
    cur_src = os.path.join(folder, SOURCE_FRAME_FILENAME)
    alt_dir = os.path.join(folder, ALTERNATES_DIR)
    alt_ico = os.path.join(alt_dir, f"video-icon-{n}.ico")
    alt_src = os.path.join(alt_dir, f"video-icon-{n}-source.png")
    if not os.path.exists(alt_ico):
        return False
    # Drop hidden+system on the live source so it can move.
    if os.path.exists(cur_src):
        subprocess.run(["attrib", "-h", "-s", cur_src],
                        capture_output=True, creationflags=NW)
    try:
        # ── 3-way swap for .ico ──
        if os.path.exists(cur_ico):
            tmp = os.path.join(alt_dir, "_swap_tmp.ico")
            shutil.move(cur_ico, tmp)
            shutil.move(alt_ico, cur_ico)
            shutil.move(tmp, alt_ico)
        else:
            shutil.move(alt_ico, cur_ico)
        # ── 3-way swap for source sidecar (best-effort) ──
        if os.path.exists(cur_src) and os.path.exists(alt_src):
            tmp_s = os.path.join(alt_dir, "_swap_tmp_source.png")
            shutil.move(cur_src, tmp_s)
            shutil.move(alt_src, cur_src)
            shutil.move(tmp_s, alt_src)
        elif os.path.exists(alt_src) and not os.path.exists(cur_src):
            shutil.move(alt_src, cur_src)
        elif os.path.exists(cur_src) and not os.path.exists(alt_src):
            shutil.copy2(cur_src, alt_src)  # copy so live source stays in place
        if os.path.exists(cur_src):
            subprocess.run(["attrib", "+h", "+s", cur_src],
                            capture_output=True, creationflags=NW)
    except Exception:
        return False
    # ── Flip the metadata ──
    styles = _load_alt_styles(folder)
    new_active = styles.get(str(n))
    old_active = styles.get("active")
    if new_active is not None:
        styles["active"] = new_active
    else:
        styles.pop("active", None)
    if old_active is not None:
        styles[str(n)] = old_active
    else:
        styles.pop(str(n), None)
    _save_alt_styles(folder, styles)
    return True

def _save_built_ico_as_alternate(folder, built_ico_path, source_png_path, style):
    """Take a freshly-built .ico (sitting in a temp path) and a source PNG,
    copy them into other-icon/ as the next-numbered alternate, and stamp
    the style metadata. Returns the new alt number on success."""
    alt_dir = os.path.join(folder, ALTERNATES_DIR)
    try:
        os.makedirs(alt_dir, exist_ok=True)
    except Exception:
        return None
    n = _next_alternate_number(folder)
    dst_ico = os.path.join(alt_dir, f"video-icon-{n}.ico")
    dst_src = os.path.join(alt_dir, f"video-icon-{n}-source.png")
    try:
        shutil.copy2(built_ico_path, dst_ico)
        if source_png_path and os.path.exists(source_png_path):
            shutil.copy2(source_png_path, dst_src)
        _set_alt_style(folder, n, style)
        return n
    except Exception:
        return None

def _archive_active_icon(folder, keep_source_in_place=False):
    """Move the current video-icon.ico (and its source sidecar, if any) into
    <folder>/other-icon/ as video-icon-N(.ico|.source.png) where N is the
    next free slot. Returns N (or None if there was nothing to archive or
    we couldn't archive).

    keep_source_in_place: when True, the source sidecar is COPIED into the
    alternates folder instead of moved, so it remains available in the
    folder root for a same-source rebuild (used by Change Style ops, which
    restyle from the existing source without re-extracting from video)."""
    cur_ico = os.path.join(folder, "video-icon.ico")
    if not os.path.exists(cur_ico):
        return None
    alt_dir = os.path.join(folder, ALTERNATES_DIR)
    try:
        os.makedirs(alt_dir, exist_ok=True)
    except Exception:
        return None
    n = _next_alternate_number(folder)
    dst_ico = os.path.join(alt_dir, f"video-icon-{n}.ico")
    dst_src = os.path.join(alt_dir, f"video-icon-{n}-source.png")
    cur_src = os.path.join(folder, SOURCE_FRAME_FILENAME)
    try:
        # Drop hidden+system attrs on the source so move/copy works cleanly.
        if os.path.exists(cur_src):
            subprocess.run(["attrib", "-h", "-s", cur_src],
                            capture_output=True, creationflags=NW)
        shutil.move(cur_ico, dst_ico)
        if os.path.exists(cur_src):
            if keep_source_in_place:
                shutil.copy2(cur_src, dst_src)
                # Restore hidden+system on the in-place source.
                subprocess.run(["attrib", "+h", "+s", cur_src],
                                capture_output=True, creationflags=NW)
            else:
                shutil.move(cur_src, dst_src)
        # Transfer the 'active' style metadata (if any) over to the new alt's
        # slot — the icon we just archived had that style, so the slot now
        # carries it. The new active (about to be written by the caller) gets
        # tagged separately by whichever worker is invoking us.
        styles = _load_alt_styles(folder)
        old_active = styles.pop("active", None)
        if old_active is not None:
            styles[str(n)] = old_active
            _save_alt_styles(folder, styles)
        return n
    except Exception:
        return None

def _save_source_frame(folder, frame_path, time_s=None):
    """Persist the captured frame next to the generated icon so we can
    rebuild without re-rolling. Marks the file hidden+system on Windows so
    it doesn't clutter Explorer.

    If `time_s` is provided, embeds it in the PNG's tEXt metadata under the
    key `video-time` — the COMPARE preview reads this back so the EXISTING
    panel can show its source timestamp too."""
    try:
        dst = os.path.join(folder, SOURCE_FRAME_FILENAME)
        # Drop hidden attr first if it exists, so the write can overwrite.
        if os.path.exists(dst):
            subprocess.run(["attrib", "-h", "-s", dst],
                            capture_output=True, creationflags=NW)
        if time_s is not None:
            # Round-trip through PIL so we can attach a tEXt chunk. Slightly
            # heavier than shutil.copyfile but lossless (PNG re-encode).
            try:
                from PIL import PngImagePlugin
                src_img = Image.open(frame_path)
                meta = PngImagePlugin.PngInfo()
                meta.add_text("video-time", str(int(time_s)))
                src_img.save(dst, "PNG", pnginfo=meta)
            except Exception:
                # Fall back to plain copy if PIL re-encode fails.
                shutil.copyfile(frame_path, dst)
        else:
            shutil.copyfile(frame_path, dst)
        subprocess.run(["attrib", "+h", "+s", dst],
                        capture_output=True, creationflags=NW)
        return dst
    except Exception:
        return None

def _read_source_time(source_path):
    """Read the video timestamp embedded in a source frame PNG. Returns
    integer seconds, or None when the file is missing/unreadable/lacks
    the metadata key."""
    if not source_path or not os.path.exists(source_path):
        return None
    try:
        img = Image.open(source_path)
        v = img.info.get("video-time")
        if v is None: return None
        return int(v)
    except Exception:
        return None

def process_folder(folder, ffmpeg, magick, ffprobe, log,
                   skip_existing=True, frame_time=None,
                   tint_hex=None, rename_to=None,
                   save_alternates=True,
                   add_speed_bubble=False,
                   speed_bubble_actions=False,
                   vr_crop=True):
    """Generic folder processor. Returns (status, final_path, reason) where
    status is one of 'ok' | 'skip' | 'err' and reason is a short human-readable
    string describing why an 'err'/'skip' happened (None for 'ok').
    skip_existing:    if True, skip when video-icon.ico or desktop.ini exists.
    frame_time:       if not None, use that exact second; else random retry up to 5x.
    tint_hex:         optional '#RRGGBB' — colored ring around the generated icon.
                      Pass None to skip the ring (keeps default subtle 1px border).
    add_speed_bubble: if True, look for a .funscript in the folder and overlay
                      a small speed pill in the bottom-left of the generated icon.
                      Silently no-ops when no funscript is found.
    speed_bubble_actions: when True, the bubble also shows the action count
                          alongside the speed (e.g. "85u/s · 1.2k").
    rename_to:        optional new folder name — folder is renamed AFTER icon write.
    save_alternates:  if True, the previous video-icon.ico is moved to
                      <folder>/other-icon/video-icon-N.ico before being overwritten,
                      so the user can swap back via the OTHERS dialog."""
    name = os.path.basename(folder) or folder
    out_ico     = os.path.join(folder, "video-icon.ico")
    desktop_ini = os.path.join(folder, "desktop.ini")

    if skip_existing and (os.path.exists(out_ico) or os.path.exists(desktop_ini)):
        log(f"⚪  {name}", "skip")
        return "skip", folder, "icon already exists"

    try:
        videos = [f for f in os.listdir(folder)
                  if os.path.splitext(f)[1].lower() in VIDEO_EXT]
    except Exception as ex:
        log(f"✗  {name} — {ex}", "err")
        return "err", folder, f"cannot read folder: {ex}"
    if not videos:
        log(f"⚠  {name} — no video", "warn")
        return "skip", folder, "no video file in folder"

    video = os.path.join(folder, videos[0])
    dur   = get_duration(ffprobe, video)
    if dur < 2:
        log(f"⚠  {name} — too short ({dur}s)", "warn")
        return "skip", folder, f"video too short ({dur}s)"

    frame = os.path.join(folder, "_tmp_frame.png")
    final = folder
    try:
        def _good(fp):
            return os.path.exists(fp) and os.path.getsize(fp) > 0

        success = False
        if frame_time is not None:
            t = max(0, min(int(frame_time), dur - 1))
            _safe_rm(frame)
            extract_frame(ffmpeg, video, frame, t)
            if _good(frame) and not _frame_is_black(frame):
                success = True
                log(f"  ✦  frame @ {t}s  (manual)", "dim")
            elif _good(frame):
                # Chosen frame is black — re-roll random times so the
                # icon is never just a black square.
                log(f"  ⚫  frame @ {t}s is black — re-rolling", "dim")
        if not success:
            # Random search: take the first non-empty, non-black frame.
            # More attempts than before because black fades can cluster.
            for attempt in range(12):
                _safe_rm(frame)
                t = random.randint(1, max(1, dur - 1))
                extract_frame(ffmpeg, video, frame, t)
                if not _good(frame):
                    continue
                if _frame_is_black(frame):
                    log(f"  ⚫  black @ {t}s (attempt {attempt+1}) — retry",
                        "dim")
                    continue
                success = True
                log(f"  ✦  frame @ {t}s  (attempt {attempt+1})", "dim")
                break
            # Last resort: if every sampled frame was black (e.g. a video
            # that really is mostly black), accept the last non-empty one
            # rather than failing the whole folder.
            if not success and _good(frame):
                success = True
                log(f"  ⚠  all sampled frames were black — using last", "warn")
        if not success:
            log(f"✗  {name} — frame extraction failed", "err")
            return "err", folder, "ffmpeg failed to extract a frame"

        # Archive the existing icon (if any) BEFORE we overwrite it. The
        # archived copy goes to <folder>/other-icon/video-icon-N.ico along
        # with its source frame sidecar (if present) so we can rebuild
        # without re-extracting later. Non-fatal if it fails — we just
        # carry on with the overwrite.
        if save_alternates:
            archived_n = _archive_active_icon(folder)
            if archived_n is not None:
                log(f"  ↻  archived previous icon → other-icon/video-icon-{archived_n}.ico",
                    "dim")

        # Build the speed-bubble payload if requested + a funscript exists.
        sb_payload = None
        if add_speed_bubble:
            stats = _funscript_stats(folder)
            if stats is not None:
                sb_payload = {"stats": stats,
                              "include_actions": bool(speed_bubble_actions)}
                log(f"  ⚡  funscript speed = {int(round(stats['speed']))} u/s "
                    f"({stats['actions']} actions)", "dim")
            else:
                log(f"  ⚡  no funscript found (skipping speed bubble)", "dim")
        if not make_icon_from_frame(magick, frame, out_ico, tint_hex=tint_hex,
                                     speed_bubble=sb_payload,
                                     vr_crop=vr_crop):
            log(f"✗  {name} — icon build failed", "err")
            return "err", folder, "ImageMagick failed to build the .ico"

        # Record the active icon's style so future Change-Style ops can
        # detect what's already on disk and decide whether to swap (fast)
        # vs. rebuild (slow). Keys: speed_bubble (bool), include_actions
        # (bool), tint_hex (str or None).
        _set_alt_style(folder, "active", {
            "speed_bubble":    bool(sb_payload is not None),
            "include_actions": bool(speed_bubble_actions and sb_payload),
            "tint_hex":        tint_hex,
        })

        # Save the captured frame as a hidden sidecar so the user can later
        # "Strip outline (keep frame)" without re-extracting from the video.
        # Embeds the video timestamp in PNG metadata so the COMPARE preview
        # can show the EXISTING panel's source time too.
        _save_source_frame(folder, frame, time_s=t)

        if not write_desktop_ini(folder):
            log(f"✗  {name} — desktop.ini write failed (need admin?)", "err")
            return "err", folder, "could not write desktop.ini (try Run as Admin)"

        # rename — must come AFTER desktop.ini write since we set the folder system attr
        if rename_to and rename_to.strip() and rename_to.strip() != name:
            try:
                parent = os.path.dirname(os.path.abspath(folder))
                new_path = os.path.join(parent, rename_to.strip())
                # need to drop the system+readonly attrs we just set, rename, restore on new path
                subprocess.run(["attrib", "-r", "-s", folder], capture_output=True, creationflags=NW)
                os.rename(folder, new_path)
                subprocess.run(["attrib", "+r", "+s", new_path], capture_output=True, creationflags=NW)
                final = new_path
                log(f"  ↪  renamed → {rename_to.strip()}", "dim")
            except Exception as ex:
                log(f"  ⚠  rename failed: {ex}", "warn")

        log(f"✓  {os.path.basename(final)}", "ok")
        return "ok", final, None
    finally:
        _safe_rm(frame)

# ═══════════════════════════════════════════════════════════════════════
# CUSTOM CANVAS SLIDER — visible track, big animated knob, smooth fill
# ═══════════════════════════════════════════════════════════════════════
class _CanvasSlider:
    """Drop-in replacement for tk.Scale with a custom-drawn track + knob.
    Animates smoothly, easy to see. API: pack(), set(v), get(), configure(from_, to)."""
    def __init__(self, parent, height, on_change=None, on_release=None,
                 colors=None, tick_fractions=()):
        """tick_fractions: optional iterable of floats in (0, 1) — at each
        position we draw a small notch through the track for visual rhythm
        (think YouTube chapter dots). Empty tuple = no ticks (legacy)."""
        self.colors = colors or {}
        self.on_change  = on_change
        self.on_release = on_release
        self.tick_fractions = tuple(f for f in tick_fractions if 0 < f < 1)
        self.from_ = 0
        self.to    = 100
        self._value = 0
        self.height = max(20, height)
        self._dragging = False
        self.canvas = tk.Canvas(parent, height=self.height,
                                 bg=parent.cget("bg"),
                                 highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.bind("<Configure>",        lambda e: self._draw())
        self.canvas.bind("<Button-1>",          self._on_press)
        self.canvas.bind("<B1-Motion>",         self._on_drag)
        self.canvas.bind("<ButtonRelease-1>",   self._on_release)
        self.canvas.bind("<Enter>",             lambda e: self._draw(hover=True))
        self.canvas.bind("<Leave>",             lambda e: self._draw(hover=False))
        self._hovered = False

    def pack(self, **kw): self.canvas.pack(**kw)
    def grid(self, **kw): self.canvas.grid(**kw)
    def place(self, **kw): self.canvas.place(**kw)

    def configure(self, from_=None, to=None):
        if from_ is not None: self.from_ = from_
        if to    is not None: self.to    = to
        self._value = max(self.from_, min(self.to, self._value))
        self._draw()

    def get(self): return int(self._value)

    def set(self, v):
        v = max(self.from_, min(self.to, int(v)))
        if v != self._value:
            self._value = v
            self._draw()

    def _value_to_x(self, v, w):
        m = self._margin()
        if self.to == self.from_: return m
        # round, not truncate — otherwise round-trips lose 1 due to int floor
        return int(round((v - self.from_) / (self.to - self.from_) * (w - 2 * m))) + m

    def _x_to_value(self, x, w):
        m = self._margin()
        if w <= 2 * m: return self.from_
        rel = (x - m) / (w - 2 * m)
        rel = max(0.0, min(1.0, rel))
        return int(round(self.from_ + rel * (self.to - self.from_)))

    @staticmethod
    def _hex_rgba(hex_str, alpha=255):
        h = hex_str.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)

    def _margin(self):
        # Knob can grow up to radius 12; leave room so it never clips
        return 14

    def _draw(self, hover=None):
        """Crisp PIL-rendered slider. NO halo, NO drop shadow — both were
        creating the blurry fuzz. Just clean shapes: track, fill, knob with
        a sharp solid teal outline. Hover/drag = bigger knob + thicker ring.

        The track uses `border` (not bg3) so it stays visible regardless
        of the parent bg — bg3 was invisible inside the new picker box
        which also has bg3 background."""
        if hover is not None: self._hovered = hover
        c  = self.colors
        cv = self.canvas
        w = cv.winfo_width()
        h = self.height
        if w <= 1: return

        teal     = self._hex_rgba(c.get("teal",     "#5ab4a4"))
        teal_brt = self._hex_rgba(c.get("teal_dim", "#5aac9c"))
        # Track is the always-visible "rail" — must contrast with both bg2
        # and bg3 (the only two parent bgs we use). `border` (#3a3a46) is
        # bright enough on bg2 (#16161a) and bg3 (#1e1e23) yet still subtle.
        track    = self._hex_rgba(c.get("border",   "#3a3a46"))
        white    = self._hex_rgba(c.get("text",     "#f8f8ff"))

        cy       = h // 2
        active   = self._dragging
        hovered  = self._hovered

        # Track expands slightly on hover/drag — sole feedback for "active" state
        track_h = 7 if (hovered or active) else 4
        # Knob grows on hover/drag, ring thickens on drag
        if active:    knob_r, ring_w = 11, 3
        elif hovered: knob_r, ring_w = 9,  2
        else:         knob_r, ring_w = 7,  2

        m = self._margin()
        knob_x = self._value_to_x(self._value, w)

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d   = ImageDraw.Draw(img)

        # ── Track (rounded pill) ──
        d.rounded_rectangle([m, cy - track_h // 2,
                              w - m, cy + track_h // 2],
                            radius=track_h // 2, fill=track)

        # ── Tick notches (visual rhythm — quarter marks etc.) ──
        # Drawn over the unfilled track in a low-contrast color. Sit beneath
        # the filled portion so the fill paints over them as the knob moves.
        if self.tick_fractions:
            tick_col = self._hex_rgba(c.get("text3", "#9a9aa8"), alpha=140)
            track_top = cy - track_h // 2
            track_bot = cy + track_h // 2
            # Notches stick a couple pixels above + below the track for
            # visibility; thin enough not to compete with the knob.
            tick_overshoot = 4
            tw = 1  # 1px wide → razor sharp
            for f in self.tick_fractions:
                tx = m + int(round((w - 2 * m) * f))
                d.rectangle([tx, track_top - tick_overshoot,
                              tx + tw, track_bot + tick_overshoot],
                             fill=tick_col)

        # ── Filled portion (teal) — drawn AFTER ticks so it overpaints
        # the ticks under the knob progress. Ticks behind the knob look
        # subtle; ticks ahead of the knob remain visible. ──
        if knob_x > m:
            d.rounded_rectangle([m, cy - track_h // 2,
                                  knob_x, cy + track_h // 2],
                                radius=track_h // 2,
                                fill=teal_brt if active else teal)

        # ── Knob: solid white disc with a CRISP teal outline ──
        # No halo, no drop shadow — those alpha-faded layers were the blur.
        ring_color = teal_brt if active else teal
        d.ellipse([knob_x - knob_r, cy - knob_r,
                    knob_x + knob_r, cy + knob_r],
                  fill=white, outline=ring_color, width=ring_w)

        # Display
        self._photo = ImageTk.PhotoImage(img)
        cv.delete("all")
        cv.create_image(0, 0, image=self._photo, anchor="nw")

    def _on_press(self, e):
        # Snap immediately to click position — no animation. Reliable and what
        # every modern slider (YouTube/Spotify/Material/iOS) does. Drag-from-here
        # then follows the cursor in _on_drag.
        self._dragging = True
        self._update_from_x(e.x)

    def _on_drag(self, e):
        if not self._dragging: return
        self._update_from_x(e.x)

    def _on_release(self, e):
        self._dragging = False
        self._draw()
        if self.on_release: self.on_release(e)

    def _update_from_x(self, x):
        w = self.canvas.winfo_width()
        new_v = self._x_to_value(x, w)
        if new_v != self._value:
            self._value = new_v
            self._draw()
            if self.on_change: self.on_change(new_v)


# ═══════════════════════════════════════════════════════════════════════
# APP
# ═══════════════════════════════════════════════════════════════════════
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        try: ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "FolderIconMaker.Standalone.1.0")
        except Exception: pass

        self.cfg   = _load_cfg()
        self.scale = self.cfg.get("scale", DEFAULT_SCALE)
        self.configure(bg=C["bg"])
        self.title("Folder Icon Maker")
        self.minsize(900, 600)

        # icon for native titlebar + taskbar
        try: self.iconbitmap(APP_ICO)
        except Exception: pass
        try:
            ico = Image.open(APP_ICO).resize((32, 32), Image.LANCZOS)
            self._taskbar_ico = ImageTk.PhotoImage(ico)
            self.wm_iconphoto(True, self._taskbar_ico)
        except Exception: pass

        self._enable_dark_titlebar()
        self.after(50, self._ensure_taskbar_minimize)
        self._setup_ttk_styles()

        # ── State ──────────────────────────────────────────────────────
        self._tab            = self.cfg.get("tab", "single")
        self._tab_btns       = {}
        self._aux_btns       = {}
        self._normal_geo     = None
        self._cfg_save_pending = False
        # Single-mode state
        self._video_path     = None
        self._video_dur      = 0
        self._frame_time     = None
        self._preview_img    = None
        self._last_dims      = None
        self._show_crop      = tk.BooleanVar(value=self.cfg.get("show_crop", True))
        # Batch-mode state
        self._batch_done     = []
        self._batch_skipped  = []
        self._batch_errors   = []
        # Multi-folder queue: list of dicts {path, rename, color}
        self._batch_queue    = list(self.cfg.get("batch_queue", []))
        # Per-row progress widgets — keyed by entry path so re-renders can re-bind
        # to the same path even after a row rebuild. Cleared in _render_batch_queue.
        self._batch_row_widgets = {}
        # Per-row progress state — persists across row rebuilds. Each entry:
        # {"processed": int, "total": int, "done": int, "skipped": int, "errors": int}
        self._batch_row_state   = {}
        # Per-entry failure list — populated by the worker. Maps entry path →
        # list of (subfolder_path, reason_string). The "✗ N" badge on each row
        # opens a dialog that displays these so the user knows why something failed.
        self._batch_row_failures = {}
        # Independent running flags so Single doesn't block Batch and vice versa
        self._single_running = False
        self._batch_running  = False
        self._done_flash_id  = None  # after-handle for the "✓ Done" flash
        # Log buffer (shared across tab rebuilds)
        self._log_lines      = []
        self._tool_imgs      = []

        # ── UI ──────────────────────────────────────────────────────────
        self._build_ui()
        self._apply_geo()
        self.bind("<Configure>", self._on_configure)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._update_status()  # initial "Ready" state

    # ── helpers ───────────────────────────────────────────────────────
    def px(self, n):       return max(1, int(n * self.scale))
    def font(self, sz=10, bold=False):
        return (UI_FONT, max(1, int(sz * self.scale)), "bold" if bold else "normal")
    def mono(self, sz=10, bold=False):
        return (MONO_FONT, max(1, int(sz * self.scale)), "bold" if bold else "normal")

    def _setup_ttk_styles(self):
        """Custom dark ttk styles — used for the batch list scrollbar so it
        doesn't look like a beige Win95 leftover anymore."""
        try:
            style = ttk.Style(self)
            style.theme_use("default")
            # Vertical scrollbar — slim, dark, no arrows
            style.layout("Dark.Vertical.TScrollbar", [
                ("Vertical.Scrollbar.trough", {"children": [
                    ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                ], "sticky": "ns"})
            ])
            style.configure("Dark.Vertical.TScrollbar",
                background=C["bg4"], troughcolor=C["bg2"],
                bordercolor=C["bg2"], lightcolor=C["bg4"], darkcolor=C["bg4"],
                arrowcolor=C["text2"], gripcount=0,
                relief="flat", borderwidth=0)
            style.map("Dark.Vertical.TScrollbar",
                background=[("active", C["hover"]),
                            ("pressed", C["teal"])])
        except Exception: pass

    def _enable_dark_titlebar(self):
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            v = ctypes.c_int(1)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4) == 0:
                    break
        except Exception: pass

    def _ensure_taskbar_minimize(self):
        try:
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW  = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            if not hwnd: return
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_ex = (ex | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
            if new_ex != ex:
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_ex)
                SWP = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
                ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP)
        except Exception: pass

    def _apply_geo(self):
        try: self.geometry(self.cfg.get("geometry", "1280x880"))
        except Exception: self.geometry("1280x880")
        if self.cfg.get("window_state") == "zoomed":
            try: self.state("zoomed")
            except Exception: pass

    def _on_configure(self, e):
        if e.widget is not self: return
        try:
            if self.state() == "normal":
                self._normal_geo = self.geometry()
        except Exception: pass

    def _close(self):
        try: state = self.state()
        except Exception: state = "normal"
        self.cfg["geometry"]     = self._normal_geo or self.geometry()
        self.cfg["window_state"] = state if state in ("normal", "zoomed") else "normal"
        self.cfg["scale"]        = self.scale
        self.cfg["tab"]          = self._tab
        _save_cfg(self.cfg)
        self.destroy()

    def _schedule_cfg_save(self):
        if self._cfg_save_pending: return
        self._cfg_save_pending = True
        self.after(500, self._do_cfg_save)

    def _do_cfg_save(self):
        self._cfg_save_pending = False
        try: _save_cfg(self.cfg)
        except Exception: pass

    # ═════════════════════════════════════════════════════════════════
    #  BUILD UI
    # ═════════════════════════════════════════════════════════════════
    def _build_ui(self):
        body = tk.Frame(self, bg=C["bg"]); body.pack(fill="both", expand=True)
        # sidebar
        sb = tk.Frame(body, bg=C["bg2"], width=self.px(190))
        sb.pack(side="left", fill="y"); sb.pack_propagate(False)

        # ── App header (top of sidebar) ──────────────────────────────
        head = tk.Frame(sb, bg=C["bg2"])
        head.pack(fill="x", pady=(self.px(16), self.px(12)))
        if os.path.exists(APP_ICO):
            try:
                ico = Image.open(APP_ICO).convert("RGBA").resize(
                    (self.px(28), self.px(28)), Image.LANCZOS)
                self._sidebar_logo = ImageTk.PhotoImage(ico)
                tk.Label(head, image=self._sidebar_logo, bg=C["bg2"]
                        ).pack(side="left", padx=(self.px(14), self.px(8)))
            except Exception: pass
        title_col = tk.Frame(head, bg=C["bg2"]); title_col.pack(side="left", fill="x")
        tk.Label(title_col, text="ICON MAKER", font=self.font(10, True),
                 bg=C["bg2"], fg=C["text"]).pack(anchor="w")
        tk.Label(title_col, text="folder thumbnails", font=self.font(7),
                 bg=C["bg2"], fg=C["text3"]).pack(anchor="w")

        # ── Aux buttons (LOG + SETTINGS) — side-by-side under header ──
        self._aux_btns = {}
        aux_row = tk.Frame(sb, bg=C["bg2"])
        aux_row.pack(fill="x", padx=self.px(10), pady=(0, self.px(10)))
        for label, key in [("LOG", "log"), ("SETTINGS", "settings")]:
            active = (self._tab == key)
            b = tk.Label(aux_row, text=label, font=self.font(8, True),
                         bg=C["teal"] if active else C["bg3"],
                         fg=C["bg"]   if active else C["text"],
                         padx=self.px(8), pady=self.px(6), cursor="hand2",
                         highlightbackground=C["bg"], highlightthickness=1)
            b.pack(side="left", fill="x", expand=True, padx=(0, self.px(4)))
            b.bind("<Button-1>", lambda e, k=key: self._switch_tab(k))
            self._aux_btns[key] = b

        # ── Donate button (Ko-fi + Monero) ───────────────────────────
        donate = tk.Label(sb, text="♥  DONATE", font=self.font(8, True),
                          bg=C["bg3"], fg="#e0709a",
                          padx=self.px(8), pady=self.px(6), cursor="hand2",
                          highlightbackground=C["bg"], highlightthickness=1)
        donate.pack(fill="x", padx=self.px(10), pady=(0, self.px(10)))
        donate.bind("<Button-1>", lambda e: self._show_donate())
        donate.bind("<Enter>", lambda e: donate.config(bg=C["hover"], fg="#f49ac0"))
        donate.bind("<Leave>", lambda e: donate.config(bg=C["bg3"], fg="#e0709a"))

        tk.Frame(sb, bg=C["border"], height=1).pack(fill="x")

        # ── Main tab list (Single, Batch only) ─────────────────────
        # Bigger, ALL-CAPS, with a custom-drawn folder icon on the left
        # (single folder for SINGLE, two stacked for BATCH). The icon picks
        # up the active accent color so an active tab pops yellow-warm.
        tk.Frame(sb, bg=C["bg2"], height=self.px(8)).pack()
        # Bump the tab icon slightly bigger than entry-row icon (sidebar has
        # more vertical room and the tabs are now taller).
        tab_ic_sz = self.px(22)
        # Per-tab accent colour. Drives BOTH the folder/stack icon tint AND
        # the title's PIL render — so SINGLE reads teal-cool while BATCH
        # reads orange-warm at a single glance.
        tab_accents = {"single": C["teal"], "batch": C["orange"]}
        for label, key in [("SINGLE", "single"), ("BATCH", "batch")]:
            row = tk.Frame(sb, bg=C["bg2"])
            row.pack(fill="x")
            indicator = tk.Frame(row, bg=C["bg2"], width=self.px(4))
            indicator.pack(side="left", fill="y")
            accent = tab_accents[key]
            # Custom folder/stack icon, tinted with the accent so it matches
            # the title color. Cached on `self` so tab switches don't redraw.
            if key == "single":
                ic = self._build_folder_icon_image(size_px=tab_ic_sz, color=accent)
            else:
                ic = self._build_stack_icon_image(size_px=tab_ic_sz, color=accent)
            ic_lbl = tk.Label(row, image=ic if ic else None,
                               bg=C["bg2"], cursor="hand2")
            if ic is not None:
                # keep ref so it doesn't GC
                self._tool_imgs.append(ic)
            ic_lbl.pack(side="left", padx=(self.px(14), self.px(10)),
                         pady=self.px(11))
            # PIL-rendered title — Cascadia Bold, tracked-out, baked in the
            # tab's accent color. Falls back to a plain Tk label if the PIL
            # pipeline can't produce an image.
            title_img = self._render_tab_title_image(label, accent)
            if title_img is not None:
                self._tool_imgs.append(title_img)
                b = tk.Label(row, image=title_img, bg=C["bg2"],
                              anchor="w", padx=0, pady=self.px(11),
                              cursor="hand2")
            else:
                b = tk.Label(row, text=label, font=self.font(13, True),
                              bg=C["bg2"], fg=accent,
                              anchor="w", padx=0, pady=self.px(11),
                              cursor="hand2")
            b.pack(side="left", fill="x", expand=True)
            # status badge on the right — running ● / done ✓ / idle blank
            badge = tk.Label(row, text="", font=self.font(13, True),
                             bg=C["bg2"], fg=C["yellow"], width=2)
            badge.pack(side="right", padx=(0, self.px(12)))
            # Track icon label too so hover repaints look uniform.
            self._tab_btns[key] = (b, indicator, row, badge, ic_lbl)
            for w in (row, b, indicator, badge, ic_lbl):
                w.bind("<Button-1>", lambda e, k=key: self._switch_tab(k))
            for w in (row, b, badge, ic_lbl):
                w.bind("<Enter>", lambda e, k=key: self._tab_hover(k, True))
                w.bind("<Leave>", lambda e, k=key: self._tab_hover(k, False))

        # ── Bottom status area ────────────────────────────────────────
        # Holds 1 OR 2 status pills stacked vertically. When both Single +
        # Batch are running we show two separate boxes — one per worker —
        # so each lights up yellow on its own (no "Single + Batch" merging).
        tk.Frame(sb, bg=C["border"], height=1).pack(fill="x", side="bottom")
        self._status_wrap = tk.Frame(sb, bg=C["bg2"])
        self._status_wrap.pack(fill="x", side="bottom",
                                padx=self.px(10), pady=self.px(10))
        # Initial paint — _set_status_boxes wipes + rebuilds children.
        self._status_box_widgets = []  # transient label refs (rebuilt each render)

        tk.Frame(body, bg=C["border"], width=1).pack(side="left", fill="y")
        self._content = tk.Frame(body, bg=C["bg"])
        self._content.pack(side="left", fill="both", expand=True)
        self._switch_tab(self._tab)

    # ═════════════════════════════════════════════════════════════════
    #  DONATE
    # ═════════════════════════════════════════════════════════════════
    def _show_donate(self):
        """Donation popup — Ko-fi link + Monero (XMR) address with QR."""
        import webbrowser
        KOFI = "https://ko-fi.com/sunblockbukkake"
        XMR  = ("8AKehPGkA4UTw92xa4xXp8Qa99ZfrUUHsE21Hi9bVz4d8j5aEVg"
                "UEPSgR69j7XMXTYYNhArcsjCivAfVZyJmRaNX9wBzLLk")

        if getattr(self, "_donate_win", None) is not None:
            try:
                self._donate_win.deiconify(); self._donate_win.lift()
                self._donate_win.focus_force(); return
            except Exception:
                self._donate_win = None

        win = tk.Toplevel(self); self._donate_win = win
        win.title("Support development")
        win.configure(bg=C["bg"])
        win.resizable(False, False); win.transient(self)
        try: win.iconbitmap(APP_ICO)
        except Exception: pass
        def _close():
            self._donate_win = None
            try: win.destroy()
            except Exception: pass
        win.protocol("WM_DELETE_WINDOW", _close)

        wrap = tk.Frame(win, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=self.px(22), pady=self.px(22))

        tk.Label(wrap, text="Support development ♥", font=self.font(15, True),
                 bg=C["bg"], fg=C["text"]).pack(anchor="w")
        tk.Label(wrap, text="If this tool saved you time, a tip is hugely appreciated.",
                 font=self.font(9), bg=C["bg"], fg=C["text3"]
                 ).pack(anchor="w", pady=(self.px(3), self.px(16)))

        # ── Ko-fi button ──
        kofi = tk.Label(wrap, text="☕   Support me on Ko-fi", font=self.font(11, True),
                        bg="#ff5e5b", fg="#ffffff", padx=self.px(14), pady=self.px(11),
                        cursor="hand2")
        kofi.pack(fill="x")
        kofi.bind("<Button-1>", lambda e: webbrowser.open(KOFI, new=2))
        kofi.bind("<Enter>", lambda e: kofi.config(bg="#ff7472"))
        kofi.bind("<Leave>", lambda e: kofi.config(bg="#ff5e5b"))
        tk.Label(wrap, text="ko-fi.com/sunblockbukkake", font=self.font(8),
                 bg=C["bg"], fg=C["text3"]).pack(anchor="w",
                 pady=(self.px(5), self.px(16)))

        # ── Monero card ──
        card = tk.Frame(wrap, bg=C["bg2"], highlightbackground=C["border"],
                        highlightthickness=1)
        card.pack(fill="x")
        cinner = tk.Frame(card, bg=C["bg2"])
        cinner.pack(fill="x", padx=self.px(14), pady=self.px(14))

        head = tk.Frame(cinner, bg=C["bg2"]); head.pack(fill="x")
        tk.Label(head, text="ɱ", font=(UI_FONT, self.px(15), "bold"),
                 bg="#f26822", fg="#ffffff", width=2, pady=self.px(2)).pack(side="left")
        htxt = tk.Frame(head, bg=C["bg2"]); htxt.pack(side="left", padx=(self.px(10), 0))
        tk.Label(htxt, text="Monero (XMR)", font=self.font(11, True),
                 bg=C["bg2"], fg=C["text"]).pack(anchor="w")
        tk.Label(htxt, text="Private crypto • copy the address and send any amount",
                 font=self.font(7), bg=C["bg2"], fg=C["text3"]).pack(anchor="w")
        copy_btn = tk.Label(head, text="Copy", font=self.font(9, True),
                            bg=C["bg2"], fg="#e0709a", padx=self.px(10), pady=self.px(5),
                            cursor="hand2", highlightbackground="#e0709a",
                            highlightthickness=1)
        copy_btn.pack(side="right")
        def _copy(_=None):
            self.clipboard_clear(); self.clipboard_append(XMR); self.update()
            copy_btn.config(text="✓ Copied", fg=C["green"],
                            highlightbackground=C["green"])
            win.after(1400, lambda: copy_btn.config(
                text="Copy", fg="#e0709a", highlightbackground="#e0709a"))
        copy_btn.bind("<Button-1>", _copy)

        addr_box = tk.Frame(cinner, bg=C["bg"], highlightbackground=C["border"],
                            highlightthickness=1)
        addr_box.pack(fill="x", pady=(self.px(12), self.px(14)))
        addr = tk.Text(addr_box, height=2, font=self.mono(8), bg=C["bg"],
                       fg=C["text2"], bd=0, wrap="char", padx=self.px(10),
                       pady=self.px(8), highlightthickness=0)
        addr.insert("1.0", XMR); addr.config(state="disabled")
        addr.pack(fill="x")

        try:
            qr_path = os.path.join(SCRIPT_DIR, "monero_qr.png")
            if os.path.exists(qr_path):
                qsz = self.px(190)
                qimg = Image.open(qr_path).convert("RGB").resize(
                    (qsz, qsz), Image.NEAREST)
                self._donate_qr = ImageTk.PhotoImage(qimg)
                qframe = tk.Frame(cinner, bg="#ffffff")
                qframe.pack(pady=(0, self.px(8)))
                tk.Label(qframe, image=self._donate_qr, bg="#ffffff"
                         ).pack(padx=self.px(12), pady=self.px(12))
                tk.Label(cinner, text="Scan with a Monero wallet", font=self.font(8),
                         bg=C["bg2"], fg=C["text3"]).pack()
        except Exception:
            pass

        win.update_idletasks()
        try:
            wx = self.winfo_rootx() + (self.winfo_width() - win.winfo_width()) // 2
            wy = self.winfo_rooty() + (self.winfo_height() - win.winfo_height()) // 3
            win.geometry(f"+{max(0, wx)}+{max(0, wy)}")
        except Exception:
            pass
        win.focus_force()

    def _tab_hover(self, key, entering):
        if key == self._tab: return
        b, ind, row, badge, ic_lbl = self._tab_btns[key]
        bg = C["bg3"] if entering else C["bg2"]
        b.config(bg=bg); row.config(bg=bg); badge.config(bg=bg)
        ic_lbl.config(bg=bg)
        # only repaint indicator if this tab isn't busy (busy shows yellow)
        busy = self._tab_is_busy(key)
        if not busy:
            ind.config(bg=bg)

    def _tab_is_busy(self, key):
        if key == "single": return self._single_running
        if key == "batch":  return self._batch_running
        return False

    def _switch_tab(self, key):
        self._tab = key
        # Main tabs (Single, Batch) — full-row stripe + badge styling
        for k, (b, ind, row, badge, ic_lbl) in self._tab_btns.items():
            active = (k == key)
            busy   = self._tab_is_busy(k)
            bg = C["bg3"] if active else C["bg2"]
            b.config(bg=bg, fg=C["text"])
            row.config(bg=bg)
            badge.config(bg=bg)
            ic_lbl.config(bg=bg)
            # priority: busy (yellow) > active (teal) > idle (matches bg)
            ind.config(bg=C["yellow"] if busy else (C["teal"] if active else bg))
        # Aux buttons (Log, Settings) — compact filled pills
        for k, b in self._aux_btns.items():
            active = (k == key)
            base_bg = C["teal"] if active else C["bg3"]
            base_fg = C["bg"]   if active else C["text"]
            b.config(bg=base_bg, fg=base_fg)
            b.unbind("<Enter>"); b.unbind("<Leave>")
            if not active:
                b.bind("<Enter>", lambda e, w=b: w.config(bg=C["hover"]))
                b.bind("<Leave>", lambda e, w=b: w.config(bg=C["bg3"]))
        for w in self._content.winfo_children(): w.destroy()
        {"single": self._tab_single, "batch": self._tab_batch,
         "log": self._tab_log, "settings": self._tab_settings}[key]()
        # refresh the badge state on every tab switch
        self._update_tab_badges()

    # ── status indicators ─────────────────────────────────────────────
    def _set_status_boxes(self, items):
        """Rebuild the bottom status area. `items` is a list of (text, fg)
        tuples — one entry per stacked pill. Wipes existing children first
        so the count of boxes can change between calls."""
        if not (hasattr(self, "_status_wrap")
                and self._status_wrap.winfo_exists()):
            return
        for w in self._status_wrap.winfo_children():
            try: w.destroy()
            except Exception: pass
        self._status_box_widgets = []
        for i, (txt, fg) in enumerate(items):
            lbl = tk.Label(self._status_wrap, text=txt,
                            font=self.font(9, True),
                            bg=C["bg3"], fg=fg,
                            anchor="w",
                            padx=self.px(10), pady=self.px(6))
            # small gap between stacked pills
            lbl.pack(fill="x", pady=(0 if i == 0 else self.px(4), 0))
            self._status_box_widgets.append(lbl)

    def _update_status(self):
        """Refresh sidebar status pills + tab busy indicators. When both
        Single AND Batch are running, we render TWO stacked pills (one per
        worker) instead of merging them into a single 'A + B' line."""
        if hasattr(self, "_status_wrap") and self._status_wrap.winfo_exists():
            items = []
            if self._single_running:
                items.append(("⏳  SINGLE running", C["yellow"]))
            if self._batch_running:
                items.append(("⏳  BATCH running",  C["yellow"]))
            if not items:
                items.append(("●  Ready", C["green"]))
            self._set_status_boxes(items)
        # also repaint each tab's accent indicator + status badge
        self._update_tab_badges()

    def _flash_done(self, name, ok=True):
        """Briefly show '✓ <name> done' (or '✗ <name> had issues') as a
        single pill, then revert via _update_status. If the OTHER worker is
        still running, we keep its pill visible alongside the flash."""
        if not (hasattr(self, "_status_wrap")
                and self._status_wrap.winfo_exists()):
            return
        if self._done_flash_id:
            try: self.after_cancel(self._done_flash_id)
            except Exception: pass
        flash_txt = (f"✓  {name.upper()} done" if ok
                     else f"✗  {name.upper()} had issues")
        flash_fg  = C["green"] if ok else C["red"]
        # Compose stacked items: any *other* worker still running gets its
        # own pill above/below the flash so we never lose context.
        items = []
        finished = name.lower()
        if finished != "single" and self._single_running:
            items.append(("⏳  SINGLE running", C["yellow"]))
        if finished != "batch" and self._batch_running:
            items.append(("⏳  BATCH running",  C["yellow"]))
        items.append((flash_txt, flash_fg))
        self._set_status_boxes(items)
        # show ✓ / ✗ badge briefly on the relevant tab
        if hasattr(self, "_tab_btns") and name.lower() in self._tab_btns:
            _b, _ind, _row, badge, _ic = self._tab_btns[name.lower()]
            badge.config(text=("✓" if ok else "✗"),
                         fg=(C["green"] if ok else C["red"]))
        self._update_tab_badges(skip_done_flash=True)
        self._done_flash_id = self.after(3500, self._update_status)

    def _update_tab_badges(self, skip_done_flash=False):
        """Repaint each sidebar tab's left indicator + right status badge.
        Indicator: yellow when busy, teal when active, else hidden.
        Badge: ● spinning while busy, ✓/✗ briefly when just done, blank otherwise."""
        if not hasattr(self, "_tab_btns"): return
        for k, (b, ind, row, badge, ic_lbl) in self._tab_btns.items():
            busy   = self._tab_is_busy(k)
            active = (k == self._tab)
            # left accent stripe
            if busy:    ind.config(bg=C["yellow"])
            elif active: ind.config(bg=C["teal"])
            else:       ind.config(bg=row.cget("bg"))
            # right status badge — leave alone if a flash just set ✓/✗
            if not skip_done_flash:
                if busy:
                    badge.config(text="●", fg=C["yellow"])
                else:
                    badge.config(text="")

    # ── shared bits ───────────────────────────────────────────────────
    def _make_pill(self, parent, text, bg_c, fg_c, hover_bg, hover_fg, cmd, **kw):
        b = tk.Label(parent, text=text, bg=bg_c, fg=fg_c, cursor="hand2", **kw)
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.config(bg=hover_bg, fg=hover_fg))
        b.bind("<Leave>", lambda e: b.config(bg=bg_c, fg=fg_c))
        return b

    def _build_segmented(self, parent, options, value, callback, width, height,
                          pill_colors=None, font_pt=13):
        """Sliding segmented control — a single canvas with a colored pill that
        smoothly animates between options on click. options=[(value, label), …]
        Has a subtle border + hover effect to feel responsive.

        pill_colors: optional list parallel to options — each entry is the pill
        color when THAT option is active. Defaults to teal for all. Use this for
        ON/OFF toggles where green = active-ON, red = active-OFF."""
        wrap = tk.Frame(parent, bg=parent.cget("bg"), width=width, height=height)
        wrap.pack_propagate(False)
        canvas = tk.Canvas(wrap, width=width, height=height,
                            bg=C["bg3"],
                            highlightbackground=C["border"], highlightthickness=1,
                            bd=0, cursor="hand2")
        canvas.pack(fill="both", expand=True)
        n = max(1, len(options))
        cell_w = width / n
        # find current index
        idx = next((i for i, (v, _) in enumerate(options) if v == value), 0)
        # determine pill color
        def _pill_color_for(i):
            if pill_colors and 0 <= i < len(pill_colors):
                return pill_colors[i]
            return C["teal"]
        # active pill
        pad = 2
        pill = canvas.create_rectangle(
            int(idx * cell_w) + pad, pad,
            int((idx + 1) * cell_w) - pad, height - pad,
            fill=_pill_color_for(idx), outline="")
        # Active cell uses auto-contrast against the pill color (dark on bright
        # pill, white on dark); inactive stays white. Fixes white-on-green being
        # unreadable.
        def _text_color_for(i, active_idx):
            if i == active_idx and pill_colors:
                return self._readable_fg(_pill_color_for(i))
            return C["text"]

        # Render labels as PIL FreeType images placed on the canvas — crisper
        # anti-aliasing than Tk Canvas create_text on Windows.
        text_ids  = []
        text_imgs = []  # keep PhotoImage refs alive
        for i, (v, lbl) in enumerate(options):
            cx = int(i * cell_w + cell_w / 2)
            cy = height // 2
            img = self._render_text_image(lbl, font_pt, bold=True,
                                           color=_text_color_for(i, idx))
            text_imgs.append(img)
            if img is not None:
                tid = canvas.create_image(cx, cy, image=img)
            else:  # FreeType failed → fall back to canvas text
                tid = canvas.create_text(cx, cy, text=lbl,
                                          fill=_text_color_for(i, idx),
                                          font=self.font(font_pt, True))
            text_ids.append(tid)
        state = {"idx": idx, "options": options, "cell_w": cell_w,
                 "height": height, "pill": pill, "texts": text_ids,
                 "text_imgs": text_imgs,  # keep PhotoImage refs alive
                 "canvas": canvas, "wrapper": wrap, "callback": callback,
                 "anim_id": None, "pad": pad}

        def _update_text_colors(target_idx):
            # active cell uses auto-contrast (dark on bright pill); inactive white
            # — text is PIL-rendered, so we re-render each label to the new color
            for j, tid in enumerate(text_ids):
                color = _text_color_for(j, target_idx)
                lbl = options[j][1]
                if canvas.type(tid) == "image":
                    new_img = self._render_text_image(lbl, font_pt, bold=True, color=color)
                    if new_img is not None:
                        text_imgs[j] = new_img  # keep ref alive
                        canvas.itemconfig(tid, image=new_img)
                else:
                    canvas.itemconfig(tid, fill=color)

        def _animate(target_x, current_x):
            diff = target_x - current_x
            if abs(diff) < 0.5:
                # snap
                tx = target_x
                canvas.coords(pill, int(tx) + pad, pad,
                              int(tx + cell_w) - pad, height - pad)
                state["anim_id"] = None
                return
            new_x = current_x + diff * 0.30  # ease
            canvas.coords(pill, int(new_x) + pad, pad,
                          int(new_x + cell_w) - pad, height - pad)
            state["anim_id"] = self.after(12, lambda: _animate(target_x, new_x))

        def _select(target_idx):
            if target_idx == state["idx"]: return
            # cancel previous animation
            if state["anim_id"]:
                try: self.after_cancel(state["anim_id"])
                except Exception: pass
            state["idx"] = target_idx
            _update_text_colors(target_idx)
            # update pill color (so green/red flips with ON/OFF toggles)
            canvas.itemconfig(pill, fill=_pill_color_for(target_idx))
            cur_x = canvas.coords(pill)[0] - pad if canvas.coords(pill) else 0
            _animate(target_idx * cell_w, cur_x)
            try: callback(options[target_idx][0])
            except Exception: pass

        def _click(e):
            i = max(0, min(n - 1, int(e.x // cell_w)))
            _select(i)

        # Hover effect — text stays white in both states; only feedback is via
        # the existing pill animation. (Color-flipping text on hover felt distracting.)
        state["hovered_idx"] = -1
        def _on_motion(e):
            i = max(0, min(n - 1, int(e.x // cell_w)))
            state["hovered_idx"] = i
        def _on_leave(e):
            state["hovered_idx"] = -1

        canvas.bind("<Button-1>", _click)
        canvas.bind("<Motion>",   _on_motion)
        canvas.bind("<Leave>",    _on_leave)
        # external API
        state["select"] = _select
        state["set"] = lambda v: _select(next(
            (i for i, (vv, _) in enumerate(options) if vv == v), 0))
        return state

    def _refresh_crop_btn(self):
        """Update Show Crop button text + colors based on current state."""
        if not (hasattr(self, "_crop_b") and self._crop_b.winfo_exists()): return
        on = self._show_crop.get()
        if on:
            self._crop_b.config(text="◉  CROP ON", bg=C["teal"], fg=C["bg"])
            self._crop_b.unbind("<Enter>"); self._crop_b.unbind("<Leave>")
            self._crop_b.bind("<Enter>", lambda e: self._crop_b.config(bg=C["teal_dim"]))
            self._crop_b.bind("<Leave>", lambda e: self._crop_b.config(bg=C["teal"]))
        else:
            self._crop_b.config(text="○  CROP OFF", bg=C["bg3"], fg=C["text2"])
            self._crop_b.unbind("<Enter>"); self._crop_b.unbind("<Leave>")
            self._crop_b.bind("<Enter>", lambda e: self._crop_b.config(bg=C["hover"], fg=C["text"]))
            self._crop_b.bind("<Leave>", lambda e: self._crop_b.config(bg=C["bg3"], fg=C["text2"]))

    def _refresh_others_btn(self):
        """Update the OTHERS button label to show how many alternates the
        currently-selected folder has. The (0) state stays visible — same
        outlined block as the active state, just with a slightly cooler
        bg so it reads as 'empty but ready' instead of 'broken'."""
        if not (hasattr(self, "_others_b") and self._others_b.winfo_exists()):
            return
        folder = (self._folder_single_var.get() or "").strip().strip('"') \
                  if hasattr(self, "_folder_single_var") else ""
        count = len(_list_alternates(folder)) if folder and os.path.isdir(folder) else 0
        if count > 0:
            # Active state — same block + outline + white text as (0), only
            # the bg is one shade brighter (bg3 vs bg2) and a hover effect
            # is bound to telegraph "click to open".
            self._others_b.config(text=f"OTHERS  ({count})",
                                   bg=C["bg3"], fg=C["text"], cursor="hand2",
                                   highlightbackground=C["text3"])
            self._others_b.unbind("<Enter>"); self._others_b.unbind("<Leave>")
            self._others_b.bind("<Enter>",
                lambda e: self._others_b.config(bg=C["hover"],
                                                 highlightbackground=C["text"]))
            self._others_b.bind("<Leave>",
                lambda e: self._others_b.config(bg=C["bg3"],
                                                 highlightbackground=C["text3"]))
        else:
            # (0) "empty" state — still has a clear outlined block + lighter
            # text2 (not text3 grey) so the chip doesn't disappear into the
            # column bg. Cursor=arrow signals it's not actionable.
            self._others_b.config(text="OTHERS  (0)",
                                   bg=C["bg3"], fg=C["text2"], cursor="arrow",
                                   highlightbackground=C["text3"])
            self._others_b.unbind("<Enter>"); self._others_b.unbind("<Leave>")

    def _refresh_compare_btn(self):
        """Same look/feel as the crop toggle, but uses purple (the existing
        icon's accent in the comparison view) so the two toggles are
        visually distinct at a glance."""
        if not (hasattr(self, "_compare_b") and self._compare_b.winfo_exists()):
            return
        on = self._compare_existing.get()
        if on:
            self._compare_b.config(text="◉  COMPARE ON", bg=C["purple"], fg=C["bg"])
            self._compare_b.unbind("<Enter>"); self._compare_b.unbind("<Leave>")
            self._compare_b.bind("<Enter>",
                lambda e: self._compare_b.config(bg=C["purple_dim"]))
            self._compare_b.bind("<Leave>",
                lambda e: self._compare_b.config(bg=C["purple"]))
        else:
            self._compare_b.config(text="○  COMPARE OFF", bg=C["bg3"], fg=C["text2"])
            self._compare_b.unbind("<Enter>"); self._compare_b.unbind("<Leave>")
            self._compare_b.bind("<Enter>",
                lambda e: self._compare_b.config(bg=C["hover"], fg=C["text"]))
            self._compare_b.bind("<Leave>",
                lambda e: self._compare_b.config(bg=C["bg3"], fg=C["text2"]))

    def _path_entry_row(self, parent, label, var, browse_cmd, accent_color=None):
        """Single horizontal row: outlined path entry + Browse pill. Both
        use the SAME 1-pixel hard outline (no anti-aliased halo) so they
        read as a matched pair rather than two different chips.

        `label` / `accent_color` are accepted for call-site compatibility
        but no longer rendered — the leading folder icon + ALL-CAPS label
        were removed at the user's request so the field starts flush at
        the left edge."""
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(0, self.px(8)))

        # Entry: identical treatment to the Batch add-folder field — single
        # sharp 1-px outline via highlightbackground/highlightthickness,
        # flips to teal while focused, mono(10) font, bg3 fill.
        entry_wrap = tk.Frame(row, bg=C["bg3"],
                               highlightbackground=C["text3"],
                               highlightthickness=1, bd=0)
        entry_wrap.pack(side="left", fill="x", expand=True)
        e = tk.Entry(entry_wrap, textvariable=var, font=self.mono(10),
                     bg=C["bg3"], fg=C["text"], insertbackground=C["teal"],
                     bd=0, highlightthickness=0, relief="flat")
        e.pack(side="left", fill="both", expand=True,
                padx=(self.px(10), self.px(10)))
        e.bind("<FocusIn>",
                lambda ev: entry_wrap.config(highlightbackground=C["teal"]))
        e.bind("<FocusOut>",
                lambda ev: (entry_wrap.config(highlightbackground=C["text3"]),
                            self._schedule_cfg_save()))

        # Browse: same pill shape/font/padding as the Batch tab, BUT its
        # 1-px outline is C["text3"] (visible) to match the entry box's
        # outline. With an invisible bg-coloured outline the button's
        # *visible* colored area was 2px shorter than the box (the box's
        # border is visible, the button's wasn't) so it read as too short.
        BSPEC = dict(font=self.font(10, True), padx=self.px(8),
                     pady=self.px(6), width=10,
                     highlightbackground=C["text3"], highlightthickness=1)
        b = self._make_pill(row, "BROWSE", C["blue"], C["bg"],
                             C["blue_dim"], C["bg"], browse_cmd, **BSPEC)
        b.pack(side="left", padx=(self.px(8), 0))

        # Lock the entry wrapper's height to the BROWSE button's actual
        # requested height once both are laid out — exactly the trick the
        # Batch add-folder row uses, so the field + button line up
        # regardless of mono-vs-sans font metric differences.
        def _sync_entry_height(_wrap=entry_wrap, _btn=b):
            try:
                _btn.update_idletasks()
                hh = _btn.winfo_reqheight()
                if hh > 0:
                    _wrap.config(height=hh)
                    _wrap.pack_propagate(False)
            except Exception: pass
        self.after(0, _sync_entry_height)

    @staticmethod
    def _hex_rgb(hex_str):
        h = hex_str.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    @staticmethod
    def _ss_draw_folder(draw, x, y, w, h, fill):
        """Paint one folder (tab + body) into the rect (x, y, w, h) on `draw`.
        Geometry is tuned so the shape is vertically centered within its
        slot — symmetric ~4% top + bottom margins, tab hugging the top so
        rows containing this icon next to text align cleanly. Coordinates
        are expected to be supersampled — caller handles the LANCZOS
        downsample to the final display size."""
        tab_w = int(w * 0.48)
        tab_h = max(2, int(h * 0.20))
        tab_x = x + max(1, int(w * 0.06))
        tab_y = y + max(1, int(h * 0.06))
        draw.rounded_rectangle([tab_x, tab_y, tab_x + tab_w, tab_y + tab_h],
                                radius=max(2, w // 18), fill=fill)
        bx0 = x + max(1, int(w * 0.02))
        by0 = tab_y + tab_h - 1
        bx1 = x + w - max(1, int(w * 0.02))
        by1 = y + h - max(1, int(h * 0.04))
        draw.rounded_rectangle([bx0, by0, bx1, by1],
                                radius=max(2, w // 12), fill=fill)

    def _build_folder_icon_image(self, color=None, size_px=None,
                                  cache_key=None):
        """Return a folder-shaped PhotoImage. Rendered at 4× supersample then
        LANCZOS-downsampled so the edges are crisp at any size. The folder
        sits vertically centered within its (size×size) canvas so it lines
        up cleanly with adjacent text labels in a Frame row.

        `color` defaults to a warm yellow (closer to Windows Explorer than
        teal) — pass a hex (e.g. C['teal']) to override. Cached on `self`
        keyed by (color, size) so repeated calls don't redraw."""
        col_hex = color or "#e6b85a"
        size = size_px or self.px(16)
        key = cache_key or f"_folder_icon_{col_hex}_{size}"
        cached = getattr(self, key, None)
        if cached is not None:
            return cached
        try:
            SS = 4
            big_size = size * SS
            big = Image.new("RGBA", (big_size, big_size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(big)
            r, g, b = self._hex_rgb(col_hex)
            col = (r, g, b, 255)
            self._ss_draw_folder(draw, 0, 0, big_size, big_size, col)
            img = big.resize((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(img)
            setattr(self, key, ph)
            return ph
        except Exception:
            setattr(self, key, None)
            return None

    def _build_stack_icon_image(self, color=None, size_px=None):
        """Two folders stacked with a slight offset — BATCH tab icon. Same
        supersampling + centring treatment as _build_folder_icon_image, and
        reuses the shared _ss_draw_folder helper so both icons stay visually
        consistent (same proportions, same corner radii) at every size."""
        col_hex = color or "#e6b85a"
        size = size_px or self.px(16)
        key = f"_stack_icon_{col_hex}_{size}"
        cached = getattr(self, key, None)
        if cached is not None:
            return cached
        try:
            SS = 4
            big_size = size * SS
            big = Image.new("RGBA", (big_size, big_size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(big)
            r, g, b = self._hex_rgb(col_hex)
            col   = (r, g, b, 255)
            # Slightly darker shade for the back folder so the stack reads
            # as depth instead of two overlapping shapes of the same color.
            shade = (max(0, r - 50), max(0, g - 50), max(0, b - 50), 255)
            inset   = max(2, int(big_size * 0.18))
            front_w = big_size - inset
            front_h = big_size - inset
            self._ss_draw_folder(draw, 0,     0,     front_w, front_h, shade)
            self._ss_draw_folder(draw, inset, inset, front_w, front_h, col)
            img = big.resize((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(img)
            setattr(self, key, ph)
            return ph
        except Exception:
            setattr(self, key, None)
            return None

    def _append_log(self, text, tag=""):
        ts = time.strftime("%H:%M:%S")
        self._log_lines.append((f"[{ts}] {text}", tag))
        if len(self._log_lines) > 500:
            self._log_lines = self._log_lines[-300:]
        if hasattr(self, "_log_text") and self._log_text.winfo_exists():
            self._log_text.config(state="normal")
            self._log_text.insert("end", f"[{ts}] {text}\n", tag)
            self._log_text.config(state="disabled")
            self._log_text.see("end")

    # ═════════════════════════════════════════════════════════════════
    #  SINGLE TAB — frame picker + process one folder
    # ═════════════════════════════════════════════════════════════════
    def _tab_single(self):
        f = self._content
        pad = self.px(18)
        # header — icon + cool PIL-rendered title (same treatment as the
        # sidebar nav title), no description text.
        hdr = tk.Frame(f, bg=C["bg"]); hdr.pack(fill="x", padx=pad, pady=(pad, self.px(10)))
        hdr_accent = C["teal"]
        hdr_ic_sz  = self.px(28)
        hdr_ic = self._build_folder_icon_image(size_px=hdr_ic_sz, color=hdr_accent)
        if hdr_ic is not None:
            self._tool_imgs.append(hdr_ic)
            tk.Label(hdr, image=hdr_ic, bg=C["bg"]).pack(side="left",
                                                          padx=(0, self.px(10)))
        hdr_title_sz = max(18, int(22 * self.scale))
        title_img = self._render_tab_title_image("SINGLE FOLDER", hdr_accent,
                                                  size_px=hdr_title_sz)
        if title_img is not None:
            self._tool_imgs.append(title_img)
            tk.Label(hdr, image=title_img, bg=C["bg"]).pack(side="left")
        else:
            tk.Label(hdr, text="SINGLE FOLDER", font=self.font(15, True),
                     bg=C["bg"], fg=hdr_accent).pack(side="left")
        # Divider matches the tab accent (teal) at 2px — same treatment
        # the Batch tab gives its orange divider, so both tabs read as
        # part of the same design system.
        tk.Frame(f, bg=hdr_accent, height=2).pack(fill="x", padx=pad,
                                                    pady=(self.px(8), 0))

        # folder picker
        wrap = tk.Frame(f, bg=C["bg"]); wrap.pack(fill="x", padx=pad, pady=(self.px(12), 0))
        self._folder_single_var = tk.StringVar(value=self.cfg.get("last_folder_single", ""))
        self._folder_single_var.trace_add("write", lambda *_: self.after(150,
            lambda: self._on_single_folder_changed(self._folder_single_var.get())))
        # Pass the tab accent so the folder icon + "FOLDER" label match the
        # header's SINGLE FOLDER title colour.
        self._path_entry_row(wrap, "Folder", self._folder_single_var,
                              lambda: self._pick_dir(self._folder_single_var, "last_folder_single"),
                              accent_color=hdr_accent)

        # ── Frame picker card with subtle border ────────────────────
        card = tk.Frame(f, bg=C["bg2"],
                        highlightbackground=C["border"], highlightthickness=1)
        card.pack(fill="both", expand=True, padx=pad, pady=(self.px(8), 0))
        cinner = tk.Frame(card, bg=C["bg2"], padx=self.px(20), pady=self.px(16))
        cinner.pack(fill="both", expand=True)

        # ── Header: bigger title + sliding mode segmented control ──
        prow = tk.Frame(cinner, bg=C["bg2"]); prow.pack(fill="x")
        tk.Label(prow, text="FRAME PICKER", font=self.font(11, True),
                 bg=C["bg2"], fg=C["text"]).pack(side="left")
        self._frame_mode = tk.StringVar(value=self.cfg.get("frame_mode", "random"))
        self._seg_state = self._build_segmented(
            prow, [("random", "RANDOM"), ("manual", "MANUAL")],
            value=self._frame_mode.get(),
            callback=self._set_frame_mode,
            width=self.px(220), height=self.px(34))
        self._seg_state["wrapper"].pack(side="right")

        # divider under header
        tk.Frame(cinner, bg=C["border"], height=1).pack(
            fill="x", pady=(self.px(12), self.px(14)))

        # ── Manual-only block (time + slider on left, buttons on right) ──
        # New layout (saves vertical real estate over the centered button row):
        #   ┌─[time + slider stack]───────────┬─[button column]─┐
        #   │           1:15                  │  RANDOMIZE      │
        #   │ 0:00 ──slider──── 2:30          │  CROP ON        │
        #   │                                 │  COMPARE OFF    │
        #   └─────────────────────────────────┴─────────────────┘
        self._manual_only = tk.Frame(cinner, bg=C["bg2"])
        self._manual_only.pack(fill="x")

        # ── Right column FIRST (packed side="right") so the slider/time block
        # gets the remaining space. Vertical stack of action buttons.
        # All four buttons share: same padx, same pady, same character
        # width — so the column reads as a uniform stack instead of four
        # different-sized chips. `BTN_W` (in chars) is sized to the
        # longest possible label ("○  COMPARE OFF") so OFF/ON state
        # toggles don't reflow the column width. ──
        right_col = tk.Frame(self._manual_only, bg=C["bg2"])
        right_col.pack(side="right", padx=(self.px(16), 0), pady=self.px(2))
        BTN_PADX  = self.px(16)
        BTN_PADY  = self.px(9)
        BTN_GAP   = self.px(8)   # vertical breathing room between buttons
        BTN_W     = 14           # chars — fits "◉  COMPARE OFF" + a little slack
        # RANDOMIZE button moved into a small dice icon at the top-left of
        # the slider box (see further down). Keeps the right column focused
        # on toggles/actions instead of mixing modes.
        self._crop_b = tk.Label(right_col, text="", font=self.font(10, True),
                                 cursor="hand2",
                                 padx=BTN_PADX, pady=BTN_PADY,
                                 width=BTN_W)
        # Stash the pack args so we can re-pack the button after a hide.
        self._crop_b_pack_kw = dict(fill="x", pady=(0, BTN_GAP))
        self._crop_b.pack(**self._crop_b_pack_kw)
        self._crop_b.bind("<Button-1>", lambda e: self._toggle_crop())
        self._refresh_crop_btn()
        # COMPARE toggle — when ON the preview shows the new render side by
        # side with the folder's current video-icon.ico (if one exists).
        self._compare_existing = tk.BooleanVar(
            value=self.cfg.get("compare_existing", False))
        self._compare_b = tk.Label(right_col, text="", font=self.font(10, True),
                                    cursor="hand2",
                                    padx=BTN_PADX, pady=BTN_PADY,
                                    width=BTN_W)
        self._compare_b.pack(fill="x", pady=(0, BTN_GAP))
        self._compare_b.bind("<Button-1>", lambda e: self._toggle_compare())
        self._refresh_compare_btn()
        # If compare was persisted ON, the CROP toggle must be hidden + forced
        # OFF (the rules below in _toggle_compare). Apply once at construction
        # time so the initial state matches the live behaviour.
        self._sync_crop_visibility_to_compare()

        # OTHERS — pops the alternates browser. Label includes the count
        # ("OTHERS  (3)"). When the count is 0 we DO NOT collapse it into
        # an invisible chip — it gets a visible outline + lighter text
        # so the user can still see it sitting there ready to be used.
        self._others_b = tk.Label(right_col, text="", font=self.font(10, True),
                                   cursor="hand2",
                                   padx=BTN_PADX, pady=BTN_PADY,
                                   width=BTN_W,
                                   highlightthickness=1)
        self._others_b.pack(fill="x")
        self._others_b.bind("<Button-1>", lambda e: self._open_others_dialog())
        self._refresh_others_btn()

        # ── Left column: contained "box" for time + slider ──
        # Wrap the time display + slider in their own visually distinct
        # card-within-the-card. Uses an elevated bg (bg3) with a hard 1px
        # border so the whole picker reads as one cohesive box rather than
        # floating widgets in empty space. Anchored to the TOP of the
        # column so its top edge lines up with the top edge of the right
        # column's first toggle button (CROP / COMPARE).
        FRAME_BG = C["bg3"]  # one shade lighter than the picker card bg
        left_col = tk.Frame(self._manual_only, bg=C["bg2"])
        left_col.pack(side="left", fill="both", expand=True,
                       pady=self.px(2))
        # 1-pixel border via outer/inner Frame trick (no anti-aliased halo).
        # No expand=True here on purpose — that previously vertically-
        # centered the box inside left_col, pushing its top edge down
        # below the right column's top button.
        box_outer = tk.Frame(left_col, bg=C["border"])
        box_outer.pack(side="top", fill="x", padx=self.px(4), anchor="n")
        box = tk.Frame(box_outer, bg=FRAME_BG,
                        padx=self.px(20), pady=self.px(16))
        # 1-pixel inset reveals the outer Frame as the border.
        box.pack(fill="both", expand=True, padx=1, pady=1)
        # Stack inside the box, vertically centered. Created BEFORE the
        # dice canvas so the dice (added next via place()) sits on top in
        # Tk's stacking order — otherwise the stack frame would visually
        # cover the place'd dice in the corner.
        stack = tk.Frame(box, bg=FRAME_BG)
        stack.pack(expand=True, fill="x")
        # ── Small dice icon (top-left, replaces the old RANDOMIZE pill) ──
        # Sits absolutely-positioned in the box's top-left corner so it
        # doesn't disturb the centered time/slider stack below. Clicking
        # plays a quick pop animation, then rolls a random frame.
        self._dice_sz        = self.px(20)
        self._dice_canvas_sz = self._dice_sz + self.px(8)
        self._dice_canvas    = tk.Canvas(
            box, width=self._dice_canvas_sz, height=self._dice_canvas_sz,
            bg=FRAME_BG, bd=0, highlightthickness=0, cursor="hand2")
        self._dice_canvas.place(x=self.px(6), y=self.px(6))
        # Note: NOT calling .lift() here — tk.Canvas overrides lift() to mean
        # tag_raise() (raise a canvas item by tag), which throws TclError
        # without a tagOrId arg. Stacking order is fine because this canvas
        # is created AFTER `stack`, so it naturally renders on top.
        self._draw_dice_icon()
        self._dice_canvas.bind("<Button-1>", lambda e: self._dice_press())
        self._tooltip(self._dice_canvas,
                       "Roll — pick a new random frame from the video")

        # ── Big centered current time ──
        # Rendered via PIL for a stylized look (tracked-out Cascadia Bold +
        # subtle teal glow). Falls back to plain Tk text if PIL fails.
        # No `compound=` — _set_big_time swaps between image-only and
        # text-only modes via config(image=…, text="") / config(image="", text=…).
        self._big_time_img = None  # keeps PhotoImage ref alive across renders
        self._big_time_lbl = tk.Label(stack, text="—",
                                       font=self.mono(22, True),
                                       bg=FRAME_BG, fg=C["teal"])
        self._big_time_lbl.pack(pady=(self.px(2), self.px(4)))
        # Track which bg the time label sits on so _render_time_image's
        # cache & redraws can match it (currently fixed teal — no change).
        self._set_big_time("—")  # initial paint

        # ── Subtle teal accent under the time ──
        # Acts as a horizontal underline tying the digits to the slider.
        accent = tk.Frame(stack, bg=C["teal"], height=self.px(2),
                           width=self.px(80))
        accent.pack(pady=(0, self.px(18)))

        # ── Slider row — taller, with quarter tick marks for visual rhythm ──
        srow = tk.Frame(stack, bg=FRAME_BG)
        srow.pack(fill="x", padx=self.px(4), pady=(0, self.px(2)))
        self._t_left  = tk.Label(srow, text="0:00", font=self.mono(10, True),
                                 bg=FRAME_BG, fg=C["text2"], width=6,
                                 anchor="e")
        self._t_left.pack(side="left", padx=(0, self.px(8)))
        self._slider = _CanvasSlider(
            srow, height=self.px(42),
            on_change=self._on_slider_move,
            on_release=self._on_slider_release,
            colors=C, tick_fractions=(0.25, 0.5, 0.75))
        self._slider.pack(side="left", fill="x", expand=True)
        self._t_right = tk.Label(srow, text="0:00", font=self.mono(10, True),
                                 bg=FRAME_BG, fg=C["text2"], width=6,
                                 anchor="w")
        self._t_right.pack(side="left", padx=(self.px(8), 0))

        # ── Preview canvas (always present — content depends on mode) ──
        self._preview = tk.Canvas(cinner, bg=C["bg"], bd=0,
                                   highlightbackground=C["bg4"], highlightthickness=1)
        self._preview.pack(fill="both", expand=True, pady=(self.px(12), 0))
        self._preview.create_text(280, 140, text="Pick a folder to load a video",
                                   font=self.font(10), fill=C["text3"], tags="placeholder")
        self._preview.bind("<Configure>", self._on_preview_resize)

        # ── Footer status bar (file name + duration, persistent across modes) ──
        self._picker_status = tk.Label(cinner, text="", font=self.font(9),
                                        bg=C["bg2"], fg=C["text2"], anchor="w")
        self._picker_status.pack(fill="x", pady=(self.px(10), 0))

        # Apply current mode visibility (hides manual_only + shows dice if random)
        self._apply_frame_mode_visibility()

        # process button + result counters
        brow = tk.Frame(f, bg=C["bg"]); brow.pack(fill="x", padx=pad,
                                                  pady=(self.px(10), self.px(14)))
        self._single_run_b = self._make_pill(
            brow, "▶  Process Folder", C["green"], C["bg"], C["green_dim"], C["bg"],
            self._start_single,
            font=self.font(10, True), padx=self.px(20), pady=self.px(8))
        self._single_run_b.pack(side="left")
        # if Single is currently running, the rebuilt button shows the busy state
        if self._single_running:
            self._single_run_b.config(text="⏳  Working…", bg=C["neutral"])

        # ── Speed-bubble toggle ──
        # Reads/persists per-app. When ON, the generated icon for this run
        # gets a small funscript-speed pill in the bottom-left (read from
        # whatever .funscript sits in the folder). Silent no-op if no
        # funscript is present.
        self._sb_enabled = tk.BooleanVar(
            value=self.cfg.get("speed_bubble_enabled", False))
        self._sb_actions = tk.BooleanVar(
            value=self.cfg.get("speed_bubble_actions", False))
        sb_box = tk.Frame(brow, bg=C["bg"])
        sb_box.pack(side="left", padx=(self.px(14), 0))
        def _persist_sb(*_):
            self.cfg["speed_bubble_enabled"] = bool(self._sb_enabled.get())
            self.cfg["speed_bubble_actions"] = bool(self._sb_actions.get())
            self._schedule_cfg_save()
            # Live-refresh the big preview canvas too (when one is shown).
            if (getattr(self, "_last_preview_path", None)
                    and getattr(self, "_last_preview_t", None) is not None
                    and os.path.exists(self._last_preview_path)):
                self._show_preview(self._last_preview_path,
                                    self._last_preview_t)
            # And the dedicated inline thumbnail next to the checkboxes.
            self._update_sb_preview()
        sb_cb = tk.Checkbutton(
            sb_box, text="speed bubble", variable=self._sb_enabled,
            font=self.font(9, True),
            bg=C["bg"], fg=C["text2"], activebackground=C["bg"],
            activeforeground=C["text"], selectcolor=C["bg3"],
            highlightthickness=0, bd=0, cursor="hand2",
            command=_persist_sb)
        sb_cb.pack(side="left")
        sb_ab = tk.Checkbutton(
            sb_box, text="+ actions", variable=self._sb_actions,
            font=self.font(9), bg=C["bg"], fg=C["text3"],
            activebackground=C["bg"], activeforeground=C["text"],
            selectcolor=C["bg3"],
            highlightthickness=0, bd=0, cursor="hand2",
            command=_persist_sb)
        sb_ab.pack(side="left", padx=(self.px(4), 0))
        # Inline "what it'll look like" thumbnail — only shown while the
        # speed-bubble checkbox is ON, so it works even in random mode /
        # before any frame preview exists.
        self._sb_preview_sz = self.px(46)
        self._sb_preview_cv = tk.Canvas(
            sb_box, width=self._sb_preview_sz, height=self._sb_preview_sz,
            bg=C["bg"], bd=0, highlightthickness=0)
        # packed/forgotten by _update_sb_preview based on the checkbox
        self._update_sb_preview()
        # counters
        self._single_processed = tk.StringVar(value="0")
        self._single_ok        = tk.StringVar(value="0")
        self._single_err       = tk.StringVar(value="0")
        cnt = tk.Frame(brow, bg=C["bg"]); cnt.pack(side="right")
        for label, var, col in [("PROCESSED", self._single_processed, C["text2"]),
                                 ("SUCCESS",   self._single_ok,        C["green"]),
                                 ("ERRORS",    self._single_err,       C["red"])]:
            f2 = tk.Frame(cnt, bg=C["bg"]); f2.pack(side="left", padx=(self.px(14), 0))
            tk.Label(f2, textvariable=var, font=self.font(14, True),
                     bg=C["bg"], fg=col).pack()
            tk.Label(f2, text=label, font=self.font(8, True), bg=C["bg"],
                     fg=C["text2"]).pack()

        # if a folder was previously remembered, auto-load it
        if self._folder_single_var.get():
            self.after(100, lambda: self._on_single_folder_changed(self._folder_single_var.get()))

    def _set_frame_mode(self, mode):
        self._frame_mode.set(mode)
        self.cfg["frame_mode"] = mode
        self._schedule_cfg_save()
        self._apply_frame_mode_visibility()

    def _apply_frame_mode_visibility(self):
        """Hide/show the slider + action row based on current mode, and refresh
        the preview canvas content (frame in manual / dice in random)."""
        mode = self._frame_mode.get()
        if not (hasattr(self, "_manual_only") and self._manual_only.winfo_exists()):
            return
        if mode == "random":
            self._frame_time = None
            self._manual_only.pack_forget()
            self._show_dice_placeholder()
        else:  # manual
            # restore manual_only above the preview
            try:
                self._manual_only.pack(fill="x", pady=(self.px(10), 0),
                                        before=self._preview)
            except Exception:
                self._manual_only.pack(fill="x", pady=(self.px(10), 0))
            if self._video_dur > 0:
                t = self._slider.get()
                self._frame_time = t
                self._set_big_time(self._fmt_time(t))
                self._do_preview_at(t)
            else:
                self._set_big_time("—")
                self._preview.delete("all")
                self._preview.create_text(self._cx(), self._cy(),
                    text="Pick a folder to load a video",
                    font=self.font(10), fill=C["text3"], tags="placeholder")

    def _show_dice_placeholder(self):
        """In random mode: render a smooth PIL-drawn die (no jagged primitive
        edges) sized to fill the preview area, with text below."""
        if not (hasattr(self, "_preview") and self._preview.winfo_exists()):
            return
        self._preview.delete("all")
        self._preview.update_idletasks()
        cw = max(self._preview.winfo_width(),  300)
        ch = max(self._preview.winfo_height(), 200)
        # Bigger dice — scales with the preview area so it actually fills the space
        size = max(120, min(cw, ch) // 2)
        cx = cw // 2
        cy = ch // 2 - int(size * 0.40)  # higher to leave room for text below
        self._draw_canvas_die(self._preview, cx, cy, size, C["teal"], C["bg"])
        # Text well below the dice
        title_y = cy + size // 2 + self.px(36)
        sub_y   = title_y + self.px(26)
        self._preview.create_text(cw // 2, title_y,
            text="RANDOM FRAME", font=self.font(14, True),
            fill=C["text"], tags="dice")
        self._preview.create_text(cw // 2, sub_y,
            text="A random frame is chosen each time you click Process Folder",
            font=self.font(10), fill=C["text2"], tags="dice")
        if hasattr(self, "_big_time_lbl") and self._big_time_lbl.winfo_exists():
            self._set_big_time("—")

    def _tooltip(self, widget, text):
        """Attach a hover-tooltip to `widget`. Shows `text` in a small dark
        Toplevel positioned just below the widget on enter, hides on leave."""
        state = {"win": None, "after_id": None}

        def _show():
            if state["win"] or not widget.winfo_exists(): return
            x = widget.winfo_rootx()
            y = widget.winfo_rooty() + widget.winfo_height() + 4
            tw = tk.Toplevel(widget)
            tw.overrideredirect(True)
            tw.geometry(f"+{x}+{y}")
            tw.configure(bg=C["bg2"], highlightbackground=C["teal"],
                         highlightthickness=1)
            tk.Label(tw, text=text, font=self.font(9), bg=C["bg2"],
                     fg=C["text"], justify="left",
                     padx=self.px(10), pady=self.px(8),
                     wraplength=self.px(360)).pack()
            state["win"] = tw

        def _hide():
            if state["after_id"]:
                try: self.after_cancel(state["after_id"])
                except Exception: pass
                state["after_id"] = None
            if state["win"]:
                try: state["win"].destroy()
                except Exception: pass
                state["win"] = None

        def _enter(_e):
            # tiny delay so the tooltip doesn't pop on accidental flyover
            state["after_id"] = self.after(400, _show)

        widget.bind("<Enter>", _enter)
        widget.bind("<Leave>", lambda e: _hide())
        widget.bind("<ButtonPress>", lambda e: _hide())

    def _render_text_image(self, text, size_pt, bold=False, color="#f8f8ff"):
        """Render text to a PhotoImage via PIL FreeType — crisper anti-aliasing
        than Tk Canvas create_text on Windows. Used inside Canvas widgets where
        we need text on top of a moving pill (Labels can't be transparent)."""
        if isinstance(color, str):
            color = self._hex_rgba_static(color)
        fname = "segoeuib.ttf" if bold else "segoeui.ttf"
        fpath = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", fname)
        try:
            font = ImageFont.truetype(fpath, int(size_pt * self.scale))
        except Exception:
            try: font = ImageFont.load_default()
            except Exception: return None
        try:
            bbox = font.getbbox(text)
        except Exception:
            bbox = (0, 0, 100, 30)
        w = max(2, bbox[2] - bbox[0] + 4)
        ascent, descent = font.getmetrics() if hasattr(font, "getmetrics") else (12, 4)
        h = ascent + descent + 4
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d   = ImageDraw.Draw(img)
        try:
            d.text((2 - bbox[0], 2), text, fill=color, font=font)
        except Exception:
            d.text((2, 2), text, fill=color, font=font)
        return ImageTk.PhotoImage(img)

    # cache the resolved time-display font handle (font lookup is slow if it
    # has to fall through several candidates each render)
    _time_font_cache = None
    _time_font_size  = None

    def _resolve_time_font(self, size_px):
        """Pick the most stylish monospace font we can find for the timestamp.
        Cached across calls so we only run the file-existence checks once."""
        if (self._time_font_cache is not None
                and self._time_font_size == size_px):
            return self._time_font_cache
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        # Order: prefer modern programmer fonts (Cascadia ships with Win 11 +
        # newer Win 10), then fall back to classic Consolas Bold.
        candidates = [
            "CascadiaMono-Bold.ttf", "CascadiaCode-Bold.otf",
            "CascadiaMono.ttf", "CascadiaCode.ttf",
            "JetBrainsMono-Bold.ttf",
            "consolab.ttf",  # Consolas Bold — guaranteed on Windows
        ]
        font = None
        for fn in candidates:
            try:
                font = ImageFont.truetype(os.path.join(win_fonts, fn), size_px)
                break
            except Exception:
                continue
        if font is None:
            try: font = ImageFont.truetype("consolab.ttf", size_px)
            except Exception: font = ImageFont.load_default()
        self._time_font_cache = font
        self._time_font_size  = size_px
        return font

    def _render_time_image(self, text):
        """Big timestamp display with a *cool* look:
          • Cascadia/Consolas Bold (geometric programmer font)
          • Tracked-out (extra horizontal space between glyphs)
          • Two-tone — digits in bright teal, the ':' separator dimmed so
            the numbers carry the eye
          • Subtle outer teal glow (gaussian-blurred copy under the digits)
            for that gentle "lit-up clock" feel.
        Returns an ImageTk.PhotoImage. Falls back to plain Tk text rendering
        in the caller if we can't produce an image for any reason."""
        if not text:
            return None
        size_px = max(14, int(30 * self.scale))
        font = self._resolve_time_font(size_px)
        # Per-character metrics — gives us tracking control + lets us recolor
        # the colon separately from the digits for that two-tone clock vibe.
        track_extra = max(2, int(3 * self.scale))
        chars = []
        total_w = 0
        for ch in text:
            try: bbox = font.getbbox(ch)
            except Exception: bbox = (0, 0, size_px // 2, size_px)
            cw = max(1, bbox[2] - bbox[0])
            chars.append((ch, bbox, cw))
            total_w += cw + track_extra
        if chars: total_w -= track_extra
        try: ascent, descent = font.getmetrics()
        except Exception: ascent, descent = size_px, size_px // 4
        pad = max(8, int(10 * self.scale))
        W = total_w + pad * 2
        H = ascent + descent + pad * 2
        if W < 4 or H < 4:
            return None

        digit_col = self._hex_rgba_static(C["teal"], 255)
        colon_col = self._hex_rgba_static(C["text3"], 230)
        glow_col  = self._hex_rgba_static(C["teal"], 90)

        # Layer 1: glow — render every glyph in the glow color, then blur.
        # We do glyphs (not just colon) so the whole word lights up.
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd   = ImageDraw.Draw(glow)
        x = pad
        for ch, bbox, cw in chars:
            try:
                gd.text((x - bbox[0], pad), ch, fill=glow_col, font=font)
            except Exception: pass
            x += cw + track_extra
        try:
            glow = glow.filter(ImageFilter.GaussianBlur(radius=max(2, int(3 * self.scale))))
        except Exception: pass

        # Layer 2: solid glyphs — digits bright, colon dim.
        main = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        md   = ImageDraw.Draw(main)
        x = pad
        for ch, bbox, cw in chars:
            col = colon_col if ch in (":", ".") else digit_col
            try:
                md.text((x - bbox[0], pad), ch, fill=col, font=font)
            except Exception: pass
            x += cw + track_extra

        # Composite glow under main
        out = Image.alpha_composite(glow, main)
        return ImageTk.PhotoImage(out)

    def _render_tab_title_image(self, text, color, size_px=None):
        """Cascadia Bold + extra-tracked title image. Used by the sidebar nav
        labels AND the in-content tab headers (Single / Batch). The color is
        baked in (per-tab accent: teal for SINGLE, orange for BATCH). Cached
        per (text, color, size, scale) so we don't re-render on every tab
        switch. `size_px` overrides the default sidebar size — headers pass
        a bigger value so they read as a proper page title."""
        if size_px is None:
            size_px = max(13, int(15 * self.scale))
        cache_key = f"_tab_title_{text}_{color}_{size_px}_{self.scale}"
        cached = getattr(self, cache_key, None)
        if cached is not None: return cached
        if not text: return None
        font = self._resolve_time_font(size_px)
        track_extra = max(2, int(2 * self.scale))
        chars = []
        total_w = 0
        for ch in text:
            try: bbox = font.getbbox(ch)
            except Exception: bbox = (0, 0, size_px // 2, size_px)
            cw = max(1, bbox[2] - bbox[0])
            chars.append((ch, bbox, cw))
            total_w += cw + track_extra
        if chars: total_w -= track_extra
        try: ascent, descent = font.getmetrics()
        except Exception: ascent, descent = size_px, size_px // 4
        pad = max(4, int(4 * self.scale))
        W = total_w + pad * 2
        H = ascent + descent + pad
        if W < 4 or H < 4: return None
        col = self._hex_rgba_static(color, 255)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        md  = ImageDraw.Draw(img)
        x = pad
        for ch, bbox, cw in chars:
            try:
                md.text((x - bbox[0], pad // 2), ch, fill=col, font=font)
            except Exception: pass
            x += cw + track_extra
        ph = ImageTk.PhotoImage(img)
        setattr(self, cache_key, ph)
        return ph

    def _set_big_time(self, text):
        """Update the big timestamp display. Renders via PIL for the cool
        glow + tracked-out look, with a plain-text fallback if rendering
        fails (e.g. no fonts available)."""
        if not (hasattr(self, "_big_time_lbl")
                and self._big_time_lbl.winfo_exists()):
            return
        img = None
        try:
            img = self._render_time_image(text)
        except Exception:
            img = None
        if img is not None:
            self._big_time_img = img  # keep ref alive
            try:
                self._big_time_lbl.config(image=img, text="")
            except Exception:
                self._big_time_lbl.config(image="", text=text)
        else:
            # PIL render failed — fall back to plain text
            self._big_time_img = None
            try:
                self._big_time_lbl.config(image="", text=text)
            except Exception:
                pass

    @staticmethod
    def _hex_rgba_static(hex_str, alpha=255):
        h = hex_str.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)

    @staticmethod
    def _readable_fg(bg_hex):
        """Return a near-black or near-white text color for max contrast on bg_hex."""
        try:
            h = bg_hex.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            # WCAG-ish luminance (0..1)
            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            return "#0a0a0a" if lum > 0.55 else "#f8f8ff"
        except Exception:
            return "#f8f8ff"

    @staticmethod
    def _tint_bg(color_hex, base_hex, alpha=0.14):
        """Blend `color_hex` into `base_hex` at low alpha — for subtle tinted
        row backgrounds. Returns a new hex string. If color is None, returns base."""
        if not color_hex: return base_hex
        try:
            ch = color_hex.lstrip("#"); bh = base_hex.lstrip("#")
            cr, cg, cb = int(ch[0:2], 16), int(ch[2:4], 16), int(ch[4:6], 16)
            br, bg_, bb = int(bh[0:2], 16), int(bh[2:4], 16), int(bh[4:6], 16)
            r = int(br + (cr - br) * alpha)
            g = int(bg_ + (cg - bg_) * alpha)
            b = int(bb + (cb - bb) * alpha)
            return f"#{r:02x}{g:02x}{b:02x}"
        except Exception:
            return base_hex

    @staticmethod
    def _draw_canvas_die(canvas, cx, cy, size, fg_color, hole_color):
        """Render the die as a PIL image (smooth AA) → place on canvas.
        Replaces the pieslice+rectangle assembly which had jagged edges."""
        # parse hex colors → RGBA
        def _rgba(hex_str):
            h = hex_str.lstrip("#")
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        fg   = _rgba(fg_color)
        hole = _rgba(hole_color)
        # Render a tight bitmap; +4px buffer prevents edge clipping
        img = Image.new("RGBA", (size + 4, size + 4), (0, 0, 0, 0))
        d   = ImageDraw.Draw(img)
        # Rounded square body — floors stay low so the math stays proportional
        # all the way down to ~16px dice (the in-corner slider icon). The
        # earlier max(8, ...) / max(5, ...) floors were sized for the big
        # preview die and made small dice look like circles with overlapping
        # pips.
        radius = max(2, size // 6)
        pad = 2
        d.rounded_rectangle([pad, pad, size + pad - 1, size + pad - 1],
                             radius=radius, fill=fg)
        # 5-pip pattern (4 corners + center)
        pip_r = max(1, size // 10)
        for px_, py_ in [(0.27, 0.27), (0.73, 0.27),
                          (0.50, 0.50),
                          (0.27, 0.73), (0.73, 0.73)]:
            x = pad + int(px_ * size)
            y = pad + int(py_ * size)
            d.ellipse([x - pip_r, y - pip_r, x + pip_r, y + pip_r],
                      fill=hole)
        # Place on canvas. Cache the PhotoImage so it isn't garbage-collected.
        photo = ImageTk.PhotoImage(img)
        if not hasattr(canvas, "_dice_imgs"): canvas._dice_imgs = []
        canvas._dice_imgs.append(photo)
        canvas.create_image(cx, cy, image=photo, tags="dice")

    def _on_preview_resize(self, e):
        # re-center placeholder/dice if canvas changes size
        if self._preview.find_withtag("placeholder"):
            self._preview.coords("placeholder", e.width // 2, e.height // 2)
        # in random mode, redraw the dice to keep it centered
        if self._frame_mode.get() == "random" and self._preview.find_withtag("dice"):
            self._show_dice_placeholder()
        # Re-render the current preview at the new size so shrinking the
        # window actually shrinks the image (was leaving the icon at its
        # original size with grey margins on either side). Debounced via
        # after-cancel so a resize-drag fires the re-render once when the
        # cursor settles, not 60× per second.
        if (getattr(self, "_last_preview_path", None)
                and getattr(self, "_last_preview_t",  None) is not None
                and os.path.exists(self._last_preview_path)):
            try:
                if getattr(self, "_resize_after_id", None):
                    self.after_cancel(self._resize_after_id)
            except Exception: pass
            self._resize_after_id = self.after(80,
                lambda: self._show_preview(self._last_preview_path,
                                            self._last_preview_t))

    def _toggle_crop(self):
        self._show_crop.set(not self._show_crop.get())
        self.cfg["show_crop"] = self._show_crop.get()
        self._schedule_cfg_save()
        self._refresh_crop_btn()
        self._redraw_crop()

    def _sync_crop_visibility_to_compare(self):
        """Compare ON ⇒ Crop is meaningless (the side-by-side preview is
        already showing the final rounded shape). When Compare is ON we
        force Crop OFF and hide the Crop button entirely so it doesn't read
        as a dead toggle. Re-pack it above Compare when Compare flips back
        OFF, restoring the original button stack."""
        on = self._compare_existing.get()
        if not (hasattr(self, "_crop_b") and self._crop_b.winfo_exists()):
            return
        if on:
            # Force crop off + redraw, then hide the button.
            if self._show_crop.get():
                self._show_crop.set(False)
                self.cfg["show_crop"] = False
                self._schedule_cfg_save()
                self._refresh_crop_btn()
                self._redraw_crop()
            try: self._crop_b.pack_forget()
            except Exception: pass
        else:
            # Re-show the Crop button above Compare (original position).
            try:
                if not self._crop_b.winfo_ismapped():
                    kw = getattr(self, "_crop_b_pack_kw",
                                  dict(fill="x", pady=(0, self.px(8))))
                    self._crop_b.pack(before=self._compare_b, **kw)
            except Exception: pass

    def _toggle_compare(self):
        """Flip the COMPARE WITH EXISTING toggle — when ON the preview shows
        the freshly-extracted frame next to the folder's current
        video-icon.ico (if one exists). Persisted in cfg.

        Side-effect: Compare ON force-disables Crop and hides the Crop
        button (Crop is redundant once we're showing the rounded preview
        side-by-side)."""
        self._compare_existing.set(not self._compare_existing.get())
        self.cfg["compare_existing"] = self._compare_existing.get()
        self._schedule_cfg_save()
        self._refresh_compare_btn()
        self._sync_crop_visibility_to_compare()
        # Re-render whatever is currently shown so the side-by-side appears
        # (or disappears) immediately rather than waiting for the next move.
        if not (self._video_path and self._video_dur > 0):
            return
        # In MANUAL mode, prefer _frame_time; if that hasn't been set yet
        # (no slider move + no random click), fall back to the slider's
        # current position so the toggle has *something* to render.
        # In RANDOM mode, switch to manual visualisation so COMPARE has a
        # specific frame to compare against — otherwise the toggle would
        # silently no-op (random just shows the dice).
        t = self._frame_time
        if t is None:
            try: t = int(self._slider.get())
            except Exception: t = self._video_dur // 2
            if self._frame_mode.get() == "manual":
                self._frame_time = t
        # When toggling ON but the folder has no existing icon yet, give
        # a status hint so the user knows why nothing changed visually.
        if (self._compare_existing.get()
                and self._existing_icon_path() is None):
            self._picker_status.config(
                text="Compare ON — but no existing icon to compare yet "
                     "(generate one first)")
            # Still render the regular preview so the toggle isn't dead.
        self._do_preview_at(t)

    def _on_slider_move(self, val):
        if self._frame_mode.get() == "manual" and self._video_dur > 0:
            self._frame_time = int(float(val))
            self._set_big_time(self._fmt_time(self._frame_time))

    def _on_slider_release(self, _e):
        if self._video_path and self._video_dur > 0:
            t = self._slider.get()
            if self._frame_mode.get() == "manual":
                self._frame_time = t
            self._do_preview_at(t)

    def _do_random(self):
        if not self._video_path or self._video_dur < 1: return
        t = random.randint(1, max(1, self._video_dur - 1))
        self._slider.set(t)
        if self._frame_mode.get() == "manual":
            self._frame_time = t
            self._set_big_time(self._fmt_time(t))
        self._do_preview_at(t)

    def _draw_dice_icon(self, scale=1.0):
        """Paint the small dice icon in the slider box's top-left corner.
        `scale` lets the press animation pulse the die slightly larger or
        smaller around the canvas centre without changing the canvas size."""
        if not (hasattr(self, "_dice_canvas") and self._dice_canvas.winfo_exists()):
            return
        self._dice_canvas.delete("all")
        sz = max(6, int(self._dice_sz * scale))
        cx = self._dice_canvas_sz // 2
        cy = self._dice_canvas_sz // 2
        self._draw_canvas_die(self._dice_canvas, cx, cy, sz,
                               C["yellow"], C["bg"])

    def _dice_press(self):
        """Quick squash-and-stretch on the dice icon, then trigger a fresh
        random frame pick. If no video is loaded yet the animation still
        plays so the user gets feedback that the click registered."""
        # Squash → stretch → settle. Total ~180 ms.
        self._draw_dice_icon(scale=0.80)
        self.after(70,  lambda: self._draw_dice_icon(scale=1.20))
        self.after(140, lambda: self._draw_dice_icon(scale=1.00))
        # Only roll if a video is actually loaded.
        if self._video_path and self._video_dur >= 1:
            self.after(150, self._do_random)

    def _on_single_folder_changed(self, p):
        p = (p or "").strip().strip('"')
        if not p or not os.path.isdir(p): return
        self.cfg["last_folder_single"] = p
        self._schedule_cfg_save()
        self._detect_video(p)
        # Different folder → different alternate count.
        self._refresh_others_btn()
        # New folder → its funscript / source frame differ, so refresh
        # the inline speed-bubble preview.
        self._update_sb_preview()

    def _detect_video(self, folder):
        self._video_path = None
        self._video_dur  = 0
        self._frame_time = None
        if hasattr(self, "_preview"):
            self._preview.delete("all")
            self._preview.create_text(self._cx(), self._cy(),
                text="Detecting video…", font=self.font(10),
                fill=C["text3"], tags="placeholder")
            self._picker_status.config(text="")
            if hasattr(self, "_big_time_lbl") and self._big_time_lbl.winfo_exists():
                self._set_big_time("—")

        def _w():
            ffmpeg = self.cfg.get("ffmpeg_path", DEFAULT_FFMPEG)
            ffprobe = ffmpeg.replace("ffmpeg.exe", "ffprobe.exe")
            try:
                videos = [f for f in os.listdir(folder)
                          if os.path.splitext(f)[1].lower() in VIDEO_EXT]
            except Exception:
                self.after(0, self._no_video, "Cannot read folder"); return
            if not videos:
                self.after(0, self._no_video, "No video found in folder"); return
            vpath = os.path.join(folder, videos[0])
            dur = get_duration(ffprobe, vpath)
            if dur < 2:
                self.after(0, self._no_video, "Video too short"); return
            self.after(0, self._video_ready, vpath, dur)
        threading.Thread(target=_w, daemon=True).start()

    def _no_video(self, msg):
        if not hasattr(self, "_preview") or not self._preview.winfo_exists(): return
        self._preview.delete("all")
        self._preview.create_text(self._cx(), self._cy(),
            text=msg, font=self.font(10), fill=C["yellow"])

    def _video_ready(self, vpath, dur):
        self._video_path = vpath
        self._video_dur  = dur
        self._slider.configure(from_=0, to=dur - 1)
        mid = dur // 2
        self._slider.set(mid)
        # Seed _frame_time so the COMPARE toggle has a frame to render even
        # if the user never moves the slider. Without this seed, toggling
        # COMPARE before scrubbing would silently do nothing.
        if self._frame_mode.get() == "manual":
            self._frame_time = mid
        self._t_left.config(text="0:00")
        self._t_right.config(text=self._fmt_time(dur))
        self._picker_status.config(
            text=f"{os.path.basename(vpath)}  ·  {self._fmt_time(dur)}")
        if hasattr(self, "_big_time_lbl") and self._big_time_lbl.winfo_exists():
            self._set_big_time(self._fmt_time(mid))
        # only render a frame preview in MANUAL mode — random shows dice
        if self._frame_mode.get() == "manual":
            self._do_preview_at(mid)
        else:
            self._show_dice_placeholder()

    def _do_preview_at(self, t):
        if not self._video_path: return
        self._preview.delete("all")
        self._preview.create_text(self._cx(), self._cy(),
            text=f"Extracting frame @ {self._fmt_time(t)}…",
            font=self.font(10), fill=C["text3"])
        self._picker_status.config(text="extracting…")
        def _w():
            ffmpeg = self.cfg.get("ffmpeg_path", DEFAULT_FFMPEG)
            tmp = os.path.join(tempfile.gettempdir(), "_icons_preview.png")
            extract_frame(ffmpeg, self._video_path, tmp, t)
            self.after(0, self._show_preview, tmp, t)
        threading.Thread(target=_w, daemon=True).start()

    def _show_preview(self, tmp_path, t):
        if not hasattr(self, "_preview") or not self._preview.winfo_exists(): return
        if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            self._preview.delete("all")
            self._preview.create_text(self._cx(), self._cy(),
                text="Frame extraction failed",
                font=self.font(10), fill=C["red"])
            self._picker_status.config(text="failed"); return
        # Cache for the resize handler so window shrinks re-render at the
        # new size without re-extracting the frame from ffmpeg.
        self._last_preview_path = tmp_path
        self._last_preview_t    = t
        # Keep the inline speed-bubble thumbnail in sync with the freshly
        # extracted frame.
        self._update_sb_preview()
        try:
            self._preview.update_idletasks()
            cw = self._preview.winfo_width()  or 760
            ch = self._preview.winfo_height() or 400

            # Decide between full-frame preview vs side-by-side compare view.
            # Side-by-side activates only when COMPARE toggle is ON *and* the
            # folder actually has an existing video-icon.ico to compare against.
            existing_ico = self._existing_icon_path()
            do_compare = (self._compare_existing.get()
                          and existing_ico is not None
                          and os.path.exists(existing_ico))

            if do_compare:
                # Render the comparison panel (NEW vs EXISTING). It sets all
                # the same self._disp_* fields so _redraw_crop still works
                # against the NEW side.
                self._render_compare_view(tmp_path, t, existing_ico, cw, ch)
            else:
                img = Image.open(tmp_path).convert("RGB")
                ow, oh = img.size
                self._last_dims = (ow, oh)
                scale = cw / ow
                dw, dh = cw, int(oh * scale)
                if dh > ch:
                    scale = ch / oh
                    dh, dw = ch, int(ow * scale)
                img = img.resize((dw, dh), Image.LANCZOS)
                # Live speed-bubble preview. The icon is a center-square
                # crop of the frame, so draw the bubble into that square's
                # bottom-left — exactly where it will sit on the .ico.
                sb_stats = self._single_sb_stats()
                if sb_stats:
                    try:
                        rgba = img.convert("RGBA")
                        side = min(dw, dh)
                        sx, sy = (dw - side) // 2, (dh - side) // 2
                        sq = rgba.crop((sx, sy, sx + side, sy + side))
                        _draw_speed_bubble(
                            sq, sb_stats,
                            include_actions=bool(self._sb_actions.get()))
                        rgba.paste(sq, (sx, sy))
                        img = rgba.convert("RGB")
                    except Exception:
                        pass
                self._preview_img = ImageTk.PhotoImage(img)
                self._disp_w, self._disp_h = dw, dh
                self._disp_x, self._disp_y = (cw - dw) // 2, (ch - dh) // 2
                self._scale = scale
                self._preview.delete("all")
                self._preview.create_image(self._disp_x, self._disp_y,
                                            image=self._preview_img, anchor="nw")
                self._preview.create_text(self._disp_x + 6, self._disp_y + dh - 6,
                    text=self._fmt_time(t), font=self.mono(8, True),
                    fill=C["text"], anchor="sw")
                self._redraw_crop()
            self._picker_status.config(
                text=f"{os.path.basename(self._video_path)}  ({self._fmt_time(self._video_dur)})")
        except Exception as ex:
            self._preview.create_text(self._cx(), self._cy(),
                text=f"Preview error: {ex}",
                font=self.font(8), fill=C["red"])

    def _single_sb_stats(self):
        """Funscript stats for the Single-tab folder, but only when the
        'speed bubble' checkbox is ON. Returns the dict from
        _funscript_stats (or None). Drives the live bubble preview so the
        user sees the pill before generating the icon."""
        try:
            if not (hasattr(self, "_sb_enabled") and self._sb_enabled.get()):
                return None
            folder = (self._folder_single_var.get() or "").strip().strip('"')
            if not folder or not os.path.isdir(folder):
                return None
            return _funscript_stats(folder)
        except Exception:
            return None

    def _update_sb_preview(self):
        """Inline thumbnail beside the speed-bubble checkboxes. Hidden
        while the checkbox is OFF; when ON it shows a rounded icon with
        the speed pill so the user sees exactly what will be baked in,
        regardless of frame-picker mode or whether a preview frame exists.

        Source priority: the folder's saved source frame → the last
        extracted preview frame → the synthesized sample image. Stats:
        the real .funscript when present, otherwise example numbers so
        the pill style is still demonstrated."""
        cv = getattr(self, "_sb_preview_cv", None)
        if cv is None:
            return
        try:
            if not cv.winfo_exists():
                return
        except Exception:
            return
        on = bool(getattr(self, "_sb_enabled", None)
                  and self._sb_enabled.get())
        if not on:
            try:
                if cv.winfo_ismapped():
                    cv.pack_forget()
            except Exception: pass
            return
        if not cv.winfo_ismapped():
            cv.pack(side="left", padx=(self.px(10), 0))
        cv.delete("all")
        sz = getattr(self, "_sb_preview_sz", self.px(46))

        # Resolve a source image.
        src_img = None
        try:
            folder = (self._folder_single_var.get() or "").strip().strip('"')
        except Exception:
            folder = ""
        candidates = []
        if folder and os.path.isdir(folder):
            candidates.append(os.path.join(folder, SOURCE_FRAME_FILENAME))
        lp = getattr(self, "_last_preview_path", None)
        if lp: candidates.append(lp)
        sample = self._get_preview_sample_image_path()
        if sample: candidates.append(sample)
        for c in candidates:
            try:
                if c and os.path.exists(c):
                    src_img = Image.open(c).convert("RGB")
                    break
            except Exception:
                src_img = None
        if src_img is None:
            return

        # Real funscript stats if the folder has one; else example values
        # so the bubble's look is still shown.
        stats = self._single_sb_stats()
        if stats is None:
            stats = {"speed": 85, "actions": 1200, "duration_s": 600}
        try:
            icon = self._make_rounded_square(src_img, sz)   # de-VR'd
            _draw_speed_bubble(icon, stats,
                               include_actions=bool(self._sb_actions.get()))
            ph = ImageTk.PhotoImage(icon)
        except Exception:
            ph = None
        cv._img_ref = ph
        if ph is not None:
            cv.create_image(sz // 2, sz // 2, image=ph, anchor="center")

    def _existing_icon_path(self):
        """Return the path to the folder's current video-icon.ico if one
        exists, else None. Source of truth for the COMPARE view."""
        folder = (self._folder_single_var.get() or "").strip().strip('"')
        if not folder or not os.path.isdir(folder):
            return None
        ico = os.path.join(folder, "video-icon.ico")
        return ico if os.path.exists(ico) else None

    def _render_compare_view(self, frame_path, t, ico_path, cw, ch):
        """Side-by-side preview: NEW (rounded crop of the just-extracted
        video frame) on the left, EXISTING (the folder's current
        video-icon.ico) on the right, each with a header label above and
        a centered timestamp pill below.

        Sizing is capped at 256 (the largest frame stored in the .ico) so
        we never upscale the EXISTING icon — that would make it look
        visibly softer than NEW (which renders from the full-resolution
        video frame). 256 is also the actual display resolution Windows
        Explorer uses for large icons, so what you see here matches what
        Explorer will render."""
        # Generous gap + room for the header AND footer (timestamp pill).
        # `label_gap` adds breathing room between the NEW/EXISTING text and
        # the icon so the labels feel like proper headers rather than tags.
        label_h   = self.px(20)
        label_gap = self.px(14)   # vertical gap between label and icon
        ts_h      = self.px(34)   # timestamp pill height (bumped for bigger text)
        ts_gap    = self.px(12)   # vertical gap between icon and timestamp
        gap       = self.px(24)   # horizontal gap between NEW and EXISTING
        margin    = self.px(20)
        # Cap at 256 — the largest frame stored inside a standard .ico
        # container. Going above this would require LANCZOS-upscaling
        # EXISTING (visibly blurry vs NEW). 256 keeps both panels at
        # exact-pixel resolution: EXISTING is a direct read of the .ico's
        # 256 frame, NEW is a clean downscale from the high-res video frame.
        MAX_SIDE = self.px(256)
        side_max = max(80, min((cw - margin * 2 - gap) // 2,
                                ch - label_h - label_gap - ts_h - ts_gap - margin,
                                MAX_SIDE))
        sz = side_max
        # Build the NEW side: rounded-cropped square of the video frame.
        try:
            new_full = Image.open(frame_path).convert("RGB")
        except Exception:
            new_full = Image.new("RGB", (sz, sz), (40, 40, 46))
        new_icon = self._make_rounded_square(new_full, sz)
        # Live speed-bubble preview on the NEW panel (this IS the icon
        # shape, so the bubble lands exactly where Explorer will show it).
        sb_stats = self._single_sb_stats()
        if sb_stats:
            try:
                _draw_speed_bubble(
                    new_icon, sb_stats,
                    include_actions=bool(self._sb_actions.get()))
            except Exception:
                pass
        # Build the EXISTING side.
        #
        # The .ico bakes a fixed-size 256-px frame (or smaller) which was
        # itself downsampled by ImageMagick from the high-res source. Using
        # that as our source means TWO downsample passes by the time we
        # display: (video → 256 in the .ico) + (256 → sz in PIL) = visibly
        # softer than NEW, which is one pass (video → sz).
        #
        # When we have the hidden source-frame sidecar saved next to the
        # .ico (every icon generated by a recent build has one), render
        # EXISTING from that PNG using the SAME pipeline NEW uses. One
        # LANCZOS pass each → EXISTING matches NEW in sharpness.
        #
        # Fall back to reading the .ico for legacy folders that pre-date
        # the sidecar feature.
        existing_icon = None
        ex_src_path   = os.path.join(os.path.dirname(ico_path),
                                      SOURCE_FRAME_FILENAME)
        if os.path.exists(ex_src_path):
            try:
                ex_full = Image.open(ex_src_path).convert("RGB")
                existing_icon = self._make_rounded_square(ex_full, sz)
            except Exception:
                existing_icon = None
        if existing_icon is None:
            try:
                ex_img  = Image.open(ico_path)
                biggest = None
                try:
                    if hasattr(ex_img, "ico") and getattr(ex_img.ico, "sizes", None):
                        sizes = sorted(ex_img.ico.sizes(),
                                       key=lambda s: s[0] * s[1],
                                       reverse=True)
                        if sizes:
                            biggest = ex_img.ico.getimage(sizes[0])
                except Exception: pass
                if biggest is None:
                    biggest = ex_img
                biggest = biggest.convert("RGBA")
                if biggest.size == (sz, sz):
                    existing_icon = biggest
                else:
                    existing_icon = biggest.resize((sz, sz), Image.LANCZOS)
            except Exception:
                existing_icon = Image.new("RGBA", (sz, sz), (40, 40, 46, 255))

        # Convert both to PhotoImage and stash refs so they don't GC away.
        self._compare_imgs = [
            ImageTk.PhotoImage(new_icon),
            ImageTk.PhotoImage(existing_icon),
        ]

        # Read EXISTING's source-frame timestamp from PNG metadata if the
        # sidecar exists (same path we resolved above for the high-quality
        # render). None means we don't know — display "—" in that case.
        ex_t = _read_source_time(ex_src_path)

        # Layout: two centred icons with labels above + timestamp pill below.
        # `block_h` accounts for label_h + label_gap (space between label
        # and icon) + sz + ts_gap + ts_h, all centered vertically inside
        # the preview canvas.
        total_w  = sz * 2 + gap
        x0       = (cw - total_w) // 2
        x_new    = x0
        x_ex     = x0 + sz + gap
        block_h  = label_h + label_gap + sz + ts_gap + ts_h
        y_label  = (ch - block_h) // 2
        y_img    = y_label + label_h + label_gap
        y_ts     = y_img  + sz + ts_gap

        self._preview.delete("all")
        # Header labels — NEW (teal) and EXISTING (purple). Bumped to 11pt
        # bold so they read as headers; positioned at the TOP of the label
        # area (anchor="n") instead of vertically centered, which lifts them
        # higher above the icon and gives more breathing room.
        self._preview.create_text(x_new + sz // 2, y_label,
                                   text="NEW", font=self.font(11, True),
                                   fill=C["teal"], anchor="n")
        self._preview.create_text(x_ex + sz // 2, y_label,
                                   text="EXISTING", font=self.font(11, True),
                                   fill=C["purple"], anchor="n")
        # Side images
        self._preview.create_image(x_new, y_img,
                                    image=self._compare_imgs[0], anchor="nw")
        self._preview.create_image(x_ex, y_img,
                                    image=self._compare_imgs[1], anchor="nw")
        # Centered timestamp pills below each panel — rounded background
        # with the panel's accent color, monospace text on top.
        self._draw_compare_ts_pill(x_new + sz // 2, y_ts + ts_h // 2,
                                    self._fmt_time(t), C["teal"])
        ex_label = self._fmt_time(ex_t) if ex_t is not None else "—"
        self._draw_compare_ts_pill(x_ex + sz // 2, y_ts + ts_h // 2,
                                    ex_label, C["purple"])

        # Update _disp_* so _redraw_crop targets the NEW side correctly.
        # We pretend the NEW square IS the displayed image area for crop-overlay
        # purposes (the rounded-square preview already represents the final
        # icon shape, so a crop overlay would be redundant — but keep the fields
        # populated so _redraw_crop doesn't blow up).
        self._last_dims = (sz, sz)
        self._disp_w, self._disp_h = sz, sz
        self._disp_x, self._disp_y = x_new, y_img
        self._scale = 1.0
        # Crop overlay is NOT redrawn in compare mode — the rounded shape is
        # already visible in the icon itself, an overlay would be noisy.

    def _draw_compare_ts_pill(self, cx, cy, text, accent_color):
        """Render a rounded-rect pill centered at (cx, cy) on the preview
        canvas. The pill bg AND its text are baked into one PIL image so
        the text stays crisp (Tk Canvas text overlaid on a stretched image
        was rendering pixely on Windows).

        Implementation notes:
          • The whole pill is rendered at 3× then downsampled with LANCZOS
            (supersampling) — that gives the rounded corners + the digit
            anti-aliasing a noticeably smoother edge than rendering at 1×.
          • Font size bumped up so the timestamp is comfortably readable
            without leaning in.
          • A subtle inner darker outline ring gives the pill a defined
            edge instead of fading into the canvas bg.

        Falls back to Tk text drawing if the FreeType lookup fails."""
        # ── Resolve a bold mono font for the digits ──
        # Cascadia Mono Bold (preferred — modern, geometric, ships with
        # Win 10/11), then Consolas Bold as a guaranteed fallback.
        size_px = max(14, int(15 * self.scale))   # bumped from ~11 → ~15
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        SS = 3   # supersample factor for crisp rounded edges
        font = None
        for fn in ("CascadiaMono-Bold.ttf", "CascadiaCode-Bold.otf",
                   "consolab.ttf"):
            try:
                font = ImageFont.truetype(os.path.join(win_fonts, fn),
                                           size_px * SS)
                break
            except Exception: continue
        if font is None:
            try: font = ImageFont.load_default()
            except Exception: font = None

        # ── Measure text via the actual (supersampled) font ──
        try:
            bbox = font.getbbox(text)
        except Exception:
            bbox = (0, 0, len(text) * size_px * SS // 2, size_px * SS)
        text_w = max(1, bbox[2] - bbox[0])
        text_h = max(1, bbox[3] - bbox[1])
        pad_x  = self.px(16) * SS
        pad_y  = self.px(7)  * SS
        big_w  = text_w + pad_x * 2
        big_h  = max(self.px(26) * SS, text_h + pad_y * 2)
        # Final on-screen size (after downsample)
        pill_w = max(1, big_w // SS)
        pill_h = max(1, big_h // SS)

        # ── Render pill bg + outline + text at SS× into one image ──
        try:
            big = Image.new("RGBA", (big_w, big_h), (0, 0, 0, 0))
            d   = ImageDraw.Draw(big)
            bg_rgba = self._hex_rgba_static(accent_color, 255)
            # Fill
            d.rounded_rectangle([0, 0, big_w - 1, big_h - 1],
                                 radius=big_h // 2, fill=bg_rgba)
            # Subtle 1px (post-downsample) darker outline for definition.
            outline_rgba = (0, 0, 0, 90)
            d.rounded_rectangle([0, 0, big_w - 1, big_h - 1],
                                 radius=big_h // 2,
                                 outline=outline_rgba, width=SS)
            # Center text inside pill, accounting for the bbox origin
            # (FreeType bbox starts at (offset_x, offset_y), not 0,0).
            tx = (big_w - text_w) // 2 - bbox[0]
            ty = (big_h - text_h) // 2 - bbox[1]
            fg_rgba = self._hex_rgba_static(self._readable_fg(accent_color), 255)
            try:
                d.text((tx, ty), text, fill=fg_rgba, font=font)
            except Exception: pass
            # Downsample with LANCZOS for smooth edges.
            img = big.resize((pill_w, pill_h), Image.LANCZOS)
            ph = ImageTk.PhotoImage(img)
            self._compare_imgs.append(ph)  # keep ref so PhotoImage doesn't GC
            self._preview.create_image(cx - pill_w // 2,
                                        cy - pill_h // 2,
                                        image=ph, anchor="nw")
        except Exception:
            # PIL pipeline failed — fall back to Tk shapes/text. Less
            # pretty but better than no pill at all.
            self._preview.create_rectangle(cx - pill_w // 2, cy - pill_h // 2,
                                            cx + pill_w // 2, cy + pill_h // 2,
                                            fill=accent_color, outline="")
            self._preview.create_text(cx, cy, text=text,
                                       font=(MONO_FONT, size_px, "bold"),
                                       fill=self._readable_fg(accent_color))

    def _make_rounded_square(self, src, size):
        """Center-crop `src` to a square, resize to (size, size), then mask
        with rounded corners so it visually previews as the final icon shape.
        Returns an RGBA Image.

        VR-aware: if `src` is a stereoscopic SBS/OU frame it's first
        restricted to one eye so previews match the de-VR'd icon (instead
        of showing the doubled "split" image).

        The mask is built at 4× and the whole thing downsampled with LANCZOS
        so the rounded corner is anti-aliased instead of a hard pixel
        stair-step (the old 1× binary mask is what made previews look
        'pixelly' along the curve)."""
        try:
            SS  = 4
            big = max(1, size * SS)
            # De-VR: restrict to a single eye when the frame is stereoscopic.
            try:
                vr = _detect_vr_region_img(src)
                if vr is not None:
                    src = src.crop((vr[0], vr[1],
                                    vr[0] + vr[2], vr[1] + vr[3]))
            except Exception:
                pass
            ow, oh = src.size
            s = min(ow, oh)
            l = (ow - s) // 2
            tp = (oh - s) // 2
            sq = src.crop((l, tp, l + s, tp + s))
            sq = sq.resize((big, big), Image.LANCZOS).convert("RGBA")
            mask = Image.new("L", (big, big), 0)
            md = ImageDraw.Draw(mask)
            r = big // 5
            md.rounded_rectangle([0, 0, big - 1, big - 1], radius=r, fill=255)
            out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            out.paste(sq, (0, 0), mask)
            return out.resize((size, size), Image.LANCZOS)
        except Exception:
            return Image.new("RGBA", (size, size), (40, 40, 46, 255))

    def _redraw_crop(self):
        """Draw the rounded crop overlay — dim region also matches the rounded
        shape (the four corners between the square and the rounded mask are dim
        too, so the overlay accurately previews the actual icon mask)."""
        if not hasattr(self, "_preview"): return
        self._preview.delete("crop_overlay")
        if not self._show_crop.get(): return
        if not hasattr(self, "_disp_w") or self._last_dims is None: return
        ow, oh = self._last_dims
        s = min(ow, oh)
        cx = (ow - s) // 2; cy = (oh - s) // 2
        rad = s // 5; sc = self._scale
        x0 = self._disp_x + int(cx * sc); y0 = self._disp_y + int(cy * sc)
        x1 = self._disp_x + int((cx + s) * sc); y1 = self._disp_y + int((cy + s) * sc)
        r = int(rad * sc)
        dw, dh = self._disp_w, self._disp_h; dx, dy = self._disp_x, self._disp_y

        cw = max(1, self._preview.winfo_width())
        ch = max(1, self._preview.winfo_height())

        # Build a single RGBA overlay: dim the entire visible image area, then
        # punch out a rounded-rectangle hole exactly where the icon will live.
        overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        # 1) dim the visible image rectangle
        d.rectangle([dx, dy, dx + dw - 1, dy + dh - 1], fill=(0, 0, 0, 140))
        # 2) clear (punch out) the rounded crop area — pixels become transparent
        d.rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=r, fill=(0, 0, 0, 0))
        # 3) draw the colored ring on top of the cleared area
        teal = C["teal"].lstrip("#")
        rgb  = (int(teal[0:2], 16), int(teal[2:4], 16), int(teal[4:6], 16))
        d.rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=r,
                            outline=rgb + (255,), width=2)

        self._crop_overlay_img = ImageTk.PhotoImage(overlay)
        self._preview.create_image(0, 0, image=self._crop_overlay_img,
                                    anchor="nw", tags="crop_overlay")

    def _cx(self):
        w = self._preview.winfo_width()  if hasattr(self, "_preview") else 0
        return w // 2 if w > 1 else 380
    def _cy(self):
        h = self._preview.winfo_height() if hasattr(self, "_preview") else 0
        return h // 2 if h > 1 else 200

    @staticmethod
    def _fmt_time(s):
        s = int(s); h, m, ss = s // 3600, (s % 3600) // 60, s % 60
        return f"{h}:{m:02d}:{ss:02d}" if h else f"{m}:{ss:02d}"

    def _start_single(self):
        if self._single_running:
            self._append_log("⚠  Single is already running", "warn"); return
        folder = self._folder_single_var.get().strip().strip('"')
        if not folder or not os.path.isdir(folder):
            self._append_log("✗  Pick a valid folder first", "err"); return
        ffmpeg, magick, ffprobe = self._tool_paths()
        if not (ffmpeg and magick): return
        self._single_running = True
        self._update_status()
        if hasattr(self, "_single_run_b") and self._single_run_b.winfo_exists():
            self._single_run_b.config(text="⏳  Working…", bg=C["neutral"])
        threading.Thread(target=self._single_worker,
                         args=(folder, ffmpeg, ffprobe, magick,
                               self._frame_time if self._frame_mode.get() == "manual" else None),
                         daemon=True).start()

    def _single_worker(self, folder, ffmpeg, ffprobe, magick, frame_time):
        name = os.path.basename(folder) or folder
        self.after(0, self._append_log, f"▸  {name}", "head")
        # Single mode = always overwrite (skip_existing=False)
        save_alts   = self.cfg.get("save_alternates", True)
        sb_enabled  = bool(self.cfg.get("speed_bubble_enabled", False))
        sb_actions  = bool(self.cfg.get("speed_bubble_actions", False))
        result, _final, _reason = process_folder(
            folder, ffmpeg, magick, ffprobe,
            lambda m, t="": self.after(0, self._append_log, m, t),
            skip_existing=False, frame_time=frame_time,
            save_alternates=save_alts,
            add_speed_bubble=sb_enabled,
            speed_bubble_actions=sb_actions,
            vr_crop=self.cfg.get("vr_auto_crop", True))
        self.after(0, self._single_finish, result)

    def _single_finish(self, result):
        self._single_processed.set(str(int(self._single_processed.get()) + 1))
        if result == "ok":
            self._single_ok.set(str(int(self._single_ok.get()) + 1))
            self._append_log("✓  Done — restart Explorer if icon doesn't appear", "ok")
        elif result == "err":
            self._single_err.set(str(int(self._single_err.get()) + 1))
            self._append_log("✗  Failed", "err")
        else:
            self._append_log("⚪  Skipped", "skip")
        self._single_running = False
        if hasattr(self, "_single_run_b") and self._single_run_b.winfo_exists():
            self._single_run_b.config(text="▶  Process Folder", bg=C["green"])
        # New icon means a new alternate was archived — refresh the count.
        self._refresh_others_btn()
        # flash a 3-second "✓ Single Done" green status, then revert
        self._flash_done("Single", ok=(result == "ok"))

    # ═════════════════════════════════════════════════════════════════
    #  BATCH TAB — multi-folder queue with per-row rename + color tint
    # ═════════════════════════════════════════════════════════════════
    def _tab_batch(self):
        f = self._content
        pad = self.px(18)
        # ── Header (icon + cool PIL-rendered title, no description text,
        #           folder-count info chip on the right) ──
        hdr = tk.Frame(f, bg=C["bg"]); hdr.pack(fill="x", padx=pad, pady=(pad, self.px(6)))
        hdr_accent = C["orange"]
        hdr_ic_sz  = self.px(28)
        hdr_ic = self._build_stack_icon_image(size_px=hdr_ic_sz, color=hdr_accent)
        if hdr_ic is not None:
            self._tool_imgs.append(hdr_ic)
            tk.Label(hdr, image=hdr_ic, bg=C["bg"]).pack(side="left",
                                                          padx=(0, self.px(10)))
        hdr_title_sz = max(18, int(22 * self.scale))
        title_img = self._render_tab_title_image("BATCH", hdr_accent,
                                                  size_px=hdr_title_sz)
        if title_img is not None:
            self._tool_imgs.append(title_img)
            tk.Label(hdr, image=title_img, bg=C["bg"]).pack(side="left")
        else:
            tk.Label(hdr, text="BATCH", font=self.font(15, True),
                     bg=C["bg"], fg=hdr_accent).pack(side="left")
        # Folder count lives in the header as info (not a button) — small
        # chip on the right edge so the user always sees the queue size.
        self._batch_count_lbl = tk.Label(hdr, text=f"{len(self._batch_queue)} FOLDERS",
                                          font=self.font(9, True),
                                          bg=C["bg3"], fg=C["text2"],
                                          padx=self.px(10), pady=self.px(3))
        self._batch_count_lbl.pack(side="right")
        tk.Frame(f, bg=C["orange"], height=2).pack(fill="x", padx=pad, pady=(self.px(8), 0))

        # ── Add-folder row (path + ADD + BROWSE + CLEAR) ──
        addrow = tk.Frame(f, bg=C["bg"]); addrow.pack(fill="x", padx=pad,
                                                       pady=(self.px(12), self.px(6)))
        self._batch_input = tk.StringVar()
        # Field-style wrap — no icon inside, just the entry. Single 1-px
        # crisp outline (sharper than the original 2-px soft border); flips
        # to teal while the entry has focus so the user sees the active state.
        # Explicit pixel height + pack_propagate(False) makes the box exactly
        # as tall as the ADD button regardless of font-metric differences
        # between mono (entry) and sans (button).
        ent_wrap = tk.Frame(addrow, bg=C["bg3"],
                             highlightbackground=C["text3"],
                             highlightthickness=1, bd=0)
        ent_wrap.pack(side="left", fill="x", expand=True)
        e = tk.Entry(ent_wrap, textvariable=self._batch_input,
                     font=self.mono(10), bg=C["bg3"], fg=C["text"],
                     insertbackground=C["teal"],
                     bd=0, highlightthickness=0, relief="flat")
        e.pack(side="left", fill="both", expand=True,
                padx=(self.px(10), self.px(10)))
        e.bind("<Return>", lambda ev: self._batch_add_from_entry())
        # Focus ring — outline picks up the teal accent while the entry is
        # active so the field reads as "selected" without ballooning in size.
        e.bind("<FocusIn>",
                lambda ev: ent_wrap.config(highlightbackground=C["teal"]))
        e.bind("<FocusOut>",
                lambda ev: ent_wrap.config(highlightbackground=C["text3"]))
        # All top buttons share this spec → identical width + height
        # plus a sharp 1px dark outline so they read as proper buttons.
        BSPEC = dict(font=self.font(10, True), padx=self.px(8), pady=self.px(6),
                     width=10,
                     highlightbackground=C["bg"], highlightthickness=1)
        add_b = self._make_pill(addrow, "+ ADD", C["teal"], C["bg"],
                                 C["teal_dim"], C["bg"], self._batch_add_from_entry,
                                 **BSPEC)
        add_b.pack(side="left", padx=(self.px(8), 0))
        br_b = self._make_pill(addrow, "BROWSE", C["blue"], C["bg"],
                                C["blue_dim"], C["bg"], self._batch_browse_add,
                                **BSPEC)
        br_b.pack(side="left", padx=(self.px(6), 0))
        # CLEAR removed — clearing the whole queue now lives in the
        # right-click row menu ("Clear entire queue…").
        # Once the buttons have been laid out, lock the entry wrapper's
        # height to the ADD button's actual requested height. This eliminates
        # any visual mismatch coming from mono vs sans font metrics.
        def _sync_entry_height(_wrap=ent_wrap, _btn=add_b):
            try:
                _btn.update_idletasks()
                h = _btn.winfo_reqheight()
                if h > 0:
                    _wrap.config(height=h)
                    _wrap.pack_propagate(False)
            except Exception: pass
        self.after(0, _sync_entry_height)

        # ── Toggles (sliding ON/OFF) ──
        opts = tk.Frame(f, bg=C["bg"]); opts.pack(fill="x", padx=pad, pady=(self.px(2), self.px(6)))

        # Skip-existing toggle (sliding segmented)
        tk.Label(opts, text="SKIP EXISTING", font=self.font(9, True), bg=C["bg"],
                 fg=C["text"]).pack(side="left", padx=(0, self.px(8)))
        skip_seg = self._build_segmented(
            opts, [(True, "ON"), (False, "OFF")],
            value=self.cfg.get("skip_existing", True),
            callback=self._set_skip,
            width=self.px(120), height=self.px(34),
            pill_colors=[C["green"], C["red"]])
        skip_seg["wrapper"].pack(side="left")

        # Auto-split toggle (sliding segmented) + tooltip
        autosplit_lbl = tk.Label(opts, text="    AUTO-SPLIT VIDEOS",
                                  font=self.font(9, True),
                                  bg=C["bg"], fg=C["text"], cursor="question_arrow")
        autosplit_lbl.pack(side="left", padx=(self.px(16), self.px(8)))
        self._tooltip(autosplit_lbl,
            "If a folder contains loose video files (not in subfolders),\n"
            "create one subfolder per video named after the video file\n"
            "(e.g. movie.mp4 → movie/movie.mp4) before generating icons.\n\n"
            "Useful when you have a flat folder of videos and want each\n"
            "to become its own icon-stamped folder in one pass.")
        split_seg = self._build_segmented(
            opts, [(True, "ON"), (False, "OFF")],
            value=self.cfg.get("auto_split_videos", True),
            callback=self._set_split,
            width=self.px(120), height=self.px(34),
            pill_colors=[C["green"], C["red"]])
        split_seg["wrapper"].pack(side="left")

        tk.Frame(f, bg=C["border"], height=1).pack(fill="x", padx=pad, pady=(self.px(4), 0))

        # ── Folder list (scrollable) ──
        canvas_wrap = tk.Frame(f, bg=C["bg"]); canvas_wrap.pack(fill="both", expand=True,
                                                                 padx=pad, pady=self.px(8))
        self._batch_canvas = tk.Canvas(canvas_wrap, bg=C["bg"], bd=0, highlightthickness=0)
        self._batch_canvas.pack(side="left", fill="both", expand=True)
        # No visible scrollbar — mouse-wheel handles scrolling via the
        # binding below. We still configure scrollregion through <Configure>
        # so the canvas itself knows the content extent.
        self._batch_inner = tk.Frame(self._batch_canvas, bg=C["bg"])
        self._batch_inner_id = self._batch_canvas.create_window(
            (0, 0), window=self._batch_inner, anchor="nw")
        self._batch_inner.bind("<Configure>", lambda e: self._batch_canvas.config(
            scrollregion=self._batch_canvas.bbox("all")))
        self._batch_canvas.bind("<Configure>", lambda e: self._batch_canvas.itemconfig(
            self._batch_inner_id, width=e.width))
        self._batch_canvas.bind_all("<MouseWheel>", self._batch_on_wheel)
        self._render_batch_queue()

        # ── Progress bar with % overlay (hidden when idle) ──
        # Only packed while a batch (or a Change-Style/Strip/etc operation)
        # is actually running. _batch_tick / _batch_finish handle showing
        # and hiding it. Created here but pack happens in _show_batch_track.
        track_h = self.px(22)
        self._batch_track = tk.Canvas(f, height=track_h, bg=C["bg3"],
                                       bd=0, highlightthickness=0)
        # NOTE: no .pack() here — start hidden.
        self._batch_track_padding = (pad, self.px(4))   # remember pack args
        self._batch_pbar_id = self._batch_track.create_rectangle(
            0, 0, 0, track_h, fill=C["teal"], outline="")
        self._batch_pbar_text = self._batch_track.create_text(
            0, track_h // 2, text="0%   (0 / 0)",
            font=self.font(9, True), fill=C["text"])
        self._batch_track.bind("<Configure>", lambda e: self._batch_track.coords(
            self._batch_pbar_text, e.width // 2, e.height // 2))
        # If a batch is mid-flight when this tab gets re-built (user
        # switched away and back), surface the bar immediately.
        if self._batch_running:
            self._show_batch_track()

        # ── Run button + counters ──
        brow = tk.Frame(f, bg=C["bg"]); brow.pack(fill="x", padx=pad,
                                                  pady=(self.px(10), self.px(14)))
        self._batch_run_b = self._make_pill(
            brow, "▶  Run Batch", C["green"], C["bg"], C["green_dim"], C["bg"],
            self._start_batch,
            font=self.font(10, True), padx=self.px(22), pady=self.px(8))
        self._batch_run_b.pack(side="left")
        # if Batch is currently running (e.g. user switched tabs), keep the busy
        # state visible on the rebuilt button
        if self._batch_running:
            self._batch_run_b.config(text="⏳  Running…", bg=C["neutral"])

        # CHANGE STYLE — opens a confirm + options dialog that operates on
        # every folder currently in the batch queue. Lets the user remove,
        # re-apply, or auto-derive outline colours, or step through each
        # folder's saved alternates without doing a fresh run.
        self._batch_style_b = self._make_pill(
            brow, "✦  Change Style", C["bg3"], C["text"],
            C["purple"], C["bg"],
            self._open_change_style,
            font=self.font(10, True), padx=self.px(18), pady=self.px(8))
        self._batch_style_b.pack(side="left", padx=(self.px(8), 0))

        # ── "PREVIEW" — just the rounded outline shape (no icon image,
        # no box around it). Shows the ring colour the next Run Batch
        # will apply, or the plain default rounded outline when there's
        # no colour tag / outline is off.
        rp_box = tk.Frame(brow, bg=C["bg"])
        rp_box.pack(side="left", padx=(self.px(14), 0))
        tk.Label(rp_box, text="PREVIEW", font=self.font(8, True),
                 bg=C["bg"], fg=C["text3"]).pack(side="left",
                                                  padx=(0, self.px(6)))
        rp_sz = self.px(44)
        self._batch_run_preview_cv = tk.Canvas(
            rp_box, width=rp_sz, height=rp_sz, bg=C["bg"], bd=0,
            highlightthickness=0)            # no thin box around it
        self._batch_run_preview_cv.pack(side="left")
        self._batch_run_preview_sz = rp_sz
        self._update_batch_run_preview()

        self._batch_done_v    = tk.StringVar(value="0")
        self._batch_skipped_v = tk.StringVar(value="0")
        self._batch_errors_v  = tk.StringVar(value="0")
        cnt = tk.Frame(brow, bg=C["bg"]); cnt.pack(side="right")
        for label, var, col in [("DONE",    self._batch_done_v,    C["green"]),
                                 ("SKIPPED", self._batch_skipped_v, C["text2"]),
                                 ("ERRORS",  self._batch_errors_v,  C["red"])]:
            f2 = tk.Frame(cnt, bg=C["bg"]); f2.pack(side="left", padx=(self.px(14), 0))
            tk.Label(f2, textvariable=var, font=self.font(14, True),
                     bg=C["bg"], fg=col).pack()
            tk.Label(f2, text=label, font=self.font(8, True), bg=C["bg"],
                     fg=C["text2"]).pack()

    # ── Batch queue management ───────────────────────────────────────
    def _batch_on_wheel(self, e):
        if self._tab != "batch": return
        try: self._batch_canvas.yview_scroll(int(-1 * (e.delta // 120)), "units")
        except Exception: pass

    def _batch_browse_add(self):
        d = filedialog.askdirectory(initialdir=os.path.expanduser("~"))
        if d: self._batch_add(d)

    def _batch_add_from_entry(self):
        p = self._batch_input.get().strip().strip('"')
        if not p: return
        if not os.path.isdir(p):
            self._append_log(f"✗  not a folder: {p}", "err"); return
        self._batch_add(p)
        self._batch_input.set("")

    def _batch_add(self, path):
        path = os.path.abspath(path)
        if any(it["path"] == path for it in self._batch_queue):
            self._append_log(f"⚠  already in queue: {os.path.basename(path)}", "warn")
            return
        self._batch_queue.append({"path": path, "rename": "", "color": None,
                                   "outline_off": False})
        self._save_batch_queue()
        self._render_batch_queue()

    def _batch_remove(self, idx):
        if 0 <= idx < len(self._batch_queue):
            removed = self._batch_queue.pop(idx)
            # Drop any progress state for that path so re-adding doesn't show old counts
            self._batch_row_state.pop(removed.get("path"), None)
            self._save_batch_queue()
            self._render_batch_queue()

    def _batch_clear_queue(self):
        # nothing to do if already empty — no need to nag
        if not self._batch_queue:
            return
        n = len(self._batch_queue)
        if not messagebox.askyesno(
                "ARE YOU SURE?",
                f"Remove all {n} folder{'s' if n != 1 else ''} from the batch queue?\n\n"
                f"This won't delete any files on disk — it just empties the queue."):
            return
        self._batch_queue.clear()
        self._batch_row_state.clear()
        self._save_batch_queue()
        self._render_batch_queue()

    def _save_batch_queue(self):
        self.cfg["batch_queue"] = self._batch_queue
        self._schedule_cfg_save()

    def _set_batch_color(self, idx, color):
        if 0 <= idx < len(self._batch_queue):
            self._batch_queue[idx]["color"] = color
            self._save_batch_queue()
            self._render_batch_queue()

    def _set_batch_rename(self, idx, value):
        if 0 <= idx < len(self._batch_queue):
            self._batch_queue[idx]["rename"] = value.strip()
            self._save_batch_queue()
            self._render_batch_queue()

    def _inline_rename(self, idx, title_lbl, parent_row):
        """Replace the title label with an Entry pre-filled with the current
        rename (or the original name). Commit on Enter / FocusOut, cancel on Esc."""
        if not (0 <= idx < len(self._batch_queue)): return
        item = self._batch_queue[idx]
        cur  = (item.get("rename") or "").strip() or os.path.basename(item["path"])
        bg   = title_lbl.cget("bg")
        # build an Entry where the title_lbl was packed
        entry = tk.Entry(parent_row, font=self.font(11, True),
                         bg=C["bg4"], fg=C["text"], insertbackground=C["teal"],
                         bd=0, highlightthickness=2,
                         highlightbackground=C["teal"], highlightcolor=C["teal"])
        entry.insert(0, cur)
        entry.select_range(0, "end")
        # Hide the title label and pill (re-render restores correct view on commit/cancel)
        for child in parent_row.pack_slaves():
            try: child.pack_forget()
            except Exception: pass
        entry.pack(side="left", fill="x", expand=True, ipady=self.px(2))
        entry.focus_set()
        committed = {"done": False}
        def _commit(_=None):
            if committed["done"]: return
            committed["done"] = True
            new_name = entry.get().strip()
            orig = os.path.basename(item["path"])
            # treat "same as original" or empty as clearing the rename
            self._set_batch_rename(idx, new_name if new_name and new_name != orig else "")
        def _cancel(_=None):
            if committed["done"]: return
            committed["done"] = True
            self._render_batch_queue()
        entry.bind("<Return>",    _commit)
        entry.bind("<FocusOut>",  _commit)
        entry.bind("<Escape>",    _cancel)

    def _batch_row_menu(self, event, idx, title_lbl, parent_row):
        """Right-click context menu on a batch row: Rename / Set color /
        Strip outline (keep frame) / Open / Remove."""
        if not (0 <= idx < len(self._batch_queue)): return
        item = self._batch_queue[idx]
        # relief="flat" + activeborderwidth=0 + borderwidth=0 kill the
        # default raised white chrome Tk draws around the menu and around
        # the highlighted item.
        MENU_KW = dict(tearoff=0, bg=C["bg2"], fg=C["text"],
                       activebackground=C["teal"], activeforeground=C["bg"],
                       bd=0, relief="flat", activeborderwidth=0,
                       borderwidth=0, font=self.font(9, True))
        m = tk.Menu(self, **MENU_KW)
        m.add_command(label="Rename…",
                      command=lambda: self._inline_rename(idx, title_lbl, parent_row))
        if item.get("rename"):
            m.add_command(label="Clear rename",
                          command=lambda: self._set_batch_rename(idx, ""))
        # Color submenu
        sub = tk.Menu(m, **MENU_KW)
        for hex_, name in COLOR_SWATCHES:
            sub.add_command(label=name, command=lambda h=hex_: self._set_batch_color(idx, h))
        m.add_cascade(label="Color", menu=sub)
        m.add_separator()
        # Per-row outline toggle. When ON (the default state), this row's
        # color tag is baked into icons. When OFF, the row keeps its color
        # for organisation but icons get the default plain border. The
        # menu label flips between "Outline OFF" / "Outline ON" based on
        # current state.
        outline_off_now = bool(item.get("outline_off", False))
        m.add_command(
            label=("Turn outline ON for this row" if outline_off_now
                   else "Turn outline OFF for this row"),
            command=lambda: self._toggle_row_outline(idx))
        # Three "rebuild this row's icons in place" actions, all using the
        # saved source frame (no video re-extraction needed for the first
        # two; "Fix outline" re-extracts when source is missing or stale).
        m.add_command(label="Auto-color outline (from frame)",
                      command=lambda: self._autocolor_for_row(idx))
        m.add_command(label="Strip outline (keep frame)",
                      command=lambda: self._strip_outline_for_row(idx))
        m.add_command(label="Fix outline (re-extract from video)",
                      command=lambda: self._fix_outline_for_row(idx))
        m.add_separator()
        m.add_command(label="Open in Explorer",
                      command=lambda: self._open_in_explorer(item.get("path")))
        m.add_separator()
        m.add_command(label="Remove this folder",
                      command=lambda: self._batch_remove(idx))
        m.add_command(label="Clear entire queue…",
                      command=self._batch_clear_queue)
        try:    m.tk_popup(event.x_root, event.y_root)
        finally: m.grab_release()

    # ─── Change Style — bulk restyle for the entire batch queue ────────
    def _get_preview_sample_image_path(self):
        """Synthesize (once) a polished sample image used by the Change
        Style preview thumbnails. Cached as a temp PNG on `self`.

        Image style — diagonal 4-corner bilinear gradient (cool purple TL
        → warm gold BR) plus a soft sun glow in the upper-right. Built
        via two 1-row horizontal gradients composited with PIL's built-in
        linear gradient mask, which is fast (~512 putpixel calls + one
        composite) and gives a smooth bilinear blend without numpy.

        Why this is good for the Change Style previews:
          • Diagonal blend ensures the rounded crop is visible at all 4
            corners (no single color floods a corner away)
          • Strong warm dominant → Auto-color picks something meaningful
            (golden orange rather than near-grey)
          • Sun glow gives the image a recognisable "scene" feel rather
            than a flat ramp, so the previews look like actual frames
          • Consistent across runs regardless of what's in the queue."""
        existing = getattr(self, "_preview_sample_path", None)
        if existing and os.path.exists(existing):
            return existing
        sz = 256
        # Four corner colours — cool→warm sweep across the diagonal.
        tl = (44,  30,  100)   # deep purple top-left
        tr = (215, 75,  150)   # vibrant magenta top-right
        bl = (235, 130, 70)    # warm coral bottom-left
        br = (255, 200, 95)    # golden yellow bottom-right

        # Build the top and bottom horizontal gradient strips (1 row each).
        def _hgrad_row(left, right):
            row = Image.new("RGB", (sz, 1))
            for x in range(sz):
                fx = x / (sz - 1)
                row.putpixel((x, 0), (
                    int(left[0] + (right[0] - left[0]) * fx),
                    int(left[1] + (right[1] - left[1]) * fx),
                    int(left[2] + (right[2] - left[2]) * fx)))
            return row.resize((sz, sz), Image.NEAREST)
        top_full = _hgrad_row(tl, tr)
        bot_full = _hgrad_row(bl, br)

        # Vertical blend mask. PIL's linear_gradient("L") is a 256-row
        # ramp 0..255 — exactly what we need.
        mask = Image.linear_gradient("L").resize((sz, sz))
        img  = Image.composite(bot_full, top_full, mask).convert("RGBA")

        # Soft sun glow at the upper-right — stacks of decreasing alpha
        # circles produce a smooth radial fall-off.
        glow = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        gd   = ImageDraw.Draw(glow)
        gx, gy = int(sz * 0.72), int(sz * 0.30)
        for rad in range(90, 8, -2):
            alpha = max(0, 35 - (rad - 8) // 4)
            if alpha:
                gd.ellipse([gx - rad, gy - rad, gx + rad, gy + rad],
                           fill=(255, 235, 200, alpha))
        img.alpha_composite(glow)
        img = img.convert("RGB")

        # v2 filename so any stale cached gradient from the previous
        # implementation is bypassed automatically.
        tmp = os.path.join(tempfile.gettempdir(),
                            "_icons_change_style_sample_v2.png")
        try:
            img.save(tmp, "PNG")
        except Exception:
            tmp = None
        self._preview_sample_path = tmp
        return tmp

    def _pick_sample_color_from_queue(self):
        """First non-empty color tag in the batch queue, used by the
        re-apply / speed-add preview to show a ring color that matches
        what the user actually tagged folders with. None if no row has
        a color set — caller falls back to a sensible default."""
        for entry in self._batch_queue:
            c = entry.get("color")
            if c: return c
        return None

    def _render_style_preview(self, frame_path, mode, sz, tint_hex=None):
        """Build a thumbnail PhotoImage previewing what the icon will look
        like after a given Change-Style operation. Used in the dialog so the
        user can see the result of each action without committing to it.

        mode ∈ {'strip', 'reapply', 'autocolor', 'alts'}.
        `frame_path` is a saved source PNG (or any RGB image). `tint_hex` is
        only used by mode='reapply' — caller passes the row's color tag.
        Returns None if rendering fails."""
        try:
            if mode == "alts":
                # Three overlapping miniature icons to communicate
                # "browse multiple variants per folder".
                tile = max(sz // 2, 32)
                src = Image.open(frame_path).convert("RGB")
                base = self._make_rounded_square(src, tile)
                img  = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
                # Cool→warm tints distinguish each layer so it reads as a
                # stack instead of identical icons stacked on themselves.
                tints = [C["yellow"], C["purple"], C["teal"]]
                offsets = [(sz - tile, 0),
                           ((sz - tile) // 2, (sz - tile) // 2),
                           (0, sz - tile)]
                for (ox, oy), tint in zip(offsets, tints):
                    layer = base.copy()
                    d = ImageDraw.Draw(layer)
                    sw = max(2, tile // 30)
                    r, g, b = self._hex_rgb(tint)
                    rad = tile // 5
                    # Path radius shrunk by sw/2 so the ring's outer edge
                    # aligns with the rounded body — same geometry trick
                    # used in make_icon_from_frame, prevents the corners
                    # from bleeding outside the icon shape.
                    path_rad = max(1, rad - sw // 2)
                    d.rounded_rectangle(
                        [sw // 2, sw // 2, tile - 1 - sw // 2, tile - 1 - sw // 2],
                        radius=path_rad, outline=(r, g, b, 255), width=sw)
                    img.alpha_composite(layer, (ox, oy))
                return ImageTk.PhotoImage(img)

            # All other modes: single rounded-square icon, optionally ringed.
            src  = Image.open(frame_path).convert("RGB")
            icon = self._make_rounded_square(src, sz)   # smooth AA corners
            ring_hex = None
            if mode == "reapply":
                ring_hex = tint_hex  # may be None → preview with no ring
            elif mode == "autocolor":
                ring_hex = self._dominant_color_from_image(frame_path)
            elif mode == "speed_add":
                # Same body styling as Re-apply (use the row's color tag),
                # plus the speed bubble is layered on top below.
                ring_hex = tint_hex
            # mode == 'strip' → no ring
            if ring_hex:
                # Draw the ring on a 4× transparent layer and downsample —
                # a ring drawn directly at the target size looked pixelly
                # and its aliased edge let the image "leak" past the curve.
                # Compositing a supersampled ring whose OUTER edge is
                # exactly at the body radius covers the boundary cleanly.
                SS   = 4
                big  = sz * SS
                rl   = Image.new("RGBA", (big, big), (0, 0, 0, 0))
                rd   = ImageDraw.Draw(rl)
                sw   = max(SS * 2, big // 26)
                rad  = big // 5
                path_rad = max(1, rad - sw // 2)
                r, g, b  = self._hex_rgb(ring_hex)
                rd.rounded_rectangle(
                    [sw // 2, sw // 2, big - 1 - sw // 2, big - 1 - sw // 2],
                    radius=path_rad, outline=(r, g, b, 255), width=sw)
                icon.alpha_composite(rl.resize((sz, sz), Image.LANCZOS))
            # speed_add: layer a real (or example) speed bubble onto the
            # preview so the user can see what the result will look like.
            if mode == "speed_add":
                # Try to find a real funscript in the queue first so the
                # preview shows a TRUE speed; fall back to a sample value
                # if none exists in the queue yet.
                preview_stats = None
                try:
                    for entry in self._batch_queue:
                        p = entry.get("path")
                        if not p: continue
                        s = _funscript_stats(p)
                        if s is not None:
                            preview_stats = s; break
                except Exception: pass
                if preview_stats is None:
                    preview_stats = {"speed": 85, "actions": 1200,
                                     "duration_s": 600}
                _draw_speed_bubble(icon, preview_stats,
                                    include_actions=bool(
                                        self.cfg.get("speed_bubble_actions",
                                                     False)))
            return ImageTk.PhotoImage(icon)
        except Exception:
            return None

    def _open_change_style(self):
        """Open the bulk-restyle options dialog. Clicking the button goes
        straight here — no "are you sure?" prompt up front; the per-action
        confirm inside the dialog is the only gating. The dialog offers
        four operations on every folder in the queue:
          • Strip outlines           — remove the colored ring, keep frame.
          • Re-apply outlines        — bake the row's color tag in (or
                                        clear if no tag).
          • Auto-color outlines      — sample a dominant color from each
                                        folder's source frame and use it.
          • Pick alternates per row  — step through each folder, choose
                                        which saved alt to make active.

        Each option card shows a live preview thumbnail of what the icon
        will look like afterwards, rendered from the first queued folder
        that has a saved source-frame sidecar."""
        if self._batch_running:
            messagebox.showwarning("Batch running",
                "Wait for the current batch to finish before changing styles.",
                parent=self)
            return
        if not self._batch_queue:
            messagebox.showinfo("Empty queue",
                "Add folders to the batch queue first.", parent=self)
            return
        n = len(self._batch_queue)

        # ── Options dialog ──
        win = tk.Toplevel(self)
        # Hidden until it's fully built AND positioned — otherwise the WM
        # flashes it at its default spot (top-left) and the auto-fit then
        # visibly jumps it to centre. We deiconify() once, already centred.
        win.withdraw()
        win.title("Change icon style")
        win.configure(bg=C["bg"])
        win.transient(self)
        try: win.iconbitmap(APP_ICO)
        except Exception: pass
        # Provisional size — the real height is computed AFTER all cards
        # are built (see the place-and-show block at the end of this
        # method) so the dialog always opens exactly tall enough to show
        # every option without the user having to drag it bigger.
        sw = max(820, int(self.winfo_width() * 0.60))
        sh = max(700, int(self.winfo_height() * 0.80))
        win.geometry(f"{sw}x{sh}")
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            v = ctypes.c_int(1)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(v), 4) == 0:
                    break
        except Exception: pass

        pad = self.px(20)
        hdr = tk.Frame(win, bg=C["bg"]); hdr.pack(fill="x", padx=pad,
                                                   pady=(pad, self.px(6)))
        tk.Label(hdr, text="Pick an action", font=self.font(13, True),
                 bg=C["bg"], fg=C["accent"]).pack(side="left")
        tk.Label(hdr, text=f"applies to all {n} folder{'s' if n != 1 else ''} in the queue",
                 font=self.font(9), bg=C["bg"], fg=C["text3"]
                 ).pack(side="left", padx=(self.px(10), 0))
        tk.Frame(win, bg=C["border"], height=1).pack(fill="x", padx=pad)

        body = tk.Frame(win, bg=C["bg"]); body.pack(fill="both", expand=True,
                                                     padx=pad, pady=self.px(12))

        # Use a synthesized sample image as the preview source so every
        # Change Style preview looks polished + has rich colors for
        # Auto-color to sample, regardless of what's in the user's queue.
        # The ring color (for re-apply / speed-add) still pulls from the
        # queue's first color tag when set — that way the preview reflects
        # the user's actual tagging choice.
        sample_src   = self._get_preview_sample_image_path()
        sample_color = self._pick_sample_color_from_queue()
        # Half-width paired cards wrap their descriptions into more lines,
        # so keep the preview compact to hold the overall dialog height
        # down (still auto-fit + clamped at the end).
        prev_sz = self.px(50)
        # Keep PhotoImage refs alive for the lifetime of the dialog so the
        # thumbnails don't blank out when Python GC's the locals.
        win._preview_imgs = []

        # ── Sectioned layout. Each section has an ALL-CAPS title + colour
        # rule, then either a side-by-side PAIR of cards or a single
        # full-width card. Sections:
        #   OUTLINES     → [Apply outlines | Strip outline]
        #   AUTO COLOR   → [Auto-color]            (standalone)
        #   SPEED BUBBLE → [Add bubble | Remove bubble]
        #   ALTERNATES   → [Pick alternate]        (standalone)
        # ──
        def _section(title, accent):
            hdr_l = tk.Label(body, text=title.upper(),
                              font=self.font(11, True),
                              bg=C["bg"], fg=accent, anchor="w")
            hdr_l.pack(fill="x", pady=(self.px(4), self.px(3)))
            ul = tk.Frame(body, bg=accent, height=2)
            ul.pack(fill="x", pady=(0, self.px(7)))
            holder = tk.Frame(body, bg=C["bg"])
            holder.pack(fill="x", pady=(0, self.px(12)))
            return holder

        def _pair(holder):
            """Two equal side-by-side columns (uniform weights keep them
            50/50 at any window width)."""
            holder.columnconfigure(0, weight=1, uniform="pr")
            holder.columnconfigure(1, weight=1, uniform="pr")
            left = tk.Frame(holder, bg=C["bg"])
            left.grid(row=0, column=0, sticky="nsew",
                       padx=(0, self.px(5)))
            right = tk.Frame(holder, bg=C["bg"])
            right.grid(row=0, column=1, sticky="nsew",
                        padx=(self.px(5), 0))
            return left, right

        # Fixed slot dimensions for the right-side preview. Every card
        # reserves the same width/height. We use a tk.Canvas (not a
        # tk.Frame) because Canvas respects explicit width/height strictly
        # — Frame + pack_propagate(False) was still being squeezed by
        # Tk's pack manager when the dialog was shrunk, causing the
        # previews to render at visibly different widths per row.
        prev_slot = prev_sz + self.px(10)

        # Track all description Labels so we can re-flow them on window
        # resize — without this the wraplength is locked to the initial
        # dialog width and the layout pushes around as the user shrinks.
        desc_labels = []

        def _option(parent, title, sub, accent, on_click, preview_img=None,
                    col_frac=1.0):
            """One tappable card with title + description on the left and an
            optional preview thumbnail on the right. `col_frac` is the
            fraction of the dialog width this card occupies (1.0 = full
            width standalone, 0.5 = one half of a side-by-side pair) — used
            to size the description wraplength so paired cards don't blow
            out the layout."""
            card = tk.Frame(parent, bg=C["bg2"],
                             highlightbackground=accent,
                             highlightthickness=2,
                             cursor="hand2")
            card.pack(fill="x", pady=(0, self.px(6)))
            inner = tk.Frame(card, bg=C["bg2"], padx=self.px(14),
                              pady=self.px(8))
            inner.pack(fill="x")
            # Canvas preview slot — strict width/height, never compresses.
            cv_size = prev_slot
            preview_cv = tk.Canvas(inner, bg=C["bg3"],
                                    width=cv_size, height=cv_size,
                                    bd=0, highlightthickness=1,
                                    highlightbackground=C["border"])
            preview_cv.pack(side="right", padx=(self.px(16), 0))
            cx = cy = cv_size // 2
            if preview_img is not None:
                # Anchor=center so the icon sits centered in the slot.
                # Keep the PhotoImage ref alive on the canvas itself.
                preview_cv._img_ref = preview_img
                preview_cv.create_image(cx, cy, image=preview_img,
                                         anchor="center")
            else:
                preview_cv.create_text(cx, cy, text="—",
                                        font=self.font(11),
                                        fill=C["text3"])
            # Text column on the left expands to take remaining width.
            text_col = tk.Frame(inner, bg=C["bg2"])
            text_col.pack(side="left", fill="x", expand=True)
            tk.Label(text_col, text=title, font=self.font(12, True),
                     bg=C["bg2"], fg=accent, anchor="w"
                     ).pack(fill="x")
            # Wraplength scaled to this card's share of the dialog width
            # (half for a paired card) minus paddings + the preview slot.
            wl = max(110, int(sw * col_frac) - self.px(150) - prev_slot)
            desc = tk.Label(text_col, text=sub, font=self.font(9),
                             bg=C["bg2"], fg=C["text2"], anchor="w",
                             wraplength=wl, justify="left")
            desc.pack(fill="x", pady=(self.px(4), 0))
            desc_labels.append((desc, col_frac))
            descendants = [card, inner, text_col, preview_cv, desc,
                            text_col.winfo_children()[0]]
            for w in descendants:
                w.bind("<Button-1>", lambda e: on_click())
                w.bind("<Enter>",
                    lambda e, c=card: c.config(highlightbackground=C["text"]))
                w.bind("<Leave>",
                    lambda e, c=card, a=accent: c.config(highlightbackground=a))
            return card

        def _confirm_and_run(label, fn):
            if not messagebox.askyesno(
                    "Confirm",
                    f"Apply “{label}” to {n} folder{'s' if n != 1 else ''}?",
                    parent=win):
                return
            win.destroy()
            fn()

        def _make_preview(mode, tint=None):
            if sample_src is None: return None
            ph = self._render_style_preview(sample_src, mode, prev_sz,
                                             tint_hex=tint)
            if ph is not None:
                win._preview_imgs.append(ph)
            return ph

        HALF = 0.5

        # ════════ OUTLINES — Apply | Strip (side by side) ════════
        ol_l, ol_r = _pair(_section("OUTLINES", C["teal"]))
        _option(ol_l, "↻  Apply outlines",
                "Outline in each folder's row colour. Skips folders that "
                "already have it; swaps a cached variant instantly.",
                C["teal"],
                lambda: _confirm_and_run("Apply outlines",
                                          self._restyle_all_reapply),
                preview_img=_make_preview("reapply",
                                           tint=sample_color or C["teal"]),
                col_frac=HALF)
        _option(ol_r, "✗  Strip outline",
                "Plain rounded icon, no ring — the default look.",
                C["red"],
                lambda: _confirm_and_run("Strip outline",
                                          self._restyle_all_strip),
                preview_img=_make_preview("strip"),
                col_frac=HALF)

        # ════════ AUTO COLOR — standalone ════════
        ac = _section("AUTO COLOR", C["purple"])
        _option(ac, "🎨  Auto-color",
                "Ring tinted to the dominant colour sampled from each "
                "folder's own frame. Cached + swapped like the rest.",
                C["purple"],
                lambda: _confirm_and_run("Auto-color",
                                          self._restyle_all_autocolor),
                preview_img=_make_preview("autocolor"))

        # ════════ SPEED BUBBLE — Add | Remove (side by side) ════════
        sb_l, sb_r = _pair(_section("SPEED BUBBLE", C["blue"]))
        _option(sb_l, "⚡  Add speed bubble",
                "Overlay a .funscript speed pill. No funscript → skipped.",
                C["blue"],
                lambda: _confirm_and_run("Add speed bubble",
                                          self._restyle_all_add_speed_bubble),
                preview_img=_make_preview("speed_add",
                                           tint=sample_color or C["teal"]),
                col_frac=HALF)
        _option(sb_r, "⊘  Remove speed bubble",
                "Drop the speed pill. Instant after the first run.",
                C["red"],
                lambda: _confirm_and_run("Remove speed bubble",
                                          self._restyle_all_remove_speed_bubble),
                preview_img=_make_preview("reapply",
                                           tint=sample_color or C["teal"]),
                col_frac=HALF)

        # ════════ ALTERNATES — standalone ════════
        al = _section("ALTERNATES", C["yellow"])
        _option(al, "📁  Pick alternate",
                "Step through each folder and pick which saved alternate "
                "becomes the active icon.",
                C["yellow"],
                lambda: (win.destroy(), self._restyle_pick_alternates()),
                preview_img=_make_preview("alts"))

        foot = tk.Frame(win, bg=C["bg"]); foot.pack(fill="x", padx=pad,
                                                     pady=(self.px(4), pad))
        cl = self._make_pill(foot, "CANCEL", C["bg3"], C["text"],
                              C["hover"], C["text"], win.destroy,
                              font=self.font(9, True),
                              padx=self.px(18), pady=self.px(6))
        cl.pack(side="right")

        # Re-flow description text on window resize. Without this, the
        # wraplength stays locked to the initial dialog width, so when
        # the user shrinks the dialog the description doesn't wrap and
        # forces the row layout to stretch — which is what was making
        # the preview slots appear at uneven widths.
        def _reflow_descriptions(event=None, _last=[None]):
            if event is not None and event.widget is not win:
                return
            try:
                w = win.winfo_width()
            except Exception:
                return
            if w <= 1: return
            if _last[0] == w: return
            _last[0] = w
            # Each card's wraplength scales with its column fraction
            # (0.5 for paired cards, 1.0 for standalone).
            for d, frac in desc_labels:
                try:
                    if d.winfo_exists():
                        d.config(wraplength=max(110,
                            int(w * frac) - self.px(150) - prev_slot))
                except Exception: pass
        win.bind("<Configure>", _reflow_descriptions)
        win.after(50, _reflow_descriptions)

        win.bind("<Escape>", lambda e: win.destroy())

        # ── Size + centre the still-hidden window, THEN show it once so
        # there's no flash-at-default-spot-then-jump. Width is kept (so
        # wraplength is stable); height = required content height clamped
        # to ~92% of the screen so it never spills off a short monitor;
        # position = centred over the main window. ──
        win.update_idletasks()                 # compute reqheight
        try:
            req_h    = win.winfo_reqheight()
            screen_h = win.winfo_screenheight()
            target_h = min(req_h, int(screen_h * 0.92))
            target_w = sw
            px = self.winfo_rootx() + (self.winfo_width()  - target_w) // 2
            py = self.winfo_rooty() + (self.winfo_height() - target_h) // 2
            px = max(0, px)
            py = max(0, py)
            win.geometry(f"{target_w}x{target_h}+{px}+{py}")
        except Exception:
            pass
        win.deiconify()        # now visible — already sized + centred
        win.focus_set()

    # ── helpers shared by the four restyle ops ──
    def _restyle_target_folders(self):
        """Walk the batch queue → flat list of (folder, color) where color
        is the row's tint. Subfolders inherit the parent row's color (mirrors
        what _batch_worker does), so the restyle covers everything that the
        original batch run covered."""
        out = []
        for entry in self._batch_queue:
            top = entry.get("path"); col = entry.get("color")
            if not top or not os.path.isdir(top): continue
            out.append((top, col))
            try:
                for dirpath, _, _ in os.walk(top):
                    if dirpath != top:
                        out.append((dirpath, col))
            except Exception: pass
        return out

    def _dominant_color_from_image(self, img_path):
        """Sample a dominant color from an image. Strategy: shrink to 32×32,
        quantize to 8 colors, return the most common as '#RRGGBB'. Returns
        None if anything fails. Skips near-black/near-white pixels so the
        outline doesn't end up gray on dim/bright frames."""
        try:
            im = Image.open(img_path).convert("RGB").resize((32, 32),
                                                              Image.LANCZOS)
            q  = im.quantize(colors=8)
            pal = q.getpalette()
            counts = sorted(q.getcolors() or [], reverse=True)
            for cnt, idx in counts:
                r, g, b = pal[idx*3], pal[idx*3+1], pal[idx*3+2]
                # skip near-black + near-white (dull outlines)
                lum = 0.299*r + 0.587*g + 0.114*b
                if lum < 30 or lum > 230: continue
                # skip near-grey (low chroma)
                mx, mn = max(r, g, b), min(r, g, b)
                if mx - mn < 25: continue
                return f"#{r:02x}{g:02x}{b:02x}"
            # All filtered out — fall back to the most common regardless.
            if counts:
                _, idx = counts[0]
                r, g, b = pal[idx*3], pal[idx*3+1], pal[idx*3+2]
                return f"#{r:02x}{g:02x}{b:02x}"
        except Exception:
            return None
        return None

    def _restyle_worker(self, op_label, plan, on_each):
        """Common worker scaffold: log a header, walk `plan` (list of
        (folder, payload) tuples), call on_each(folder, payload) for each,
        report ok/skip/err counts. Each call is responsible for its own
        magick operations."""
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        log_ui(f"▸ Change Style — {op_label} ({len(plan)} folder{'s' if len(plan) != 1 else ''})",
                "head")
        log_ui("─" * 60, "sep")
        ok = skipped = errs = 0
        for folder, payload in plan:
            try:
                r = on_each(folder, payload)
            except Exception as ex:
                log_ui(f"✗  {os.path.basename(folder)} — {ex}", "err")
                errs += 1; continue
            if   r == "ok":   ok += 1
            elif r == "skip": skipped += 1
            else:             errs += 1
        log_ui("═" * 60, "sep")
        log_ui(f"  ✓ Done: {ok}   ⚪ Skipped: {skipped}   ✗ Errors: {errs}", "head")
        # Visible feedback even when the user isn't on the Log tab:
        #  • refresh the "result" thumbnail next to the buttons so it
        #    reflects the icon that was just rebuilt
        #  • flash a status pill with the outcome
        def _finish_ui():
            try: self._update_batch_run_preview()
            except Exception: pass
            try:
                if ok and not errs:
                    self._flash_done(f"{op_label}", ok=True)
                elif errs:
                    self._flash_done(f"{op_label}", ok=False)
                else:
                    # all skipped — tell the user why nothing changed
                    self._set_status_boxes(
                        [(f"⚪  {op_label}: {skipped} skipped "
                          f"(no source frame / video)", C["yellow"])])
                    if getattr(self, "_done_flash_id", None):
                        try: self.after_cancel(self._done_flash_id)
                        except Exception: pass
                    self._done_flash_id = self.after(4000,
                                                     self._update_status)
            except Exception: pass
        self.after(0, _finish_ui)

    def _style_apply_core(self, folder, want, magick, ffmpeg, ffprobe,
                           log_ui, save_alts, op_label, tint_sampler=None):
        """Ensure ONE folder's active icon has style `want`
        ({speed_bubble, include_actions, tint_hex}). Order of preference,
        so switching between styles never needs a re-render after the
        first build:
          1. active already matches  → no-op
          2. a saved alternate matches → instant file swap
          3. else rebuild (from the sidecar, or a freshly-extracted frame
             when the sidecar is missing), tag the new active, and the
             old active gets archived as a tagged alternate (so a future
             switch back is an instant swap).
        `tint_sampler(src)` — Auto-color only: its target colour can't be
        known until we have the frame, so the no-op/swap checks run after
        the source is resolved + sampled. Returns 'ok'|'skip'|'err'."""
        name    = os.path.basename(folder) or folder
        sidecar = os.path.join(folder, SOURCE_FRAME_FILENAME)
        ico     = os.path.join(folder, "video-icon.ico")

        def _matches(st):
            return (bool(st.get("speed_bubble")) ==
                        bool(want.get("speed_bubble"))
                    and st.get("tint_hex") == want.get("tint_hex"))

        # Fast paths that don't need the image (tint already known).
        if tint_sampler is None:
            styles = _load_alt_styles(folder)
            if _matches(styles.get("active") or {}):
                log_ui(f"=  {name} — already correct (no-op)", "dim")
                return "ok"
            cached = _find_alt_matching_style(folder, _matches)
            if cached is not None:
                if _swap_active_with_alt_n(folder, cached):
                    write_desktop_ini(folder)
                    log_ui(f"↔  {name} — swapped to cached variant "
                            f"(instant)", "ok")
                    return "ok"
                log_ui(f"✗  {name} — swap failed", "err"); return "err"

        # Resolve a source frame (sidecar preferred; else re-extract).
        build_src, tmp_frame, t_ex = sidecar, None, None
        if not os.path.exists(sidecar):
            try:
                vids = [f for f in os.listdir(folder)
                        if os.path.splitext(f)[1].lower() in VIDEO_EXT]
            except Exception:
                vids = []
            if not vids or not ffmpeg:
                log_ui(f"⚪  {name} — no source frame & no video (skipped)",
                       "skip")
                return "skip"
            video = os.path.join(folder, vids[0])
            dur   = get_duration(ffprobe, video) if ffprobe else 0
            tmp_frame = os.path.join(folder, "_tmp_style_frame.png")
            got = False
            for _ in range(12):
                _safe_rm(tmp_frame)
                tt = random.randint(1, max(1, (dur or 2) - 1))
                extract_frame(ffmpeg, video, tmp_frame, tt)
                if not (os.path.exists(tmp_frame)
                        and os.path.getsize(tmp_frame) > 0):
                    continue
                if _frame_is_black(tmp_frame):
                    continue              # re-roll — never a black icon
                got = True; t_ex = tt; break
            if not got:
                # Accept the last non-empty frame if every roll was black
                # rather than failing the folder outright.
                if os.path.exists(tmp_frame) and os.path.getsize(tmp_frame) > 0:
                    got = True
                else:
                    _safe_rm(tmp_frame)
                    log_ui(f"✗  {name} — frame extraction failed", "err")
                    return "err"
            build_src = tmp_frame

        # Auto-color: now that we have the real frame, sample the colour
        # and re-run the no-op / swap fast paths against the resolved want.
        if tint_sampler is not None:
            sampled = tint_sampler(build_src)
            if sampled is None:
                if tmp_frame: _safe_rm(tmp_frame)
                log_ui(f"⚪  {name} — couldn't sample colour (skipped)",
                       "skip")
                return "skip"
            want = dict(want); want["tint_hex"] = sampled
            styles = _load_alt_styles(folder)
            if _matches(styles.get("active") or {}):
                if tmp_frame: _safe_rm(tmp_frame)
                log_ui(f"=  {name} — already auto-coloured {sampled} "
                        f"(no-op)", "dim")
                return "ok"
            cached = _find_alt_matching_style(folder, _matches)
            if cached is not None:
                if tmp_frame: _safe_rm(tmp_frame)
                if _swap_active_with_alt_n(folder, cached):
                    write_desktop_ini(folder)
                    log_ui(f"↔  {name} — swapped to cached {sampled} "
                            f"(instant)", "ok")
                    return "ok"
                log_ui(f"✗  {name} — swap failed", "err"); return "err"

        if save_alts:
            an = _archive_active_icon(folder, keep_source_in_place=True)
            if an is not None:
                log_ui(f"  ↻  archived previous → other-icon/"
                        f"video-icon-{an}.ico", "dim")
        if not make_icon_from_frame(magick, build_src, ico,
                                     tint_hex=want.get("tint_hex"),
                                     speed_bubble=None,
                                     vr_crop=self.cfg.get("vr_auto_crop", True)):
            if tmp_frame: _safe_rm(tmp_frame)
            log_ui(f"✗  {name} — magick rebuild failed", "err")
            return "err"
        if tmp_frame is not None:
            _save_source_frame(folder, tmp_frame, time_s=t_ex)
            _safe_rm(tmp_frame)
        _set_alt_style(folder, "active", want)
        write_desktop_ini(folder)
        log_ui(f"✓  {name}  ({op_label})", "ok")
        return "ok"

    def _apply_cached_style_op(self, op_label, want_base,
                                tint_from_color=None, tint_sampler=None):
        """Run _style_apply_core over the whole batch queue on a worker
        thread. `want_base` is the static part of the target style;
        `tint_from_color(color)` derives tint_hex from the row's UI colour
        tag (Apply outlines / Strip); `tint_sampler` is passed through for
        Auto-color."""
        magick = self._magick_path()
        if not magick: return
        ffmpeg, ffprobe = self._ffmpeg_paths_optional()
        plan = self._restyle_target_folders()
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        save_alts = self.cfg.get("save_alternates", True)

        def _each(folder, color):
            want = dict(want_base)
            if tint_from_color is not None:
                want["tint_hex"] = tint_from_color(color)
            return self._style_apply_core(
                folder, want, magick, ffmpeg, ffprobe,
                log_ui, save_alts, op_label, tint_sampler=tint_sampler)

        threading.Thread(
            target=lambda: self._restyle_worker(op_label, plan, _each),
            daemon=True).start()

    def _restyle_all_reapply(self):
        """APPLY OUTLINES — give every folder the colour outline matching
        its row colour tag in the UI (no tag → plain, no ring). Skips
        folders that already have it; swaps from a cached variant when one
        exists; only rebuilds when neither applies."""
        self._apply_cached_style_op(
            "Apply outlines",
            {"speed_bubble": False, "include_actions": False},
            tint_from_color=lambda c: c)

    def _restyle_all_strip(self):
        """STRIP OUTLINE — plain rounded icon, no ring (the default look).
        Cached/​swapped like the others so toggling outline↔strip is
        instant after the first build."""
        self._apply_cached_style_op(
            "Strip outline",
            {"speed_bubble": False, "include_actions": False,
             "tint_hex": None})

    def _restyle_all_autocolor(self):
        """AUTO-COLOR — ring tinted to the dominant colour sampled from
        each folder's own frame. Also cached/​swapped."""
        self._apply_cached_style_op(
            "Auto-color",
            {"speed_bubble": False, "include_actions": False},
            tint_sampler=self._dominant_color_from_image)

    def _do_speed_bubble_op(self, op_label, want_bubble):
        """Shared body for both Add and Remove Speed Bubble. `want_bubble`
        is True for Add, False for Remove. For each folder:
          1. Read funscript stats (skip folder if missing).
          2. If the desired variant already exists as a saved alternate
             (matching tint + bubble state), SWAP to it — instant. This is
             the whole reason we cache variants on first build.
          3. Otherwise: archive the current active, rebuild from source,
             write metadata.
          4. Make sure the OPPOSITE variant also exists as an alternate
             (build + cache if missing) — so future toggles in the other
             direction are fast too.
        Folders without a source-frame sidecar are skipped (we can't
        rebuild without one). Folders without a funscript are skipped when
        want_bubble is True; Remove still runs because removing doesn't
        need funscript data."""
        magick = self._magick_path()
        if not magick: return
        plan = self._restyle_target_folders()
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        save_alts  = self.cfg.get("save_alternates", True)
        inc_acts   = bool(self.cfg.get("speed_bubble_actions", False))

        def _build_payload(stats):
            if stats is None: return None
            return {"stats": stats, "include_actions": inc_acts}

        def _style_for(bubble_on, color):
            return {"speed_bubble": bool(bubble_on),
                    "include_actions": bool(inc_acts and bubble_on),
                    "tint_hex": color}

        def _each(folder, color):
            name    = os.path.basename(folder) or folder
            sidecar = os.path.join(folder, SOURCE_FRAME_FILENAME)
            ico     = os.path.join(folder, "video-icon.ico")
            if not os.path.exists(sidecar):
                log_ui(f"⚪  {name} — no source frame (skipped)", "skip")
                return "skip"
            stats = _funscript_stats(folder)
            if want_bubble and stats is None:
                log_ui(f"⚪  {name} — no funscript (skipped)", "skip")
                return "skip"

            want_style = _style_for(want_bubble, color)
            opp_style  = _style_for(not want_bubble, color)

            # Predicate: matches our desired bubble state + tint. We DON'T
            # require include_actions to match — if the user toggles "+
            # actions" in Settings between operations, we still reuse the
            # cached variant rather than rebuild (minor visual difference
            # vs. a full rebuild).
            def _matches_want(st):
                return (st.get("speed_bubble") is want_bubble
                        and st.get("tint_hex") == color)
            def _matches_opp(st):
                return (st.get("speed_bubble") is (not want_bubble)
                        and st.get("tint_hex") == color)

            # ── Fast path: already active? ──
            styles = _load_alt_styles(folder)
            cur_active = styles.get("active") or {}
            if _matches_want(cur_active):
                log_ui(f"=  {name} — already in target state, no-op", "dim")
            else:
                # ── Fast path: matching variant cached? Swap to it. ──
                cached = _find_alt_matching_style(folder, _matches_want)
                if cached is not None:
                    if _swap_active_with_alt_n(folder, cached):
                        write_desktop_ini(folder)
                        log_ui(f"↔  {name} — swapped to cached variant "
                                f"(alt {cached}, instant)", "ok")
                    else:
                        log_ui(f"✗  {name} — swap failed", "err")
                        return "err"
                else:
                    # ── Slow path: rebuild from source. ──
                    if save_alts:
                        archived_n = _archive_active_icon(
                            folder, keep_source_in_place=True)
                        if archived_n is not None:
                            log_ui(f"  ↻  archived previous → other-icon/"
                                    f"video-icon-{archived_n}.ico", "dim")
                    payload = _build_payload(stats) if want_bubble else None
                    if not make_icon_from_frame(magick, sidecar, ico,
                                                 tint_hex=color,
                                                 speed_bubble=payload,
                                                 vr_crop=self.cfg.get(
                                                     "vr_auto_crop", True)):
                        log_ui(f"✗  {name} — magick rebuild failed", "err")
                        return "err"
                    _set_alt_style(folder, "active", want_style)
                    write_desktop_ini(folder)
                    if want_bubble and stats is not None:
                        log_ui(f"✓  {name}  (built — speed "
                                f"{int(round(stats['speed']))}u/s, "
                                f"{stats['actions']} acts)", "ok")
                    else:
                        log_ui(f"✓  {name}  (built without bubble)", "ok")

            # ── Cache the OPPOSITE variant for future fast toggling. ──
            already_have_opp = _find_alt_matching_style(folder, _matches_opp)
            if already_have_opp is None:
                # Build the opposite version into a temp .ico inside
                # other-icon/ and save it as a new alternate.
                alt_dir = os.path.join(folder, ALTERNATES_DIR)
                try: os.makedirs(alt_dir, exist_ok=True)
                except Exception: pass
                tmp_ico = os.path.join(alt_dir, "_variant_tmp.ico")
                opp_payload = (_build_payload(stats)
                                if (not want_bubble) and stats is not None
                                else None)
                # When want_bubble=True, opposite=no-bubble → speed_bubble=None.
                # When want_bubble=False, opposite=with-bubble → use stats
                # if a funscript was present; otherwise we can't build a
                # with-bubble variant.
                can_build_opp = True
                if (not want_bubble) and stats is None:
                    can_build_opp = False
                if can_build_opp:
                    if make_icon_from_frame(magick, sidecar, tmp_ico,
                                             tint_hex=color,
                                             speed_bubble=opp_payload,
                                             vr_crop=self.cfg.get(
                                                 "vr_auto_crop", True)):
                        new_n = _save_built_ico_as_alternate(
                            folder, tmp_ico, sidecar, opp_style)
                        if new_n is not None:
                            log_ui(f"  +  cached opposite variant → "
                                    f"alt {new_n}", "dim")
                    try: os.remove(tmp_ico)
                    except Exception: pass
            return "ok"

        threading.Thread(
            target=lambda: self._restyle_worker(op_label, plan, _each),
            daemon=True).start()

    def _restyle_all_add_speed_bubble(self):
        """Bulk add the funscript speed pill to every folder's icon.
        Smart: swaps to a cached variant when one exists; otherwise
        builds and caches the opposite variant for fast removal later.
        See _do_speed_bubble_op for the full algorithm."""
        self._do_speed_bubble_op("Add speed bubble", want_bubble=True)

    def _restyle_all_remove_speed_bubble(self):
        """Bulk remove the speed pill. Same caching strategy as Add —
        swaps to a cached no-bubble variant when one exists, otherwise
        rebuilds and caches a with-bubble variant for fast toggling."""
        self._do_speed_bubble_op("Remove speed bubble", want_bubble=False)

    def _restyle_pick_alternates(self):
        """Open the alternates browser for each TOP-LEVEL folder in the
        queue, in sequence. Cancels (Skip / Close) advance to the next
        folder; user can bail by closing without picking. Folders without
        any saved alternates are silently skipped."""
        # Work off a copy of the queue so user edits during the flow can't
        # confuse our iteration.
        targets = []
        for entry in self._batch_queue:
            top = entry.get("path")
            if top and os.path.isdir(top) and _list_alternates(top):
                targets.append(top)
        if not targets:
            messagebox.showinfo("No alternates",
                "None of the queued folders have saved alternates yet.\n\n"
                "Run the batch with “Save Icon Alternates” ON (Settings) at "
                "least once, then come back.",
                parent=self)
            return
        # Step through one at a time using a small persistent helper.
        self._pick_alts_remaining = list(targets)
        self._pick_alts_step()

    def _pick_alts_step(self):
        """Pop the next folder off the pick-alts stack and open the
        alternates dialog for it. Closing the dialog (Esc / X / CLOSE)
        advances to the next; clicking a tile triggers a swap and
        re-opens via the existing _swap_alternate flow."""
        if not getattr(self, "_pick_alts_remaining", None):
            self._append_log("✓ Pick alternates — done", "ok")
            return
        nxt = self._pick_alts_remaining.pop(0)
        # Re-use the existing Single-tab alternates UI by temporarily
        # pointing the Single folder var at this folder. Snapshot/restore
        # so we don't disturb the user's actual Single selection.
        prev = self._folder_single_var.get() if hasattr(self,
                                                         "_folder_single_var") else ""
        if hasattr(self, "_folder_single_var"):
            self._folder_single_var.set(nxt)
        self._open_others_dialog()
        # When the user closes the dialog, re-open for the next folder.
        # Find the just-opened Toplevel and chain its destroy.
        try:
            top = self.winfo_children()[-1]
            if isinstance(top, tk.Toplevel):
                def _next(_e=None, _prev=prev):
                    if hasattr(self, "_folder_single_var"):
                        self._folder_single_var.set(_prev)
                    self._pick_alts_step()
                top.bind("<Destroy>", _next, add="+")
        except Exception: pass

    def _strip_outline_for_row(self, idx):
        """Rebuild every icon under a batch row's folder WITHOUT the colored
        ring, but reusing the original frame that was captured the first
        time around (no random reroll). Reads the hidden source-frame
        sidecar that process_folder writes; folders without a sidecar are
        skipped with a log message (their source frame wasn't preserved
        because they were processed by an older build).

        Runs on a background thread so the UI stays responsive."""
        if not (0 <= idx < len(self._batch_queue)): return
        if self._batch_running:
            self._append_log("⚠  Wait for the batch to finish before stripping outlines",
                              "warn"); return
        item = self._batch_queue[idx]
        top  = item.get("path")
        if not top or not os.path.isdir(top):
            self._append_log(f"✗  folder no longer exists: {top}", "err"); return
        ffmpeg, magick, ffprobe = self._tool_paths()
        if not magick: return
        threading.Thread(target=self._strip_outline_worker,
                         args=(top, magick), daemon=True).start()

    def _strip_outline_worker(self, top, magick):
        """Walk `top` + subfolders, rebuild each icon from its saved source
        frame (no ring). Reports a small per-action log line + bumps the
        row's progress widget so the user gets feedback."""
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        log_ui(f"▸ Strip outline: {os.path.basename(top) or top}", "head")

        # Collect folders to revisit
        folders = [top]
        try:
            for dirpath, _, _ in os.walk(top):
                if dirpath != top:
                    folders.append(dirpath)
        except Exception as ex:
            log_ui(f"✗  cannot walk {top}: {ex}", "err"); return

        e_total = len(folders)
        e_done = e_skipped = e_errors = 0
        # Drive the row's progress widget while we work — same plumbing the
        # batch worker uses, so the user sees live X/Y on this row too.
        self.after(0, self._update_row_progress, top, 0, e_total, 0, 0, 0)

        for j, folder in enumerate(folders, 1):
            name = os.path.basename(folder) or folder
            sidecar = os.path.join(folder, SOURCE_FRAME_FILENAME)
            out_ico = os.path.join(folder, "video-icon.ico")
            if not os.path.exists(sidecar):
                log_ui(f"⚪  {name} — no source frame sidecar (skipped)", "skip")
                e_skipped += 1
            elif make_icon_from_frame(magick, sidecar, out_ico, tint_hex=None):
                # Rewrite desktop.ini too (it references video-icon.ico already
                # but Explorer needs the file to be touched to refresh).
                write_desktop_ini(folder)
                log_ui(f"✓  {name}  (outline stripped)", "ok")
                e_done += 1
            else:
                log_ui(f"✗  {name} — magick rebuild failed", "err")
                e_errors += 1
            self.after(0, self._update_row_progress, top,
                       j, e_total, e_done, e_skipped, e_errors)

        log_ui("─" * 60, "sep")
        log_ui(f"  ✓ Stripped: {e_done}   ⚪ Skipped: {e_skipped}   "
                f"✗ Errors: {e_errors}", "head")

    # ─── Per-row outline actions (right-click menu) ─────────────────────
    def _toggle_row_outline(self, idx):
        """Flip the per-row Outline OFF / ON flag and persist. The flag
        overrides the global toggle: when set, this row's icons get the
        plain default border regardless of color tag. Doesn't rebuild any
        icons — takes effect on the NEXT Run Batch (or via the per-row
        Strip / Auto-color actions, which act immediately)."""
        if not (0 <= idx < len(self._batch_queue)): return
        item = self._batch_queue[idx]
        item["outline_off"] = not bool(item.get("outline_off", False))
        self._save_batch_queue()
        # Rebuild rows so the swatch picks up the new state indicator.
        self._render_batch_queue()
        state = "OFF" if item["outline_off"] else "ON"
        self._append_log(
            f"  toggle → outline {state} for {os.path.basename(item['path']) or item['path']}",
            "dim")

    def _autocolor_for_row(self, idx):
        """Bulk auto-color this row's folder + subfolders using the saved
        source-frame sidecar. Same dominant-color sampling as the bulk
        Change Style → Auto-color action, but scoped to one row.

        Refuses if a batch is running."""
        if not (0 <= idx < len(self._batch_queue)): return
        if self._batch_running:
            self._append_log("⚠  Wait for the batch to finish before auto-coloring",
                              "warn"); return
        top = self._batch_queue[idx].get("path")
        if not top or not os.path.isdir(top):
            self._append_log(f"✗  folder no longer exists: {top}", "err"); return
        magick = self._magick_path()
        if not magick: return
        threading.Thread(
            target=self._autocolor_worker,
            args=(top, magick), daemon=True).start()

    def _autocolor_worker(self, top, magick):
        """Walk top + subfolders, sample a dominant color from each saved
        source frame, rebuild the icon with that tint. Mirrors
        _strip_outline_worker's progress + log plumbing so the user sees
        live X/Y feedback on the row."""
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        log_ui(f"▸ Auto-color outline: {os.path.basename(top) or top}", "head")

        folders = [top]
        try:
            for dirpath, _, _ in os.walk(top):
                if dirpath != top:
                    folders.append(dirpath)
        except Exception as ex:
            log_ui(f"✗  cannot walk {top}: {ex}", "err"); return

        e_total = len(folders)
        e_done = e_skipped = e_errors = 0
        self.after(0, self._update_row_progress, top, 0, e_total, 0, 0, 0)

        for j, folder in enumerate(folders, 1):
            name = os.path.basename(folder) or folder
            sidecar = os.path.join(folder, SOURCE_FRAME_FILENAME)
            out_ico = os.path.join(folder, "video-icon.ico")
            if not os.path.exists(sidecar):
                log_ui(f"⚪  {name} — no source frame (skipped)", "skip")
                e_skipped += 1
            else:
                tint = self._dominant_color_from_image(sidecar)
                if tint is None:
                    log_ui(f"⚪  {name} — couldn't sample color (skipped)", "skip")
                    e_skipped += 1
                elif make_icon_from_frame(magick, sidecar, out_ico, tint_hex=tint):
                    write_desktop_ini(folder)
                    log_ui(f"✓  {name}  (auto-color: {tint})", "ok")
                    e_done += 1
                else:
                    log_ui(f"✗  {name} — magick rebuild failed", "err")
                    e_errors += 1
            self.after(0, self._update_row_progress, top,
                       j, e_total, e_done, e_skipped, e_errors)

        log_ui("─" * 60, "sep")
        log_ui(f"  ✓ Colored: {e_done}   ⚪ Skipped: {e_skipped}   "
                f"✗ Errors: {e_errors}", "head")

    def _fix_outline_for_row(self, idx):
        """Re-extract a fresh frame from whichever video is CURRENTLY in
        the folder (handles the case where the user moved files around
        and the saved source no longer represents the folder's content),
        then auto-color the outline from that fresh frame.

        Refuses if a batch is running."""
        if not (0 <= idx < len(self._batch_queue)): return
        if self._batch_running:
            self._append_log("⚠  Wait for the batch to finish before fixing outlines",
                              "warn"); return
        top = self._batch_queue[idx].get("path")
        if not top or not os.path.isdir(top):
            self._append_log(f"✗  folder no longer exists: {top}", "err"); return
        ffmpeg, magick, ffprobe = self._tool_paths()
        if not (ffmpeg and magick): return
        threading.Thread(
            target=self._fix_outline_worker,
            args=(top, ffmpeg, ffprobe, magick), daemon=True).start()

    def _fix_outline_worker(self, top, ffmpeg, ffprobe, magick):
        """For each folder: find the current video, extract a fresh frame,
        auto-color, rebuild icon. Updates the source-frame sidecar with
        the new frame so subsequent strip/auto-color actions use the
        refreshed source."""
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        log_ui(f"▸ Fix outline (re-extract): {os.path.basename(top) or top}", "head")

        folders = [top]
        try:
            for dirpath, _, _ in os.walk(top):
                if dirpath != top:
                    folders.append(dirpath)
        except Exception as ex:
            log_ui(f"✗  cannot walk {top}: {ex}", "err"); return

        e_total = len(folders)
        e_done = e_skipped = e_errors = 0
        self.after(0, self._update_row_progress, top, 0, e_total, 0, 0, 0)

        for j, folder in enumerate(folders, 1):
            name = os.path.basename(folder) or folder
            try:
                videos = [f for f in os.listdir(folder)
                          if os.path.splitext(f)[1].lower() in VIDEO_EXT]
            except Exception:
                videos = []
            if not videos:
                log_ui(f"⚪  {name} — no video found (skipped)", "skip")
                e_skipped += 1
                self.after(0, self._update_row_progress, top,
                           j, e_total, e_done, e_skipped, e_errors)
                continue

            video = os.path.join(folder, videos[0])
            dur   = get_duration(ffprobe, video)
            if dur < 2:
                log_ui(f"⚪  {name} — video too short (skipped)", "skip")
                e_skipped += 1
                self.after(0, self._update_row_progress, top,
                           j, e_total, e_done, e_skipped, e_errors)
                continue

            tmp_frame = os.path.join(folder, "_tmp_frame.png")
            extracted_t = None
            try:
                # Try random frames until ffmpeg gives a non-empty,
                # non-black PNG (re-roll past fades/scene-cut blacks).
                got = False
                for _ in range(12):
                    _safe_rm(tmp_frame)
                    t = random.randint(1, max(1, dur - 1))
                    extract_frame(ffmpeg, video, tmp_frame, t)
                    if not (os.path.exists(tmp_frame)
                            and os.path.getsize(tmp_frame) > 0):
                        continue
                    if _frame_is_black(tmp_frame):
                        continue
                    got = True; extracted_t = t; break
                if not got and os.path.exists(tmp_frame) \
                        and os.path.getsize(tmp_frame) > 0:
                    # Every roll was black — accept the last frame rather
                    # than failing the folder.
                    got = True
                if not got:
                    log_ui(f"✗  {name} — frame extraction failed", "err")
                    e_errors += 1
                else:
                    tint = self._dominant_color_from_image(tmp_frame)
                    out_ico = os.path.join(folder, "video-icon.ico")
                    if make_icon_from_frame(magick, tmp_frame, out_ico, tint_hex=tint):
                        # Refresh the source-frame sidecar with the new frame
                        # so subsequent strip/auto-color use this frame too.
                        _save_source_frame(folder, tmp_frame, time_s=extracted_t)
                        write_desktop_ini(folder)
                        col_str = tint if tint else "no color"
                        log_ui(f"✓  {name}  (re-extracted @ {extracted_t}s, {col_str})", "ok")
                        e_done += 1
                    else:
                        log_ui(f"✗  {name} — magick rebuild failed", "err")
                        e_errors += 1
            finally:
                _safe_rm(tmp_frame)
            self.after(0, self._update_row_progress, top,
                       j, e_total, e_done, e_skipped, e_errors)

        log_ui("─" * 60, "sep")
        log_ui(f"  ✓ Fixed: {e_done}   ⚪ Skipped: {e_skipped}   "
                f"✗ Errors: {e_errors}", "head")

    def _open_color_menu(self, idx, anchor_widget):
        """Pop up a color-swatch menu anchored under the swatch button.
        Whole row is clickable, alternating bg colors, uniform hover."""
        menu = tk.Toplevel(self)
        menu.overrideredirect(True)
        menu.configure(bg=C["bg2"], highlightbackground=C["border"],
                       highlightthickness=1)
        anchor_widget.update_idletasks()
        x = anchor_widget.winfo_rootx()
        y = anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + 2
        menu.geometry(f"+{x}+{y}")

        def _close(_=None):
            try: menu.destroy()
            except Exception: pass
        menu.bind("<FocusOut>", _close)
        menu.bind("<Escape>",   _close)

        for i, (hex_, name) in enumerate(COLOR_SWATCHES):
            # alternating row bgs for readability
            base_bg  = C["bg3"] if i % 2 == 1 else C["bg2"]
            hover_bg = C["hover"]
            row = tk.Frame(menu, bg=base_bg, cursor="hand2")
            row.pack(fill="x")
            sw = tk.Frame(row, bg=hex_ or C["bg4"], width=self.px(16),
                          height=self.px(16),
                          highlightbackground=C["border"], highlightthickness=1)
            sw.pack(side="left", padx=self.px(8), pady=self.px(5))
            sw.pack_propagate(False)
            lbl = tk.Label(row, text=name, font=self.font(10), bg=base_bg,
                           fg=C["text"], anchor="w", cursor="hand2")
            lbl.pack(side="left", padx=(0, self.px(20)), fill="x", expand=True)

            # Whole row clickable — bind <Button-1> on every widget
            def _click(e, h=hex_):
                self._set_batch_color(idx, h); _close()
            for w in (row, sw, lbl):
                w.bind("<Button-1>", _click)

            # Uniform hover — bg lifts on row AND label simultaneously
            def _enter(e, r=row, l=lbl, hb=hover_bg):
                r.config(bg=hb); l.config(bg=hb)
            def _leave(e, r=row, l=lbl, b=base_bg):
                r.config(bg=b); l.config(bg=b)
            for w in (row, sw, lbl):
                w.bind("<Enter>", _enter)
                w.bind("<Leave>", _leave)
        menu.focus_set()

    def _render_batch_queue(self):
        """Wipe + redraw the folder rows (called when items are added/removed/colored)."""
        if not (hasattr(self, "_batch_inner") and self._batch_inner.winfo_exists()):
            return
        for w in self._batch_inner.winfo_children():
            try: w.destroy()
            except Exception: pass
        # Drop stale canvas refs — they get re-bound when rows are rebuilt below.
        # _batch_row_state is preserved so an in-progress run keeps its X/Y values
        # visible even if the user changes a color mid-run.
        self._batch_row_widgets.clear()
        if hasattr(self, "_batch_count_lbl"):
            self._batch_count_lbl.config(text=f"{len(self._batch_queue)} FOLDERS")
        if not self._batch_queue:
            empty = tk.Frame(self._batch_inner, bg=C["bg"])
            empty.pack(fill="both", expand=True, pady=self.px(40))
            tk.Label(empty, text="📂", font=(UI_FONT, max(1, int(28 * self.scale))),
                     bg=C["bg"], fg=C["text3"]).pack()
            tk.Label(empty, text="No folders queued", font=self.font(11),
                     bg=C["bg"], fg=C["text2"]).pack(pady=(self.px(6), self.px(2)))
            tk.Label(empty, text="Drop a path above and hit + Add, or click Browse…",
                     font=self.font(8), bg=C["bg"], fg=C["text3"]).pack()
            return
        for idx, it in enumerate(self._batch_queue):
            self._build_batch_row(idx, it)
        # Refresh the "what Run Batch will produce" thumbnail — colors /
        # outline-off toggles route through here so it stays in sync.
        self._update_batch_run_preview()

    def _update_batch_run_preview(self):
        """Repaint the PREVIEW next to Change Style. It draws ONLY the
        rounded icon-shape OUTLINE (no image inside, no box around it):
          • global outline ON + a queued row has a colour tag → ring in
            that colour
          • otherwise → the plain subtle default outline
        Empty queue → blank.

        Always safe to call from any thread (callers use self.after)."""
        cv = getattr(self, "_batch_run_preview_cv", None)
        if cv is None:
            return
        try:
            if not cv.winfo_exists():
                return
        except Exception:
            return
        cv.delete("all")
        sz = getattr(self, "_batch_run_preview_sz", self.px(44))
        if not self._batch_queue:
            cv._img_ref = None
            return

        # Representative ring colour: first colour tag (unless that row is
        # outline-off) when the global outline is enabled; else None →
        # the plain default outline.
        tint = None
        if self.cfg.get("use_outline", True):
            for entry in self._batch_queue:
                c = entry.get("color")
                if c and not entry.get("outline_off", False):
                    tint = c
                    break

        # Render JUST the rounded-rect outline at 4× then downsample so the
        # corners are smooth. Transparent interior — no icon image, no box.
        try:
            SS   = 4
            inner = sz - self.px(2)
            big  = inner * SS
            img  = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            d    = ImageDraw.Draw(img)
            if tint:
                r, g, b = self._hex_rgb(tint)
                col = (r, g, b, 255)
                sw  = max(SS * 2, big // 22)
            else:
                # Plain default: subtle light-grey hairline ring.
                col = (200, 200, 210, 150)
                sw  = max(SS, big // 40)
            rad      = big // 5
            path_rad = max(1, rad - sw // 2)
            d.rounded_rectangle(
                [sw // 2, sw // 2, big - 1 - sw // 2, big - 1 - sw // 2],
                radius=path_rad, outline=col, width=sw)
            ph = ImageTk.PhotoImage(img.resize((inner, inner),
                                                Image.LANCZOS))
        except Exception:
            ph = None

        cv._img_ref = ph
        if ph is not None:
            cv.create_image(sz // 2, sz // 2, image=ph, anchor="center")

    def _build_batch_row(self, idx, item):
        # Subtle tint of the chosen color (or fallback to alternating bg) so the
        # whole row carries a hint of the folder's color.
        base_bg = C["bg3"] if idx % 2 == 1 else C["bg2"]
        bg = self._tint_bg(item.get("color"), base_bg, alpha=0.16)
        row = tk.Frame(self._batch_inner, bg=bg)
        row.pack(fill="x", pady=(0, self.px(2)))
        # left color stripe — full saturation accent
        stripe_col = item.get("color") or C["border"]
        stripe = tk.Frame(row, bg=stripe_col, width=self.px(4))
        stripe.pack(side="left", fill="y")
        inner = tk.Frame(row, bg=bg, padx=self.px(10), pady=self.px(8))
        inner.pack(fill="x")

        path = item["path"]
        name = os.path.basename(path) or path
        rename = (item.get("rename") or "").strip()

        # Title column (name + path) — FIXED WIDTH. Locking this width is
        # what lets every row's progress bar land at the SAME centered x
        # (a variable-width title would shift the symmetric spacers and
        # the bars would no longer line up row-to-row). Long names/paths
        # clip at the right edge instead of pushing the layout.
        COL1_W = self.px(300)
        col1_wrap = tk.Frame(inner, bg=bg, width=COL1_W, height=self.px(40))
        col1_wrap.pack(side="left", fill="y")
        col1_wrap.pack_propagate(False)
        col1 = tk.Frame(col1_wrap, bg=bg); col1.pack(fill="both", expand=True)
        title_row = tk.Frame(col1, bg=bg); title_row.pack(fill="x")
        # When a rename is queued, the displayed title becomes the new
        # name itself — no separate pill or arrow. The full original path
        # (with the original folder name) is still shown beneath, so the
        # user can see what's being renamed and where it lives.
        display_title = rename if (rename and rename != name) else name
        title_lbl = tk.Label(title_row, text=display_title, font=self.font(11, True),
                             bg=bg, fg=C["text"], anchor="w", cursor="hand2")
        title_lbl.pack(side="left")
        path_lbl = tk.Label(col1, text=path, font=self.mono(8),
                            bg=bg, fg=C["text3"], anchor="w")
        path_lbl.pack(fill="x")

        # ── Per-row progress group (middle of row) ──
        # Three pieces, packed side-by-side:
        #   • progress canvas (the X/Y bar) — wider so progress reads cleanly
        #   • "⊝ N existing" badge (neutral, info only) — hidden when N=0
        #   • "✗ N failed"   badge (red, clickable) — hidden when N=0;
        #       click opens a list of failed subfolders + reasons + Explorer.
        # State persists in self._batch_row_state across row rebuilds.
        prog_w = self.px(260)
        prog_h = self.px(22)

        # Left expanding spacer — half the slack lands here.
        lspacer = tk.Frame(inner, bg=bg)
        lspacer.pack(side="left", fill="x", expand=True)

        # Progress slot — FIXED width == the bar width. With col1, this
        # slot and the swatch/✕ all fixed and the two spacers expanding
        # equally, the bar lands at the SAME centered x in every row →
        # all bars line up AND are centered. Badges are NOT inside it
        # (that would vary the width and shift the bar); they're place()'d
        # just to the right, overflowing into the rspacer's empty space.
        pgroup = tk.Frame(inner, bg=bg, width=prog_w, height=prog_h)
        pgroup.pack(side="left")
        pgroup.pack_propagate(False)

        prog = tk.Canvas(pgroup, width=prog_w, height=prog_h,
                         bg=bg, bd=0, highlightthickness=0)
        # (placed into pgroup by _draw_row_progress when work begins)

        # Badges live on `inner` and are place()'d so their width never
        # affects the bar's centered position.
        skip_badge = tk.Label(inner, text="", font=self.font(9, True),
                              bg=C["bg4"], fg=C["text2"],
                              padx=self.px(8), pady=self.px(3))
        fail_badge = tk.Label(inner, text="", font=self.font(9, True),
                              bg=C["red_dim"], fg=C["bg"],
                              padx=self.px(8), pady=self.px(3),
                              cursor="hand2")
        fail_badge.bind("<Button-1>",
                        lambda e, p=path: self._open_failures_dialog(p))
        # Right expanding spacer — the other half of the slack. With the
        # two equal spacers + fixed slot, pgroup sits dead-centre and at
        # the same x for every row.
        rspacer = tk.Frame(inner, bg=bg)
        rspacer.pack(side="left", fill="x", expand=True)

        # Both badges start hidden; _draw_row_progress shows/places them
        # (and the canvas) based on whether work has been done.
        self._batch_row_widgets[path] = {
            "canvas": prog, "skip": skip_badge, "fail": fail_badge,
            "pgroup": pgroup,
        }
        # Pre-paint with current state if we have any (mid-batch row rebuild).
        st = self._batch_row_state.get(path)
        # Defer the initial draw one tick so the canvas has a real width.
        self.after(20, self._draw_row_progress, path,
                   item.get("color"),
                   (st or {}).get("processed", 0),
                   (st or {}).get("total", 0),
                   (st or {}).get("done", 0),
                   (st or {}).get("skipped", 0),
                   (st or {}).get("errors", 0))

        # color swatch — when the row has outline_off set, overlay a "⊘"
        # so the user can see at a glance that the color is purely
        # organisational and won't be baked into icons. The swatch keeps
        # its color so the row's tint identity remains intact.
        cur_col = item.get("color") or C["bg3"]
        outline_off = bool(item.get("outline_off", False))
        sw_text = "⊘" if outline_off else " "
        # Auto-contrast the ⊘ against the swatch color so it's always
        # visible (dark mark on bright tag, white on dim/empty swatch).
        sw_fg = self._readable_fg(cur_col) if outline_off else cur_col
        sw = tk.Label(inner, text=sw_text, bg=cur_col, fg=sw_fg,
                      font=self.font(10, True),
                      width=3, height=1,
                      cursor="hand2", relief="flat",
                      highlightthickness=1, highlightbackground=C["border"])
        sw.pack(side="left", padx=(self.px(10), 0), pady=self.px(2))
        sw.bind("<Button-1>", lambda e, i=idx, w=sw: self._open_color_menu(i, w))
        # Canvas starts hidden; _draw_row_progress place()s it to fill the
        # fixed pgroup slot when the first tick arrives with total > 0.
        # (It was never packed/placed, so nothing to forget here.)

        # remove ✕ — invisible by default (fg matches bg), revealed on row hover
        rx = tk.Label(inner, text="✕", font=self.font(11), bg=bg, fg=bg,
                      cursor="hand2", padx=self.px(8))
        rx.pack(side="left", padx=(self.px(4), 0))
        rx.bind("<Button-1>", lambda e, i=idx: self._batch_remove(i))

        # ── Row-level hover: lift bg + reveal the ✕ ──
        # Hover bg is a brighter tint of the same color (more saturated) — keeps
        # the row's color identity instead of jumping to a generic gray.
        hover_base = C["row_hover"] if base_bg == C["bg2"] else C["hover"]
        hover_bg   = self._tint_bg(item.get("color"), hover_base, alpha=0.20)
        # Note: `prog` (the progress canvas) is included so its own bg follows
        # the hover, but its drawn rectangles cover the full area so visually
        # the canvas content stays constant and doesn't need a redraw.
        widgets_to_repaint = [row, inner, col1, title_row, title_lbl, path_lbl, prog]
        def _row_enter(e, _row=row, _in=inner, _ws=widgets_to_repaint,
                       _rx=rx, _b=bg, _hb=hover_bg):
            for w in (_row, _in) + tuple(_ws):
                try: w.config(bg=_hb)
                except Exception: pass
            _rx.config(bg=_hb, fg=C["text3"])
        def _row_leave(e, _row=row, _in=inner, _ws=widgets_to_repaint,
                       _rx=rx, _b=bg):
            for w in (_row, _in) + tuple(_ws):
                try: w.config(bg=_b)
                except Exception: pass
            _rx.config(bg=_b, fg=_b)
        # bind on every cell (otherwise leaving for a child fires Leave on row)
        for w in (row, inner, col1, title_row, title_lbl, path_lbl, prog):
            w.bind("<Enter>", _row_enter, add="+")
            w.bind("<Leave>", _row_leave, add="+")
        # ✕-specific hover: red tint when directly over it
        rx.bind("<Enter>", lambda e, w=rx: w.config(fg=C["red"]), add="+")
        rx.bind("<Leave>", lambda e, w=rx, _b=bg: w.config(fg=C["text3"]), add="+")

        # ── interactions ──
        # double-click title → inline-rename overlay
        title_lbl.bind("<Double-Button-1>",
            lambda e, i=idx, lbl=title_lbl, parent=title_row: self._inline_rename(i, lbl, parent))
        # right-click anywhere on the row → context menu
        for w in (row, inner, col1, title_row, title_lbl, path_lbl):
            w.bind("<Button-3>", lambda e, i=idx, ttl=title_lbl, par=title_row:
                   self._batch_row_menu(e, i, ttl, par))

    # ─── per-row progress (used by the batch worker) ─────────────────────
    def _draw_row_progress(self, path, color, processed, total,
                            done, skipped, errors):
        """Repaint the row's progress group. The row owns three widgets now,
        all under self._batch_row_widgets[path]:
          • canvas — the fill bar with centered "X/Y" text
          • skip   — "⊝ N existing" badge (info, not clickable). Hidden when N=0.
          • fail   — "✗ N failed"   badge (red, clickable → opens detail dialog).
                     Hidden when N=0.
        Pack/forget keeps the row tidy so an entry that ran cleanly only shows
        the bar; the moment something gets skipped or fails, the relevant chip
        snaps in to the right of the bar."""
        widgets = self._batch_row_widgets.get(path)
        if not widgets: return
        canvas     = widgets.get("canvas")
        skip_badge = widgets.get("skip")
        fail_badge = widgets.get("fail")
        try:
            if not (canvas and canvas.winfo_exists()): return
        except Exception:
            return

        pgroup = widgets.get("pgroup")

        # ── Idle row: nothing processed yet → hide bar + badges. The
        # fixed-size pgroup slot stays (keeps every row's geometry
        # identical) but renders empty/invisible.
        if total <= 0:
            for wdg in (canvas, skip_badge, fail_badge):
                try:
                    if wdg and wdg.winfo_exists() and wdg.winfo_ismapped():
                        wdg.place_forget()
                except Exception: pass
            return

        # Show the canvas filling its fixed pgroup slot.
        if not canvas.winfo_ismapped():
            try:
                canvas.place(in_=pgroup, x=0, y=0,
                              relwidth=1, relheight=1)
            except Exception: pass

        # ── 1. progress bar ──
        canvas.update_idletasks()
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        if w <= 1 or h <= 1:
            # Canvas hasn't been laid out yet — try again shortly.
            self.after(40, self._draw_row_progress, path, color,
                       processed, total, done, skipped, errors)
            return
        canvas.delete("all")
        # Track (subtle dark well) — slightly darker than the row bg.
        track_col = self._tint_bg(color, C["bg"], alpha=0.10)
        canvas.create_rectangle(0, 0, w, h, fill=track_col, outline="")
        pct = max(0.0, min(1.0, processed / total))
        fill_w = int(w * pct)
        if errors > 0:
            fill_col = C["red_dim"]
        elif processed >= total and done > 0:
            fill_col = C["green_dim"]
        elif processed > 0:
            fill_col = color or C["teal"]
        else:
            fill_col = track_col
        if fill_w > 0:
            canvas.create_rectangle(0, 0, fill_w, h, fill=fill_col, outline="")
        txt = f"{processed}/{total}"
        bg_at_center = (fill_col if processed / total > 0.5 else track_col)
        canvas.create_text(w // 2, h // 2, text=txt,
                            font=self.mono(9, True),
                            fill=self._readable_fg(bg_at_center))

        # ── 2. skipped / failed badges ──
        # place()'d relative to the fixed pgroup slot so they trail the
        # bar's RIGHT edge without ever shifting the bar. skip sits at
        # pgroup's right edge; fail sits after skip (or at pgroup's edge
        # when skip is hidden). gap controls spacing.
        gap = self.px(6)
        skip_on = False
        try:
            if skipped > 0 and skip_badge and skip_badge.winfo_exists():
                skip_badge.config(text=f"⊝ {skipped} existing")
                skip_badge.place(in_=pgroup, relx=1.0, rely=0.5,
                                  x=gap, anchor="w")
                # Raise above the spacer frames — they're created AFTER
                # the badges, so without this an empty ~1px spacer Frame
                # sits stacked on top and draws a thin line across the
                # badge text where the badge overflows into it.
                skip_badge.lift()
                skip_on = True
            elif skip_badge and skip_badge.winfo_exists():
                if skip_badge.winfo_ismapped():
                    skip_badge.place_forget()
        except Exception: pass
        try:
            if errors > 0 and fail_badge and fail_badge.winfo_exists():
                fail_badge.config(text=f"✗ {errors} failed")
                if skip_on:
                    # Sit just right of the skip badge.
                    fail_badge.place(in_=skip_badge, relx=1.0, rely=0.5,
                                      x=self.px(4), anchor="w")
                else:
                    fail_badge.place(in_=pgroup, relx=1.0, rely=0.5,
                                      x=gap, anchor="w")
                fail_badge.lift()
            elif fail_badge and fail_badge.winfo_exists():
                if fail_badge.winfo_ismapped():
                    fail_badge.place_forget()
        except Exception: pass

    def _open_failures_dialog(self, entry_path):
        """Pop a small Toplevel listing every subfolder of `entry_path` that
        failed during the most recent batch run, with the failure reason and
        an 'Open in Explorer' button per row. Friendlier than scrolling the
        log to find what went wrong."""
        fails = self._batch_row_failures.get(entry_path, [])
        if not fails:
            messagebox.showinfo(
                "No failures",
                "Nothing has failed for this entry.",
                parent=self)
            return
        win = tk.Toplevel(self)
        win.title(f"Failures · {os.path.basename(entry_path) or entry_path}")
        win.configure(bg=C["bg"])
        win.transient(self)
        try: win.iconbitmap(APP_ICO)
        except Exception: pass
        # Reasonable size relative to the main window
        sw = max(640, int(self.winfo_width()  * 0.55))
        sh = max(420, int(self.winfo_height() * 0.55))
        win.geometry(f"{sw}x{sh}")
        # Apply the same dark-titlebar treatment as the main window so the
        # dialog doesn't flash a white chrome on Win11.
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            v = ctypes.c_int(1)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(v), 4) == 0:
                    break
        except Exception: pass

        pad = self.px(16)
        # Header
        hdr = tk.Frame(win, bg=C["bg"]); hdr.pack(fill="x", padx=pad, pady=(pad, self.px(6)))
        tk.Label(hdr, text=f"{len(fails)} failed", font=self.font(13, True),
                 bg=C["bg"], fg=C["red"]).pack(side="left")
        tk.Label(hdr, text=os.path.basename(entry_path) or entry_path,
                 font=self.font(10), bg=C["bg"], fg=C["text2"]
                 ).pack(side="left", padx=(self.px(10), 0))
        tk.Frame(win, bg=C["border"], height=1).pack(fill="x", padx=pad)

        # Scrollable list
        wrap = tk.Frame(win, bg=C["bg"]); wrap.pack(fill="both", expand=True,
                                                    padx=pad, pady=self.px(8))
        cv = tk.Canvas(wrap, bg=C["bg"], bd=0, highlightthickness=0)
        cv.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(wrap, orient="vertical",
                            style="Dark.Vertical.TScrollbar",
                            command=cv.yview)
        sb.pack(side="right", fill="y", padx=(self.px(2), 0))
        cv.configure(yscrollcommand=sb.set)
        inner = tk.Frame(cv, bg=C["bg"])
        inner_id = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(inner_id, width=e.width))
        # mouse-wheel scrolling for the dialog
        def _on_wheel(e):
            cv.yview_scroll(int(-e.delta / 120), "units")
        cv.bind("<MouseWheel>", _on_wheel)
        inner.bind("<MouseWheel>", _on_wheel)

        # Build a row for each failure
        for i, (folder, reason) in enumerate(fails):
            r_bg = C["bg2"] if i % 2 == 0 else C["bg3"]
            r = tk.Frame(inner, bg=r_bg, padx=self.px(12), pady=self.px(8))
            r.pack(fill="x", pady=(0, self.px(2)))
            top = tk.Frame(r, bg=r_bg); top.pack(fill="x")
            tk.Label(top, text=os.path.basename(folder) or folder,
                     font=self.font(10, True), bg=r_bg, fg=C["text"],
                     anchor="w").pack(side="left")
            # Open-in-Explorer pill, right-aligned
            opn = self._make_pill(top, "OPEN", C["bg4"], C["text"],
                                   C["teal"], C["bg"],
                                   lambda p=folder: self._open_in_explorer(p),
                                   font=self.font(8, True),
                                   padx=self.px(10), pady=self.px(3))
            opn.pack(side="right")
            # Path (mono, smaller)
            tk.Label(r, text=folder, font=self.mono(8),
                     bg=r_bg, fg=C["text3"], anchor="w").pack(fill="x",
                                                               pady=(self.px(2), 0))
            # Reason (red-ish)
            tk.Label(r, text=f"✗  {reason}", font=self.font(9),
                     bg=r_bg, fg=C["red"], anchor="w", wraplength=sw - self.px(80),
                     justify="left").pack(fill="x", pady=(self.px(2), 0))

        # Close button
        close_row = tk.Frame(win, bg=C["bg"]); close_row.pack(fill="x",
                                                              padx=pad,
                                                              pady=(self.px(4), pad))
        cl = self._make_pill(close_row, "CLOSE", C["bg3"], C["text"],
                              C["hover"], C["text"], win.destroy,
                              font=self.font(9, True),
                              padx=self.px(18), pady=self.px(6))
        cl.pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())
        win.focus_set()

    # ─── alternates browser (Single tab) ─────────────────────────────────
    def _open_others_dialog(self):
        """Two-section browser of saved icon alternates.

        Layout:
          • CURRENTLY ACTIVE — single big tile at the top, green-bordered,
            labeled "ACTIVE" with a check mark, NOT clickable. Sits on its
            own so the user can never confuse it with a swap target.
          • SAVED ALTERNATES — grid of smaller tiles, purple-bordered,
            click-to-swap. Numbered 1..N.

        Window centers itself over the main app (was opening at the
        monitor's top-left). Larger active tile makes the "this is what
        you're using right now" status unmissable."""
        folder = (self._folder_single_var.get() or "").strip().strip('"')
        if not folder or not os.path.isdir(folder):
            messagebox.showinfo(
                "No folder",
                "Pick a folder on the Single tab first.",
                parent=self)
            return
        alts = _list_alternates(folder)
        active_ico = os.path.join(folder, "video-icon.ico")
        has_active = os.path.exists(active_ico)
        if not alts and not has_active:
            messagebox.showinfo(
                "No alternates",
                "This folder doesn't have any saved icon alternates yet.\n\n"
                "Generate icons with “Save Icon Alternates” ON (Settings) and\n"
                "every regenerated icon's predecessor will be archived here.",
                parent=self)
            return

        win = tk.Toplevel(self)
        win.title(f"Icon alternates · {os.path.basename(folder) or folder}")
        win.configure(bg=C["bg"])
        win.transient(self)
        try: win.iconbitmap(APP_ICO)
        except Exception: pass

        # ── Center on parent ──────────────────────────────────────────
        # Compute size first, then center against the main app's actual
        # screen position so the popup never lands at the monitor's
        # top-left corner (which was happening because we never set +x+y).
        sw = max(760, int(self.winfo_width()  * 0.70))
        sh = max(560, int(self.winfo_height() * 0.75))
        self.update_idletasks()
        px = self.winfo_rootx()
        py = self.winfo_rooty()
        pw = self.winfo_width()
        ph = self.winfo_height()
        wx = max(0, px + (pw - sw) // 2)
        wy = max(0, py + (ph - sh) // 2)
        win.geometry(f"{sw}x{sh}+{wx}+{wy}")

        # Dark titlebar (Windows 10/11 DWM)
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            v = ctypes.c_int(1)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(v), 4) == 0:
                    break
        except Exception: pass

        # ── Header ────────────────────────────────────────────────────
        pad = self.px(20)
        hdr = tk.Frame(win, bg=C["bg"])
        hdr.pack(fill="x", padx=pad, pady=(pad, self.px(8)))
        tk.Label(hdr, text="ICON ALTERNATES",
                 font=self.font(13, True),
                 bg=C["bg"], fg=C["accent"]).pack(side="left")
        tk.Label(hdr, text=os.path.basename(folder) or folder,
                 font=self.font(10),
                 bg=C["bg"], fg=C["text2"]
                 ).pack(side="left", padx=(self.px(12), 0))
        # Right-side count chip
        chip_txt = (f"{len(alts)} saved · 1 active" if has_active
                    else f"{len(alts)} saved")
        tk.Label(hdr, text=chip_txt, font=self.font(9, True),
                 bg=C["bg3"], fg=C["text"],
                 padx=self.px(10), pady=self.px(4)
                 ).pack(side="right")
        tk.Frame(win, bg=C["border"], height=1).pack(fill="x", padx=pad)

        # ── Scrollable body (single canvas + scrollbar) ───────────────
        wrap = tk.Frame(win, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=pad, pady=self.px(10))
        cv = tk.Canvas(wrap, bg=C["bg"], bd=0, highlightthickness=0)
        cv.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(wrap, orient="vertical",
                            style="Dark.Vertical.TScrollbar",
                            command=cv.yview)
        sb.pack(side="right", fill="y", padx=(self.px(4), 0))
        cv.configure(yscrollcommand=sb.set)
        inner = tk.Frame(cv, bg=C["bg"])
        inner_id = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(inner_id, width=e.width))
        def _wheel(e): cv.yview_scroll(int(-e.delta / 120), "units")
        for w in (cv, inner): w.bind("<MouseWheel>", _wheel)

        # Keep PhotoImage refs alive
        self._others_thumb_imgs = []

        # Thumbnail builder shared by both sections.
        def _ico_to_thumb(p, sz):
            try:
                im = Image.open(p)
                try:
                    if hasattr(im, "ico") and getattr(im.ico, "sizes", None):
                        sizes = sorted(im.ico.sizes(),
                                        key=lambda s: s[0] * s[1], reverse=True)
                        if sizes:
                            im.size = sizes[0]
                except Exception: pass
                im = im.convert("RGBA").resize((sz, sz), Image.LANCZOS)
                return ImageTk.PhotoImage(im)
            except Exception:
                ph = Image.new("RGBA", (sz, sz), (40, 40, 46, 255))
                return ImageTk.PhotoImage(ph)

        # ── One unified grid: ACTIVE tile in the top-left, alternates after ──
        # No section headers — the active tile carries its own visual
        # identity (green border + ✓ ACTIVE badge) so it can't be confused
        # with the swap-target alternates beside it.
        # Tip line above the grid telling the user what's clickable.
        if alts or has_active:
            tip = tk.Frame(inner, bg=C["bg"])
            tip.pack(fill="x", pady=(0, self.px(10)))
            tk.Label(tip, text="click an alternate to swap   ·   "
                            "right-click an alternate to delete",
                     font=self.font(9), bg=C["bg"], fg=C["text3"], anchor="w"
                     ).pack(side="left")

        # Tile size — same for active and alternates so the grid stays tidy.
        cols_per_row = 4
        thumb_sz = max(self.px(110),
                        min(self.px(180),
                            (sw - pad * 2 - self.px(40)) // cols_per_row
                            - self.px(24)))

        row_frame = None
        col = 0

        def _new_row():
            nonlocal row_frame, col
            row_frame = tk.Frame(inner, bg=C["bg"])
            row_frame.pack(fill="x", pady=(0, self.px(10)), anchor="w")
            col = 0

        def _bump_col():
            nonlocal col
            col += 1
            if col >= cols_per_row:
                _new_row()

        # ── Tile 1: ACTIVE (top-left) ──
        if has_active:
            _new_row()
            active_ph = _ico_to_thumb(active_ico, thumb_sz)
            self._others_thumb_imgs.append(active_ph)
            tile = tk.Frame(row_frame, bg=C["bg2"],
                             highlightbackground=C["green"],
                             highlightthickness=3,
                             padx=self.px(10), pady=self.px(10))
            tile.pack(side="left", padx=(0, self.px(10)))
            tk.Label(tile, image=active_ph, bg=C["bg2"]).pack()
            tk.Label(tile, text="✓  ACTIVE", font=self.font(11, True),
                     bg=C["bg2"], fg=C["green"]
                     ).pack(pady=(self.px(8), 0))
            tk.Label(tile, text="video-icon.ico",
                     font=self.mono(8), bg=C["bg2"], fg=C["text3"]
                     ).pack()
            _bump_col()

        # ── Tiles 2..N: ALTERNATES ──
        if alts:
            for n, ico_p, _src_p in alts:
                if row_frame is None: _new_row()
                ph = _ico_to_thumb(ico_p, thumb_sz)
                self._others_thumb_imgs.append(ph)
                # NOTE: highlightthickness is kept CONSTANT (3) and only
                # the colour changes on hover. Changing the thickness on
                # hover grew every tile by 1px per side and reflowed the
                # whole grid — the "items shift around" bug.
                tile = tk.Frame(row_frame, bg=C["bg2"],
                                 highlightbackground=C["purple"],
                                 highlightthickness=3,
                                 padx=self.px(10), pady=self.px(10),
                                 cursor="hand2")
                tile.pack(side="left", padx=(0, self.px(10)))
                ic = tk.Label(tile, image=ph, bg=C["bg2"], cursor="hand2")
                ic.pack()
                tk.Label(tile, text=f"ALT  #{n}", font=self.font(11, True),
                         bg=C["bg2"], fg=C["purple"]
                         ).pack(pady=(self.px(8), 0))
                tk.Label(tile, text=f"video-icon-{n}.ico",
                         font=self.mono(8), bg=C["bg2"], fg=C["text3"]
                         ).pack()
                # Bind click + hover + right-click on every child so the
                # whole tile reads as one hit-target. Left-click = swap;
                # right-click = delete (with confirm).
                children = (tile, ic) + tuple(tile.winfo_children())
                for w in children:
                    w.bind("<Button-1>",
                        lambda e, p=ico_p, ww=win: self._swap_alternate(p, ww))
                    w.bind("<Button-3>",
                        lambda e, p=ico_p, num=n, ww=win:
                            self._delete_alternate(p, num, ww))
                    w.bind("<Enter>",
                        lambda e, t=tile: t.config(highlightbackground=C["teal"]))
                    w.bind("<Leave>",
                        lambda e, t=tile: t.config(highlightbackground=C["purple"]))
                _bump_col()
        elif not has_active:
            # No alternates AND no active — soft empty state.
            empty = tk.Frame(inner, bg=C["bg"])
            empty.pack(fill="x", pady=self.px(20))
            tk.Label(empty, text="No saved alternates yet",
                     font=self.font(11, True),
                     bg=C["bg"], fg=C["text2"]).pack()
            tk.Label(empty,
                     text="Regenerate the icon with “Save Icon Alternates” ON (Settings)\n"
                          "and the previous one will be archived here.",
                     font=self.font(9), bg=C["bg"], fg=C["text3"],
                     justify="center").pack(pady=(self.px(4), 0))

        # ── Footer ────────────────────────────────────────────────────
        foot = tk.Frame(win, bg=C["bg"])
        foot.pack(fill="x", padx=pad, pady=(self.px(4), pad))
        cl = self._make_pill(foot, "CLOSE", C["bg3"], C["text"],
                              C["hover"], C["text"], win.destroy,
                              font=self.font(9, True),
                              padx=self.px(20), pady=self.px(6))
        cl.pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())
        win.focus_set()

    def _swap_alternate(self, alt_ico_path, dialog_win):
        """Swap the chosen alternate with the active video-icon.ico. The
        previous active (and its source sidecar) lands in the alt's slot,
        so the same alternate number is reused — only the contents flip.

        After the swap, the dialog is rebuilt so the user can see the new
        active and continue browsing."""
        folder = (self._folder_single_var.get() or "").strip().strip('"')
        if not folder or not os.path.isdir(folder):
            messagebox.showerror("Folder gone",
                "The Single-tab folder no longer exists.", parent=dialog_win)
            return
        cur_ico = os.path.join(folder, "video-icon.ico")
        cur_src = os.path.join(folder, SOURCE_FRAME_FILENAME)
        # Determine the alternate's source-sidecar path from its filename:
        #   .../other-icon/video-icon-3.ico  →  video-icon-3-source.png
        alt_dir  = os.path.dirname(alt_ico_path)
        alt_stem = os.path.splitext(os.path.basename(alt_ico_path))[0]
        alt_src  = os.path.join(alt_dir, f"{alt_stem}-source.png")

        # Drop hidden+system attrs on the source files so move can proceed.
        for p in (cur_src, alt_src):
            if os.path.exists(p):
                subprocess.run(["attrib", "-h", "-s", p],
                                capture_output=True, creationflags=NW)

        # Three-way swap via temp filename so we never have two files with
        # the same name on disk at once.
        try:
            if os.path.exists(cur_ico):
                tmp_ico = os.path.join(alt_dir, "_swap_tmp.ico")
                shutil.move(cur_ico, tmp_ico)
                shutil.move(alt_ico_path, cur_ico)
                shutil.move(tmp_ico, alt_ico_path)
            else:
                # No active currently — just promote the alt.
                shutil.move(alt_ico_path, cur_ico)
        except Exception as ex:
            messagebox.showerror("Swap failed", str(ex), parent=dialog_win)
            return

        # Same dance for the source sidecar (best-effort, non-fatal).
        try:
            cur_has = os.path.exists(cur_src)
            alt_has = os.path.exists(alt_src)
            if cur_has and alt_has:
                tmp_src = os.path.join(alt_dir, "_swap_tmp_source.png")
                shutil.move(cur_src, tmp_src)
                shutil.move(alt_src, cur_src)
                shutil.move(tmp_src, alt_src)
            elif alt_has and not cur_has:
                shutil.move(alt_src, cur_src)
            elif cur_has and not alt_has:
                shutil.move(cur_src, alt_src)
        except Exception:
            pass

        # Re-mark the new active source as hidden+system (consistent with
        # _save_source_frame behavior). And the file that landed in the
        # alt slot stays plain — alternates aren't hidden.
        if os.path.exists(cur_src):
            subprocess.run(["attrib", "+h", "+s", cur_src],
                            capture_output=True, creationflags=NW)

        # Bump desktop.ini timestamp so Explorer picks up the change.
        write_desktop_ini(folder)

        self._append_log(f"↔  swapped active ↔ {os.path.basename(alt_ico_path)}",
                          "ok")
        # Rebuild the dialog so the new ACTIVE thumbnail reflects the swap.
        try: dialog_win.destroy()
        except Exception: pass
        self._refresh_others_btn()
        # Refresh the COMPARE preview if it's currently visible — it would
        # otherwise still show the OLD active icon.
        if (self._video_path and self._video_dur > 0
                and self._frame_mode.get() == "manual"
                and self._frame_time is not None):
            self._do_preview_at(self._frame_time)
        # Re-open the dialog so the user can keep browsing.
        self._open_others_dialog()

    def _delete_alternate(self, alt_ico_path, alt_num, dialog_win):
        """Right-click handler on an alternate tile. Confirms with the user,
        then deletes both the .ico AND its source-frame sidecar from the
        other-icon/ folder. Refreshes the dialog so the deleted tile
        disappears immediately."""
        if not os.path.exists(alt_ico_path):
            messagebox.showerror("Already gone",
                f"video-icon-{alt_num}.ico no longer exists.",
                parent=dialog_win)
            try: dialog_win.destroy()
            except Exception: pass
            self._open_others_dialog()
            return
        if not messagebox.askyesno(
                "Delete alternate?",
                f"Permanently delete ALT #{alt_num} ?\n\n"
                f"video-icon-{alt_num}.ico\n\n"
                f"This cannot be undone.",
                parent=dialog_win):
            return
        # Pair up the source sidecar — same naming convention as _swap.
        alt_dir  = os.path.dirname(alt_ico_path)
        alt_stem = os.path.splitext(os.path.basename(alt_ico_path))[0]
        alt_src  = os.path.join(alt_dir, f"{alt_stem}-source.png")
        try:
            os.remove(alt_ico_path)
        except Exception as ex:
            messagebox.showerror("Delete failed", str(ex), parent=dialog_win)
            return
        # Best-effort sidecar removal (non-fatal if missing).
        try:
            if os.path.exists(alt_src):
                os.remove(alt_src)
        except Exception: pass
        self._append_log(f"✗  deleted ALT #{alt_num} "
                          f"({os.path.basename(alt_ico_path)})", "warn")
        # Rebuild the dialog so the gap closes.
        try: dialog_win.destroy()
        except Exception: pass
        self._refresh_others_btn()
        self._open_others_dialog()

    def _open_in_explorer(self, folder):
        """Open `folder` in Windows Explorer with no console flash. If the
        folder no longer exists (rename, move, manual delete) we silently
        fall back to selecting its parent."""
        if not folder: return
        target = folder
        if not os.path.exists(folder):
            # Try the parent — better than a "not found" dialog.
            target = os.path.dirname(folder) or folder
        try:
            subprocess.Popen(["explorer", target], creationflags=NW)
        except Exception as ex:
            messagebox.showerror("Could not open Explorer",
                                  f"{target}\n\n{ex}", parent=self)

    def _update_row_progress(self, path, processed, total,
                              done, skipped, errors):
        """Public hook called from the batch worker (via self.after).
        Persists state so re-renders pick it up, then repaints the canvas."""
        # Look up the row's current color — needed for fill tint.
        color = None
        for it in self._batch_queue:
            if it.get("path") == path:
                color = it.get("color"); break
        self._batch_row_state[path] = {
            "processed": processed, "total": total,
            "done": done, "skipped": skipped, "errors": errors,
        }
        self._draw_row_progress(path, color, processed, total,
                                 done, skipped, errors)

    def _set_skip(self, v):
        # Segmented control handles its own animation — just persist.
        self.cfg["skip_existing"] = v
        self._schedule_cfg_save()

    def _set_split(self, v):
        self.cfg["auto_split_videos"] = v
        self._schedule_cfg_save()

    def _set_outline(self, v):
        # Global "bake colored ring into icon" toggle. Doesn't affect the
        # color tag stripe/swatch on the row — those are UI-only.
        self.cfg["use_outline"] = v
        self._schedule_cfg_save()
        # Keep the batch "result" preview in sync if it's currently built.
        try: self._update_batch_run_preview()
        except Exception: pass

    def _set_save_alternates(self, v):
        # Toggles archiving the previous icon to other-icon/ when re-generating.
        self.cfg["save_alternates"] = v
        self._schedule_cfg_save()
        # Also refresh the OTHERS button's count if the Single tab is showing.
        self._refresh_others_btn()

    def _set_vr_auto_crop(self, v):
        # Toggles auto-detecting SBS/OU VR frames and cropping to one eye.
        self.cfg["vr_auto_crop"] = v
        self._schedule_cfg_save()

    def _start_batch(self):
        if self._batch_running:
            self._append_log("⚠  Batch is already running", "warn"); return
        if not self._batch_queue:
            self._append_log("✗  Add at least one folder to the batch queue first", "err"); return
        ffmpeg, magick, ffprobe = self._tool_paths()
        if not (ffmpeg and magick): return
        self._batch_done.clear(); self._batch_skipped.clear(); self._batch_errors.clear()
        self._batch_done_v.set("0"); self._batch_skipped_v.set("0"); self._batch_errors_v.set("0")
        # Wipe per-row counters so previous runs don't leak into a fresh start.
        # (worker re-initialises each row to 0/total once it's enumerated dirs)
        self._batch_row_state.clear()
        self._batch_row_failures.clear()
        for it in self._batch_queue:
            self._update_row_progress(it["path"], 0, 0, 0, 0, 0)
        self._batch_running = True
        self._update_status()
        if hasattr(self, "_batch_run_b") and self._batch_run_b.winfo_exists():
            self._batch_run_b.config(text="⏳  Running…", bg=C["neutral"])
        skip = self.cfg.get("skip_existing", True)
        # snapshot the queue so live edits during a run don't mutate iteration
        queue_copy = [dict(it) for it in self._batch_queue]
        threading.Thread(target=self._batch_worker,
                         args=(queue_copy, ffmpeg, ffprobe, magick, skip),
                         daemon=True).start()

    def _batch_worker(self, queue, ffmpeg, ffprobe, magick, skip_existing):
        """Process every folder in `queue`. For each entry, walks its subfolders too,
        but applies the entry's rename + color only to the entry's TOP folder
        (subfolders just get the default icon, no rename/tint).

        If auto_split_videos is enabled, loose videos at the top level are first
        moved into per-video subfolders (named after the video file sans ext)
        — those subfolders are then picked up by the recursive walk.

        Per-entry progress is reported live via _update_row_progress so each
        row's mini progress bar advances independently."""
        log_ui = lambda m, t="": self.after(0, self._append_log, m, t)
        auto_split = self.cfg.get("auto_split_videos", True)

        # ── Phase 1: do auto-split FIRST (it mutates the dir tree), then build
        # per-entry plans. Each entry knows its own folder list + stable path.
        # Folders carry (path, tint, rename, outline_off) — outline_off is the
        # row-level toggle that suppresses the colored ring even when a
        # color tag is set. ──
        entry_plans = []
        for entry in queue:
            top = entry["path"]
            tint     = entry.get("color")
            rename   = (entry.get("rename") or "").strip() or None
            row_off  = bool(entry.get("outline_off", False))
            if auto_split:
                auto_split_loose_videos(top, log_ui)
            folders = [(top, tint, rename, row_off)]
            try:
                for dirpath, _, _ in os.walk(top):
                    if dirpath != top:
                        folders.append((dirpath, tint, None, row_off))
            except Exception as ex:
                self.after(0, self._append_log, f"✗  cannot walk {top}: {ex}", "err")
            entry_plans.append({"path": top, "folders": folders})
            # Initialise this row to 0 / total so users see "0/N" immediately.
            self.after(0, self._update_row_progress, top, 0, len(folders), 0, 0, 0)

        grand_total = sum(len(p["folders"]) for p in entry_plans)
        self.after(0, self._append_log,
                   f"▸ Batch: {len(queue)} entries → {grand_total} folders to process", "head")
        self.after(0, self._append_log, "─" * 60, "sep")

        # ── Phase 2: process. Track per-entry counters AND a global tick. ──
        # Per-entry failure list: list of (folder, reason). The fail badge
        # opens a dialog that shows these.
        self._batch_row_failures = {p["path"]: [] for p in entry_plans}
        grand_done = 0
        # Honor the global "color outline ring" toggle. When OFF we drop
        # any per-row tint so the icon comes out with the default 1px
        # border — same as if the user had cleared the color tag.
        use_outline     = self.cfg.get("use_outline", True)
        save_alternates = self.cfg.get("save_alternates", True)
        for plan in entry_plans:
            entry_path = plan["path"]
            folders = plan["folders"]
            e_total = len(folders)
            e_done = e_skipped = e_errors = 0
            for j, (folder, tint, rename, row_off) in enumerate(folders, 1):
                # Row-level "Outline OFF" trumps color tag and global toggle.
                # Otherwise honor the global use_outline.
                if row_off:
                    effective_tint = None
                else:
                    effective_tint = tint if use_outline else None
                result, _final, reason = process_folder(
                    folder, ffmpeg, magick, ffprobe,
                    log_ui,
                    skip_existing=skip_existing,
                    tint_hex=effective_tint, rename_to=rename,
                    save_alternates=save_alternates,
                    vr_crop=self.cfg.get("vr_auto_crop", True))
                if   result == "ok":   self._batch_done.append(folder);    e_done    += 1
                elif result == "skip": self._batch_skipped.append(folder); e_skipped += 1
                else:
                    self._batch_errors.append(folder);  e_errors  += 1
                    self._batch_row_failures[entry_path].append(
                        (folder, reason or "unknown error"))
                grand_done += 1
                # per-row progress (this entry only)
                self.after(0, self._update_row_progress, entry_path,
                           j, e_total, e_done, e_skipped, e_errors)
                # global progress bar at the bottom
                self.after(0, self._batch_tick, grand_done, grand_total)
        self.after(0, self._batch_finish)

    def _show_batch_track(self):
        """Make the global batch progress bar visible. Idempotent."""
        if not (hasattr(self, "_batch_track")
                and self._batch_track.winfo_exists()):
            return
        if self._batch_track.winfo_ismapped(): return
        pad, top_pad = getattr(self, "_batch_track_padding",
                                (self.px(18), self.px(4)))
        # Pack BEFORE the run-button row (brow) so the bar sits above it.
        # We can't use after= here because brow lives later in the parent;
        # the pack-defaults put new children at the end. So instead we
        # use 'before' against the run-button row if we have a ref.
        try:
            if hasattr(self, "_batch_run_b") and self._batch_run_b.winfo_exists():
                # Walk up to brow (the parent of the run button).
                brow = self._batch_run_b.master
                self._batch_track.pack(fill="x", padx=pad, pady=(top_pad, 0),
                                        before=brow)
                return
        except Exception: pass
        self._batch_track.pack(fill="x", padx=pad, pady=(top_pad, 0))

    def _hide_batch_track(self):
        """Pack-forget the global batch bar. Idempotent."""
        if (hasattr(self, "_batch_track")
                and self._batch_track.winfo_exists()
                and self._batch_track.winfo_ismapped()):
            self._batch_track.pack_forget()

    def _batch_tick(self, done, total):
        self._batch_done_v.set(str(len(self._batch_done)))
        self._batch_skipped_v.set(str(len(self._batch_skipped)))
        self._batch_errors_v.set(str(len(self._batch_errors)))
        if not (hasattr(self, "_batch_track") and self._batch_track.winfo_exists()):
            return
        if total <= 0: return
        # Surface the bar on first tick (it starts hidden).
        self._show_batch_track()
        self._batch_track.update_idletasks()
        w = self._batch_track.winfo_width()
        h = self._batch_track.winfo_height()
        pct = done * 100 // total
        fill_w = int(w * done / total)
        # update fill rect
        self._batch_track.coords(self._batch_pbar_id, 0, 0, fill_w, h)
        # update percentage text
        self._batch_track.itemconfig(self._batch_pbar_text,
                                      text=f"{pct}%   ({done} / {total})")
        # raise text above fill so it's always visible
        self._batch_track.tag_raise(self._batch_pbar_text)

    def _batch_finish(self):
        self._append_log("═" * 60, "sep")
        ok_count = len(self._batch_done)
        self._append_log(
            f"  ✓ Done: {ok_count}   "
            f"⚪ Skipped: {len(self._batch_skipped)}   "
            f"✗ Errors: {len(self._batch_errors)}", "head")
        if self._batch_errors:
            self._append_log("  Failed folders:", "err")
            for e in self._batch_errors:
                self._append_log(f"    • {e}", "err")
        self._batch_running = False
        if hasattr(self, "_batch_run_b") and self._batch_run_b.winfo_exists():
            self._batch_run_b.config(text="▶  Run Batch", bg=C["green"])
        # Hide the global progress bar — only re-appears on next run.
        self._hide_batch_track()
        # flash a 3-second "✓ Batch Done" green status, then revert
        self._flash_done("Batch", ok=(ok_count > 0 and not self._batch_errors))

    # ═════════════════════════════════════════════════════════════════
    #  LOG TAB — shared between Single + Batch
    # ═════════════════════════════════════════════════════════════════
    def _tab_log(self):
        f = self._content
        pad = self.px(18)
        hdr = tk.Frame(f, bg=C["bg"]); hdr.pack(fill="x", padx=pad, pady=(pad, self.px(10)))
        tk.Label(hdr, text="Log", font=self.font(13, True),
                 bg=C["bg"], fg=C["accent"]).pack(side="left")
        clr = self._make_pill(hdr, "Clear", C["bg3"], C["text2"], C["hover"], C["text"],
                               self._clear_log,
                               font=self.font(9, True), padx=self.px(12), pady=self.px(4))
        clr.pack(side="right")
        tk.Frame(f, bg=C["border"], height=1).pack(fill="x", padx=pad)

        self._log_text = tk.Text(f, bg=C["bg2"], fg=C["text2"], font=self.mono(9),
                                  bd=0, highlightthickness=0, wrap="word",
                                  padx=self.px(12), pady=self.px(10))
        self._log_text.pack(fill="both", expand=True, padx=pad, pady=self.px(10))
        self._log_text.tag_configure("ok",   foreground=C["green"])
        self._log_text.tag_configure("err",  foreground=C["red"])
        self._log_text.tag_configure("warn", foreground=C["yellow"])
        self._log_text.tag_configure("skip", foreground=C["text3"])
        self._log_text.tag_configure("dim",  foreground=C["text3"])
        self._log_text.tag_configure("head", foreground=C["teal"], font=self.mono(9, True))
        self._log_text.tag_configure("sep",  foreground=C["border"])
        # replay buffered lines into the new widget
        self._log_text.config(state="normal")
        for line, tag in self._log_lines:
            self._log_text.insert("end", line + "\n", tag)
        self._log_text.config(state="disabled")
        self._log_text.see("end")

    def _clear_log(self):
        self._log_lines.clear()
        if hasattr(self, "_log_text") and self._log_text.winfo_exists():
            self._log_text.config(state="normal")
            self._log_text.delete("1.0", "end")
            self._log_text.config(state="disabled")

    # ═════════════════════════════════════════════════════════════════
    #  SETTINGS TAB
    # ═════════════════════════════════════════════════════════════════
    def _tab_settings(self):
        f = self._content
        pad = self.px(18)
        hdr = tk.Frame(f, bg=C["bg"]); hdr.pack(fill="x", padx=pad, pady=(pad, self.px(10)))
        tk.Label(hdr, text="Settings", font=self.font(13, True),
                 bg=C["bg"], fg=C["accent"]).pack(side="left")
        tk.Frame(f, bg=C["border"], height=1).pack(fill="x", padx=pad)

        wrap = tk.Frame(f, bg=C["bg"]); wrap.pack(fill="both", expand=True,
                                                   padx=pad, pady=self.px(14))

        self._slabel(wrap, "ffmpeg path  (also looks for ffprobe.exe alongside)")
        self._ffmpeg_var = tk.StringVar(value=self.cfg.get("ffmpeg_path", DEFAULT_FFMPEG))
        self._ffmpeg_var.trace_add("write", lambda *_: self._save_path("ffmpeg_path", self._ffmpeg_var))
        self._tool_path_row(wrap, ICON_FFMPEG, self._ffmpeg_var, "ffmpeg_path", "ffmpeg")

        self._slabel(wrap, "ImageMagick path  (magick.exe)")
        self._magick_var = tk.StringVar(value=self.cfg.get("magick_path", DEFAULT_MAGICK))
        self._magick_var.trace_add("write", lambda *_: self._save_path("magick_path", self._magick_var))
        self._tool_path_row(wrap, ICON_MAGICK, self._magick_var, "magick_path", "magick")

        # subtle hint that the logos are clickable
        tk.Label(wrap, text="↑  click a logo to install the tool locally next to ICONS.py",
                 font=self.font(8), bg=C["bg"], fg=C["text3"]
                 ).pack(anchor="w", pady=(self.px(4), 0))

        tk.Frame(wrap, bg=C["border"], height=1).pack(fill="x", pady=(self.px(20), self.px(10)))

        # ── Color outline toggle ──
        # Default ON. When OFF, generated icons skip the colored ring even
        # if a color tag is set on the row — useful when the user wants the
        # color tags as organisation-only metadata without baking them into
        # the icon image. Uses the same sliding green/red segmented control
        # as the other batch toggles.
        outline_row = tk.Frame(wrap, bg=C["bg"]); outline_row.pack(fill="x",
                                                                    pady=(0, self.px(6)))
        outline_lbl = tk.Label(outline_row, text="COLOR OUTLINE RING",
                                font=self.font(9, True),
                                bg=C["bg"], fg=C["text"],
                                cursor="question_arrow")
        outline_lbl.pack(side="left", padx=(0, self.px(10)))
        self._tooltip(outline_lbl,
            "ON  — when a row has a color tag, the generated icon gets a\n"
            "      colored ring of that tint baked into the .ico file.\n\n"
            "OFF — color tags still appear in the queue (stripe + swatch)\n"
            "      for organisation, but the .ico stays clean (default 1px\n"
            "      black border, just like an untagged folder).\n\n"
            "Right-click any batch row → \"Strip outline (keep frame)\" to\n"
            "remove the ring from an existing icon without re-rolling the\n"
            "video frame.")
        outline_seg = self._build_segmented(
            outline_row, [(True, "ON"), (False, "OFF")],
            value=self.cfg.get("use_outline", True),
            callback=self._set_outline,
            width=self.px(120), height=self.px(34),
            pill_colors=[C["green"], C["red"]])
        outline_seg["wrapper"].pack(side="left")

        # ── Save alternates toggle ──
        # When ON, every time we generate a new icon for a folder that already
        # had one, the previous icon (and its source frame sidecar) is moved
        # into <folder>/other-icon/video-icon-N.ico so the user can swap back
        # to it later via the Single tab's OTHERS button.
        alt_row = tk.Frame(wrap, bg=C["bg"]); alt_row.pack(fill="x",
                                                            pady=(self.px(8), self.px(6)))
        alt_lbl = tk.Label(alt_row, text="SAVE ICON ALTERNATES",
                            font=self.font(9, True),
                            bg=C["bg"], fg=C["text"],
                            cursor="question_arrow")
        alt_lbl.pack(side="left", padx=(0, self.px(10)))
        self._tooltip(alt_lbl,
            "ON  — every time a folder's icon is regenerated, the OLD icon\n"
            "      (+ its source frame) is preserved in <folder>/other-icon/\n"
            "      named video-icon-1.ico, video-icon-2.ico, etc. Use the\n"
            "      OTHERS button on the Single tab to browse and swap back.\n\n"
            "OFF — old icons are overwritten in place. No history kept.")
        alt_seg = self._build_segmented(
            alt_row, [(True, "ON"), (False, "OFF")],
            value=self.cfg.get("save_alternates", True),
            callback=self._set_save_alternates,
            width=self.px(120), height=self.px(34),
            pill_colors=[C["green"], C["red"]])
        alt_seg["wrapper"].pack(side="left")

        # ── VR auto-crop toggle ──
        # VR videos are stored stereoscopic (one eye per half), so a plain
        # center-crop produces a doubled/"split" icon. When ON we detect
        # SBS/OU frames and crop to a single eye. Conservative — only fires
        # when the two halves are near-identical.
        vr_row = tk.Frame(wrap, bg=C["bg"]); vr_row.pack(fill="x",
                                                          pady=(self.px(8), self.px(6)))
        vr_lbl = tk.Label(vr_row, text="VR AUTO-CROP (SBS / OU)",
                           font=self.font(9, True),
                           bg=C["bg"], fg=C["text"],
                           cursor="question_arrow")
        vr_lbl.pack(side="left", padx=(0, self.px(10)))
        self._tooltip(vr_lbl,
            "ON  — VR videos (side-by-side / over-under stereoscopic) are\n"
            "      detected and the icon is cropped to ONE eye, so it\n"
            "      doesn't come out as a doubled/'split' image.\n\n"
            "OFF — use the whole frame (icons of VR videos will look\n"
            "      split). Turn off only if a non-VR video is being\n"
            "      mis-detected.")
        vr_seg = self._build_segmented(
            vr_row, [(True, "ON"), (False, "OFF")],
            value=self.cfg.get("vr_auto_crop", True),
            callback=self._set_vr_auto_crop,
            width=self.px(120), height=self.px(34),
            pill_colors=[C["green"], C["red"]])
        vr_seg["wrapper"].pack(side="left")

        tk.Frame(wrap, bg=C["border"], height=1).pack(fill="x", pady=(self.px(16), self.px(10)))

        self._slabel(wrap, f"UI Scale — {int(self.scale * 100)}%")
        sr = tk.Frame(wrap, bg=C["bg"]); sr.pack(fill="x", pady=(0, self.px(10)))
        for label, val in [("Small", 0.85), ("Normal", 1.0), ("Large", 1.3), ("Huge", 1.5)]:
            sel = abs(self.scale - val) < 0.01
            b = tk.Label(sr, text=label, font=self.font(9, True),
                         bg=C["teal"] if sel else C["bg3"],
                         fg=C["bg"] if sel else C["text2"],
                         padx=self.px(14), pady=self.px(5), cursor="hand2")
            b.pack(side="left", padx=(0, self.px(5)))
            b.bind("<Button-1>", lambda e, v=val: self._set_scale(v))
            if not sel:
                b.bind("<Enter>", lambda e, w=b: w.config(bg=C["hover"]))
                b.bind("<Leave>", lambda e, w=b: w.config(bg=C["bg3"]))

        tk.Frame(wrap, bg=C["border"], height=1).pack(fill="x", pady=(self.px(20), self.px(10)))
        tk.Label(wrap, text="Folder Icon Maker  v1.0  (Single + Batch merged)",
                 font=self.font(9, True), bg=C["bg"], fg=C["text"]).pack(anchor="w")
        tk.Label(wrap, text=f"Install:  {SCRIPT_DIR}",
                 font=self.mono(9), bg=C["bg"], fg=C["text2"]).pack(anchor="w", pady=(self.px(2), 0))
        tk.Label(wrap, text=f"Config:   {CONFIG_FILE}",
                 font=self.mono(9), bg=C["bg"], fg=C["text2"]).pack(anchor="w", pady=(self.px(2), 0))
        tk.Label(wrap, text="If desktop.ini writes fail, run as Administrator.",
                 font=self.font(9), bg=C["bg"], fg=C["yellow"]).pack(anchor="w", pady=(self.px(8), 0))

    def _slabel(self, parent, text):
        tk.Label(parent, text=text, font=self.font(9, True), bg=C["bg"], fg=C["text2"],
                 anchor="w").pack(fill="x", pady=(self.px(10), self.px(4)))

    def _save_path(self, key, var):
        self.cfg[key] = var.get()
        self._schedule_cfg_save()

    def _tool_path_row(self, parent, icon_path, var, cfg_key, kind):
        """Settings row with: [logo] [path entry] [BROWSE].
        Clicking the logo prompts 'Install Locally?' → copies the binary into
        SCRIPT_DIR/bin/, then prompts 'CHANGE PATH LOCALLY AS WELL?' to update."""
        row = tk.Frame(parent, bg=C["bg"]); row.pack(fill="x", pady=(0, self.px(8)))
        # logo on the LEFT — clickable
        if os.path.exists(icon_path):
            try:
                img = Image.open(icon_path).convert("RGBA").resize(
                    (self.px(34), self.px(34)), Image.LANCZOS)
                photo = ImageTk.PhotoImage(img)
                self._tool_imgs.append(photo)
                logo = tk.Label(row, image=photo, bg=C["bg"], cursor="hand2")
                logo.pack(side="left", padx=(0, self.px(10)))
                logo.bind("<Button-1>", lambda e, k=kind: self._install_tool_locally(k))
                # subtle hover ring effect (bg flash)
                logo.bind("<Enter>", lambda e, w=logo: w.config(bg=C["bg2"]))
                logo.bind("<Leave>", lambda e, w=logo: w.config(bg=C["bg"]))
            except Exception:
                tk.Frame(row, bg=C["bg"], width=self.px(44)).pack(side="left")
        else:
            tk.Frame(row, bg=C["bg"], width=self.px(44)).pack(side="left")
        # entry
        e = tk.Entry(row, textvariable=var, font=self.mono(9),
                     bg=C["bg3"], fg=C["text"], insertbackground=C["teal"],
                     bd=0, highlightthickness=2,
                     highlightbackground=C["border"], highlightcolor=C["teal"])
        e.pack(side="left", fill="x", expand=True, ipady=self.px(5))
        # browse pill — same styling as the batch top row
        b = self._make_pill(row, "BROWSE", C["blue"], C["bg"],
                             C["blue_dim"], C["bg"],
                             lambda: self._pick_exe(var, cfg_key),
                             font=self.font(10, True), padx=self.px(8),
                             pady=self.px(6), width=10)
        b.pack(side="left", padx=(self.px(8), 0))

    def _install_tool_locally(self, kind):
        """Click on logo → 'Install Locally?' (download fresh from official source)
        → unzip into SCRIPT_DIR/bin/. Then 'CHANGE PATH LOCALLY AS WELL?' to update cfg."""
        if kind not in TOOL_DOWNLOAD_URLS:
            return
        url, want_files, size_str = TOOL_DOWNLOAD_URLS[kind]
        cfg_key = f"{kind}_path"
        var = self._ffmpeg_var if kind == "ffmpeg" else self._magick_var
        bin_dir = os.path.join(SCRIPT_DIR, "bin")

        # First prompt — confirm download from the official source
        msg = (f"Download {kind} from the official source?\n\n"
               f"From:  {url}\n"
               f"To:    {bin_dir}\n"
               f"Size:  {size_str}\n\n"
               f"This requires an internet connection.")
        if not messagebox.askyesno("Install Locally?", msg):
            return

        # Show download progress dialog
        dlg = self._open_download_dialog(kind, url)

        def _worker():
            zip_path = os.path.join(tempfile.gettempdir(), f"_icons_{kind}.zip")
            try:
                self._download_file_streamed(url, zip_path, dlg)
                self.after(0, dlg["set_status"], "Extracting…")
                os.makedirs(bin_dir, exist_ok=True)
                extracted = self._extract_named_files(zip_path, bin_dir, want_files)
                # cleanup zip
                try: os.remove(zip_path)
                except Exception: pass
                if not extracted:
                    self.after(0, dlg["finish"], False,
                        f"No expected binaries found in the downloaded zip.\n"
                        f"Expected: {', '.join(want_files)}")
                    return
                self.after(0, dlg["finish"], True, extracted)
            except Exception as ex:
                try: os.remove(zip_path)
                except Exception: pass
                self.after(0, dlg["finish"], False, str(ex))

        threading.Thread(target=_worker, daemon=True).start()

        # Wait for the dialog to report back via a queue
        # Result is delivered via dlg's finish callback which calls _post_install
        dlg["on_done"] = lambda ok, payload: self._post_install_prompt(kind, ok, payload, bin_dir, var, cfg_key)

    def _open_download_dialog(self, kind, url):
        """Build a small modal Toplevel with a progress bar + status line.
        Returns a dict of callbacks the worker thread invokes via self.after()."""
        dlg = tk.Toplevel(self)
        dlg.title(f"Downloading {kind}")
        try: dlg.iconbitmap(APP_ICO)
        except Exception: pass
        dlg.transient(self)
        dlg.configure(bg=C["bg"])
        dlg.resizable(False, False)
        # geometry — center on app
        w, h = self.px(480), self.px(190)
        self.update_idletasks()
        x = self.winfo_x() + (self.winfo_width()  - w) // 2
        y = self.winfo_y() + (self.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")

        try: dlg.grab_set()
        except Exception: pass

        body = tk.Frame(dlg, bg=C["bg"], padx=self.px(20), pady=self.px(18))
        body.pack(fill="both", expand=True)
        tk.Label(body, text=f"Downloading {kind}", font=self.font(12, True),
                 bg=C["bg"], fg=C["text"]).pack(anchor="w")
        tk.Label(body, text=url, font=self.mono(8),
                 bg=C["bg"], fg=C["text3"], anchor="w", wraplength=self.px(440),
                 justify="left").pack(fill="x", pady=(self.px(2), self.px(12)))

        pbar = ttk.Progressbar(body, mode="determinate", length=self.px(440),
                                maximum=100)
        pbar.pack(fill="x")
        status = tk.Label(body, text="Connecting…", font=self.font(9),
                          bg=C["bg"], fg=C["text2"])
        status.pack(anchor="w", pady=(self.px(8), 0))

        state = {"dlg": dlg, "pbar": pbar, "status": status,
                 "on_done": None}

        def set_progress(downloaded, total):
            if not dlg.winfo_exists(): return
            if total > 0:
                pct = max(0, min(100, downloaded * 100 // total))
                pbar["value"] = pct
                mb_dl    = downloaded // (1024 * 1024)
                mb_total = total      // (1024 * 1024)
                status.config(text=f"{mb_dl} / {mb_total} MB   ({pct}%)")
            else:
                mb_dl = downloaded // (1024 * 1024)
                status.config(text=f"{mb_dl} MB downloaded…")

        def set_status(text):
            if dlg.winfo_exists():
                status.config(text=text)
                pbar.config(mode="indeterminate")
                pbar.start(10)

        def finish(ok, payload):
            try: pbar.stop()
            except Exception: pass
            try: dlg.destroy()
            except Exception: pass
            cb = state.get("on_done")
            if cb: cb(ok, payload)

        state["set_progress"] = set_progress
        state["set_status"]   = set_status
        state["finish"]       = finish
        return state

    def _download_file_streamed(self, url, dst, dlg_state):
        """Stream-download `url` to `dst`, reporting progress to the dialog."""
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get("Content-Length", 0) or 0)
            downloaded = 0
            chunk_size = 64 * 1024
            with open(dst, "wb") as f:
                last_tick = 0
                while True:
                    data = resp.read(chunk_size)
                    if not data: break
                    f.write(data)
                    downloaded += len(data)
                    # throttle UI updates: at most ~30 per second
                    now = time.monotonic()
                    if now - last_tick > 0.05:
                        last_tick = now
                        self.after(0, dlg_state["set_progress"], downloaded, total)
            self.after(0, dlg_state["set_progress"], downloaded, total)

    def _extract_named_files(self, zip_path, dst_dir, want_files):
        """Walk the zip and pull out any entry whose basename is in want_files
        (case-insensitive). Returns list of paths actually written."""
        wanted = {n.lower() for n in want_files}
        out = []
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                base = os.path.basename(member).lower()
                if base in wanted:
                    target = os.path.join(dst_dir, os.path.basename(member))
                    with zf.open(member) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    out.append(target)
                    wanted.discard(base)
                    if not wanted: break
        return out

    def _post_install_prompt(self, kind, ok, payload, bin_dir, var, cfg_key):
        """Called after the download/extract finishes. Asks the user if they
        want to update the path to point at the freshly-installed binary."""
        if not ok:
            messagebox.showerror("Install failed", f"Couldn't install {kind}:\n{payload}")
            return
        extracted = payload  # list of installed paths
        # primary binary is the cfg one (ffmpeg.exe or magick.exe)
        primary = next((p for p in extracted
                        if os.path.basename(p).lower() == f"{kind}.exe"),
                       extracted[0])
        msg = ("Installed:\n  " +
               "\n  ".join(extracted) +
               f"\n\nUpdate the {kind} path setting to use this local copy?")
        if messagebox.askyesno("CHANGE PATH LOCALLY AS WELL?", msg):
            self.cfg[cfg_key] = primary
            _save_cfg(self.cfg)
            var.set(primary)
            messagebox.showinfo("Done",
                f"{kind} installed and path updated to:\n{primary}")
        else:
            messagebox.showinfo("Done",
                f"{kind} installed at:\n{primary}\n\n(Path setting unchanged.)")

    def _set_scale(self, v):
        self.scale = v
        self.cfg["scale"] = v
        _save_cfg(self.cfg)
        # rebuild whole UI to apply new scale
        for w in self.winfo_children(): w.destroy()
        self._tab_btns = {}
        self._build_ui()

    # ── shared helpers ───────────────────────────────────────────────
    def _pick_dir(self, var, cfg_key):
        d = filedialog.askdirectory(initialdir=var.get() or os.path.expanduser("~"))
        if d:
            var.set(d)
            self.cfg[cfg_key] = d
            _save_cfg(self.cfg)

    def _pick_exe(self, var, cfg_key):
        p = filedialog.askopenfilename(filetypes=[("Executable", "*.exe"), ("All", "*.*")],
                                        initialfile=var.get())
        if p:
            var.set(p)
            self.cfg[cfg_key] = p
            _save_cfg(self.cfg)

    def _tool_paths(self):
        ffmpeg = self.cfg.get("ffmpeg_path", DEFAULT_FFMPEG).strip()
        magick = self.cfg.get("magick_path", DEFAULT_MAGICK).strip()
        if not os.path.exists(ffmpeg):
            self._append_log(f"✗  ffmpeg not found: {ffmpeg}", "err")
            self._append_log("    Set the path in Settings tab.", "dim")
            return None, None, None
        if not os.path.exists(magick):
            self._append_log(f"✗  magick not found: {magick}", "err")
            self._append_log("    Set the path in Settings tab.", "dim")
            return None, None, None
        ffprobe = ffmpeg.replace("ffmpeg.exe", "ffprobe.exe")
        return ffmpeg, magick, ffprobe

    def _magick_path(self):
        """Return just the magick.exe path (or None + log on failure).

        Change-Style ops (strip / re-apply / auto-color / speed bubble)
        rebuild from the saved source-frame sidecar and do NOT need
        ffmpeg — gating them on the full _tool_paths() (which returns
        all-None when ffmpeg is missing) made them silently no-op for
        anyone whose ffmpeg path wasn't configured. THIS is why "strip
        wasn't working"."""
        magick = self.cfg.get("magick_path", DEFAULT_MAGICK).strip()
        if not os.path.exists(magick):
            self._append_log(f"✗  magick not found: {magick}", "err")
            self._append_log("    Set the path in Settings tab.", "dim")
            return None
        return magick

    def _ffmpeg_paths_optional(self):
        """(ffmpeg, ffprobe) if ffmpeg.exe exists, else (None, None).
        Used by the strip fallback that re-extracts a frame when a folder
        has no saved sidecar — ffmpeg is optional there, not required."""
        ffmpeg = self.cfg.get("ffmpeg_path", DEFAULT_FFMPEG).strip()
        if not os.path.exists(ffmpeg):
            return None, None
        return ffmpeg, ffmpeg.replace("ffmpeg.exe", "ffprobe.exe")


if __name__ == "__main__":
    app = App()
    app.mainloop()
