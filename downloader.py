import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import yt_dlp
from yt_dlp.utils import download_range_func
import threading
import os
import subprocess
import sys
import re
import io
import json
import urllib.request
import webbrowser

# ---------------------------------------------------------------------------
# Bundled FFmpeg detection (PyInstaller exe bundles ffmpeg.exe / ffprobe.exe)
# ---------------------------------------------------------------------------
def _get_bundled_ffmpeg_dir():
    """Return the directory containing bundled ffmpeg.exe, or None if not bundled."""
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller exe — binaries are in sys._MEIPASS
        candidate = os.path.join(sys._MEIPASS, 'bin')
        if os.path.isfile(os.path.join(candidate, 'ffmpeg.exe')):
            return candidate
    return None

FFMPEG_DIR = _get_bundled_ffmpeg_dir()
if FFMPEG_DIR:
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")

try:
    from PIL import Image, ImageTk
except ImportError:
    print("This app requires Pillow for thumbnail previews. Install it with: pip install Pillow")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Theme Colors (Dark / Minimal)
# ---------------------------------------------------------------------------
TITLE_BG    = "#111111"
BG          = "#1a1a1a"
PANEL_BG    = "#242424"
FIELD_BG    = "#2f2f2f"
BORDER      = "#3a3a3a"
FG          = "#e6e6e6"
MUTED       = "#8e8e8e"
ACCENT      = "#7b42f6"
ACCENT_HOV  = "#905eff"
ACCENT_DIS  = "#3b2a5c"
SUCCESS     = "#4caf72"
ERROR       = "#e5555f"
BTN_HOV     = "#333333"
TOGGLE_HOV  = "#3d3d3d"

FONT        = ("Segoe UI", 10)
FONT_SM     = ("Segoe UI", 9)
FONT_BOLD   = ("Segoe UI", 10, "bold")
FONT_TITLE  = ("Segoe UI", 8, "bold")

PLACEHOLDER = "Paste your video link here..."

VIDEO_QUALITIES = ["Best", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"]
AUDIO_CODECS    = ["MP3", "AAC", "FLAC", "WAV", "OGG", "M4A", "Opus"]

# Maps display name → (yt-dlp codec, preferredquality)
AUDIO_CODEC_MAP = {
    "MP3":  ("mp3",    "192"),
    "AAC":  ("aac",    "192"),
    "FLAC": ("flac",   "0"),
    "WAV":  ("wav",    "0"),
    "OGG":  ("vorbis", "5"),
    "M4A":  ("m4a",    "192"),
    "Opus": ("opus",   "160"),
}
# Maps yt-dlp codec name → file extension
AUDIO_EXT_MAP = {
    "mp3": "mp3", "aac": "aac", "flac": "flac",
    "wav": "wav", "vorbis": "ogg", "m4a": "m4a", "opus": "opus",
}



last_downloaded_file = ""
last_fetched_url = ""
current_thumbnail_bytes = None
thumbnail_photo = None
is_fullscreen = False
prev_geometry = "820x560+100+100"

# ---------------------------------------------------------------------------
# Config persistence (save_dir remembered across sessions)
# ---------------------------------------------------------------------------
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloader_config.json")
_DEFAULT_SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads")

def load_config():
    defaults = {
        "save_dir": _DEFAULT_SAVE_DIR,
        "conflict": "Overwrite",
        "format":   "mp4",
        "quality":  "1080p",
    }
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        cfg = {**defaults, **data}
        if not os.path.isdir(cfg["save_dir"]):
            cfg["save_dir"] = _DEFAULT_SAVE_DIR
        return cfg
    except Exception:
        return defaults

def save_config():
    try:
        is_audio = format_toggle.get() == "mp3"
        data = {
            "save_dir":    save_dir,
            "conflict":    conflict_menu.get(),
            "format":      format_toggle.get(),
            "quality":     quality_menu.get() if not is_audio else _last_video_quality,
            "audio_codec": quality_menu.get() if is_audio     else _last_audio_codec,
        }
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


_cfg     = load_config()
save_dir = _cfg["save_dir"]


MIN_WIDTH  = 800
MIN_HEIGHT = 540

THUMB_W = 260
THUMB_H = 146

# ---------------------------------------------------------------------------
# UI Components
# ---------------------------------------------------------------------------
class FlatButton(tk.Button):
    def __init__(self, master, bg, hover_bg, fg=FG, disabled_bg=None, **kwargs):
        super().__init__(master, bg=bg, fg=fg, activebackground=hover_bg, activeforeground=fg, relief="flat", bd=0, cursor="hand2", **kwargs)
        self._bg = bg
        self._hover_bg = hover_bg
        self._disabled_bg = disabled_bg or bg
        self.bind("<Enter>", lambda e: self.config(bg=self._hover_bg) if self["state"] == tk.NORMAL else None)
        self.bind("<Leave>", lambda e: self.config(bg=self._bg) if self["state"] == tk.NORMAL else None)

    def set_enabled(self, enabled: bool):
        self.config(state=tk.NORMAL if enabled else tk.DISABLED, bg=self._bg if enabled else self._disabled_bg, cursor="hand2" if enabled else "arrow")

class LinkButton(tk.Button):
    def __init__(self, master, text, command, **kwargs):
        super().__init__(master, text=text, command=command, bg=PANEL_BG, fg=MUTED, activebackground=PANEL_BG, activeforeground=FG, relief="flat", bd=0, font=("Segoe UI", 9, "underline"), cursor="hand2", state=tk.DISABLED, **kwargs)
        self.bind("<Enter>", lambda e: self.config(fg=FG) if self["state"] == tk.NORMAL else None)
        self.bind("<Leave>", lambda e: self.config(fg=MUTED) if self["state"] == tk.NORMAL else None)

    def set_enabled(self, enabled: bool):
        self.config(
            state=tk.NORMAL if enabled else tk.DISABLED,
            fg=FG if enabled else MUTED,
            cursor="hand2" if enabled else "arrow",
        )

class SegmentedToggle(tk.Frame):
    """mp4/mp3 style toggle. Selected option is highlighted with ACCENT.
    Unselected options now get a hover color too, so they read as
    clickable/active rather than disabled."""
    def __init__(self, master, options, default, **kwargs):
        super().__init__(master, bg=BORDER, **kwargs)
        self.var = tk.StringVar(value=default)
        self._buttons = {}

        inner = tk.Frame(self, bg=BORDER)
        inner.pack(padx=1, pady=1)

        for opt in options:
            b = tk.Label(inner, text=opt.upper(), font=("Segoe UI", 9, "bold"), width=10, pady=6, cursor="hand2", bg=FIELD_BG, fg=MUTED)
            b.pack(side=tk.LEFT, padx=(0 if opt == options[0] else 1, 0))
            b.bind("<Button-1>", lambda _e, o=opt: self._select(o))
            b.bind("<Enter>", lambda _e, o=opt: self._hover(o, True))
            b.bind("<Leave>", lambda _e, o=opt: self._hover(o, False))
            self._buttons[opt] = b  # Save reference to all buttons so color swapping works

        self._select(default)

    def _hover(self, opt, entering):
        # Only apply hover styling to the button that is NOT currently selected
        if opt == self.var.get():
            return
        btn = self._buttons[opt]
        btn.config(bg=TOGGLE_HOV if entering else FIELD_BG, fg=FG if entering else MUTED)

    def _select(self, opt):
        self.var.set(opt)
        for name, btn in self._buttons.items():
            btn.config(bg=ACCENT if name == opt else FIELD_BG, fg="#ffffff" if name == opt else MUTED)

    def get(self): return self.var.get()

class CustomDropdown(tk.Frame):
    def __init__(self, master, options, default, **kwargs):
        super().__init__(master, bg=FIELD_BG, highlightthickness=1, highlightbackground=BORDER, **kwargs)
        self.var = tk.StringVar(value=default)
        self.options = options

        self.label = tk.Label(self, textvariable=self.var, bg=FIELD_BG, fg=FG, font=FONT, anchor="w", cursor="hand2")
        self.label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 0))
        self.arrow = tk.Label(self, text="▼", bg=FIELD_BG, fg=MUTED, font=("Segoe UI", 8), cursor="hand2")
        self.arrow.pack(side=tk.RIGHT, padx=(0, 10))

        for w in [self, self.label, self.arrow]:
            w.bind("<Button-1>", self._popup)

    def _popup(self, _e):
        if hasattr(self, "popup_window") and self.popup_window.winfo_exists():
            self.popup_window.destroy()
            return

        # Create a custom popup window so it maps to 100% of the input width
        self.popup_window = tk.Toplevel(self)
        self.popup_window.wm_overrideredirect(True)
        self.popup_window.configure(bg=BORDER)

        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        w = self.winfo_width()

        inner = tk.Frame(self.popup_window, bg=FIELD_BG)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        for opt in self.options:
            lbl = tk.Label(inner, text=opt, bg=FIELD_BG, fg=FG, font=FONT, anchor="w", cursor="hand2")
            lbl.pack(fill=tk.X, ipady=4, padx=10)

            # Hover styling
            lbl.bind("<Enter>", lambda e, l=lbl: l.config(bg=ACCENT, fg="#ffffff"))
            lbl.bind("<Leave>", lambda e, l=lbl: l.config(bg=FIELD_BG, fg=FG))
            # Selection
            lbl.bind("<Button-1>", lambda e, o=opt: self._select(o))

        # NOTE: the old code set geometry as f"{w}x+{x}+{y}" which is an
        # invalid Tk geometry string (width with no height) and caused the
        # popup to fall back to an auto/narrow width instead of matching
        # the dropdown. We now force the popup width to exactly match the
        # dropdown's width, and compute the required height after layout.
        self.popup_window.update_idletasks()
        h = self.popup_window.winfo_reqheight()
        self.popup_window.geometry(f"{w}x{h}+{x}+{y}")

        self.popup_window.focus_set()
        # Small delay on destruction prevents the click event from dying too early
        self.popup_window.bind("<FocusOut>", lambda e: self.popup_window.after(100, lambda: self.popup_window.destroy() if self.popup_window.winfo_exists() else None))

    def _select(self, opt):
        self.var.set(opt)
        if hasattr(self, "popup_window") and self.popup_window.winfo_exists():
            self.popup_window.destroy()

    def get(self): return self.var.get()

    def set_options(self, options, default=None):
        """Replace the dropdown's option list and reset the selected value."""
        self.options = options
        new_val = default if (default in options) else options[0]
        self.var.set(new_val)



class CleanEntry(tk.Entry):
    def __init__(self, master, placeholder, **kwargs):
        super().__init__(master, bg=FIELD_BG, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT, font=FONT, **kwargs)
        self.placeholder = placeholder
        self.insert(0, self.placeholder)
        self.config(fg=MUTED)
        self.bind("<FocusIn>", lambda e: self.delete(0, tk.END) or self.config(fg=FG) if self.get() == self.placeholder else None)
        self.bind("<FocusOut>", lambda e: self.insert(0, self.placeholder) or self.config(fg=MUTED) if not self.get() else None)
    def get_value(self): return "" if self.get() == self.placeholder else self.get()
    def reset(self): self.delete(0, tk.END); self.insert(0, self.placeholder); self.config(fg=MUTED)

class TimeEntry(CleanEntry):
    """Timestamp entry (HH:MM:SS) with auto-colon insertion and digit-only input."""
    _ALLOWED = set('0123456789')
    _NAV     = {'BackSpace', 'Delete', 'Left', 'Right', 'Home', 'End',
                'Tab', 'Return', 'Escape', 'colon'}

    def __init__(self, master, placeholder, next_widget=None, **kwargs):
        super().__init__(master, placeholder, **kwargs)
        self._next = next_widget        # widget to jump to when this field is full
        self.bind('<Key>',        self._filter,     add='+')
        self.bind('<KeyRelease>', self._auto_colon, add='+')

    def _filter(self, event):
        # Block anything that is not a digit, colon, or navigation key
        if event.keysym in self._NAV:
            return
        if event.char and event.char not in self._ALLOWED and event.char != ':':
            return 'break'

    def _auto_colon(self, event):
        if event.char not in self._ALLOWED:
            return                          # only react to digit keys
        val = self.get()
        if val == self.placeholder:
            return

        digits = val.replace(':', '')
        colons = val.count(':')

        # Insert ':' automatically after the 2nd and 4th digit
        if len(digits) == 2 and colons == 0:
            self.insert(tk.END, ':')
        elif len(digits) == 4 and colons == 1:
            self.insert(tk.END, ':')

        # Hard cap: HH:MM:SS = 8 chars / 6 digits
        if len(self.get().replace(':', '')) > 6:
            self.delete(8, tk.END)

        # Auto-jump to the next field when the timestamp is complete
        if len(self.get()) >= 8 and self._next:
            self._next.focus_set()



# ---------------------------------------------------------------------------
# Logic
# ---------------------------------------------------------------------------
def start_download():
    url = url_input.get_value().strip()
    if not url:
        return
    on_url_committed()
    set_status("Processing...", MUTED)
    fmt   = format_toggle.get()
    qual  = quality_menu.get()
    pol   = conflict_menu.get()
    start = parse_time(start_input.get_value())
    end   = parse_time(end_input.get_value())
    threading.Thread(target=process_download, args=(url, fmt, qual, pol, start, end), daemon=True).start()

def parse_time(t):
    try:
        t = t.strip(':')        # tolerate trailing colon left by auto-insert
        if not t:
            return None
        parts = t.split(':')
        return sum(float(x) * (60 ** i) for i, x in enumerate(reversed(parts)))
    except:
        return None


def set_status(text, color):
    status_label.config(text=text, fg=color)

def open_file_location():
    if sys.platform == "win32":
        if last_downloaded_file and os.path.exists(last_downloaded_file):
            # /select, and the path must be one shell token — use shell=True
            path = os.path.normpath(last_downloaded_file)
            subprocess.run(f'explorer /select,"{path}"', shell=True)
        else:
            subprocess.run(f'explorer "{os.path.normpath(save_dir)}"', shell=True)
    elif sys.platform == "darwin":
        if last_downloaded_file and os.path.exists(last_downloaded_file):
            subprocess.run(['open', '-R', last_downloaded_file])
        else:
            subprocess.run(['open', save_dir])
    else:
        target = os.path.dirname(last_downloaded_file) if last_downloaded_file and os.path.exists(last_downloaded_file) else save_dir
        subprocess.run(['xdg-open', target])

def choose_folder():
    global save_dir
    chosen = filedialog.askdirectory(title="Choose Download Folder", initialdir=save_dir)
    if chosen:
        save_dir = chosen
        save_config()
        folder_label.config(text=_short_path(save_dir))

# ---------------------------------------------------------------------------
# Video Preview (title / thumbnail / views)
# ---------------------------------------------------------------------------
def on_url_committed(_e=None):
    """Fires when the URL field is confirmed (loses focus or Enter is
    pressed). Fetches title/thumbnail/views in the background so the UI
    never blocks. Skips re-fetching the same URL twice in a row."""
    global last_fetched_url
    url = url_input.get_value().strip()
    if not url or url == last_fetched_url:
        return
    last_fetched_url = url
    set_status("Fetching video info...", MUTED)
    threading.Thread(target=fetch_video_info, args=(url,), daemon=True).start()

def fetch_video_info(url):
    try:
        with yt_dlp.YoutubeDL({'quiet': True, 'skip_download': True}) as ydl:
            info = ydl.extract_info(url, download=False)
        title = info.get('title', 'Unknown title')
        views = info.get('view_count')
        thumb_url = info.get('thumbnail')
        thumb_bytes = None
        if thumb_url:
            with urllib.request.urlopen(thumb_url, timeout=10) as resp:
                thumb_bytes = resp.read()
        root.after(0, update_preview, title, views, thumb_bytes)
    except Exception:
        root.after(0, lambda: set_status("Could not fetch video info.", ERROR))

def format_views(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    if n >= 1_000_000_000: return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000: return f"{n / 1_000_000:.1f}M"
    if n >= 1_000: return f"{n / 1_000:.1f}K"
    return str(n)

def update_preview(title, views, thumb_bytes):
    global thumbnail_photo, current_thumbnail_bytes
    preview_title.config(text=title)

    formatted = format_views(views)
    preview_views.config(text=f"{formatted} views" if formatted else "Views unavailable")

    if thumb_bytes:
        current_thumbnail_bytes = thumb_bytes
        img = Image.open(io.BytesIO(thumb_bytes)).convert("RGB").resize((THUMB_W, THUMB_H), Image.LANCZOS)
        thumbnail_photo = ImageTk.PhotoImage(img)
        thumb_label.config(image=thumbnail_photo, text="")
        save_thumb_btn.set_enabled(True)
    else:
        current_thumbnail_bytes = None
        thumb_label.config(image="", text="No thumbnail")
        save_thumb_btn.set_enabled(False)

    set_status("Video info loaded.", SUCCESS)

def save_thumbnail():
    if not current_thumbnail_bytes:
        messagebox.showinfo("No Thumbnail", "No thumbnail has been loaded yet.")
        return
    safe_title = re.sub(r'[\\/*?:"<>|]', "", preview_title.cget("text")).strip()[:80] or "thumbnail"
    path = filedialog.asksaveasfilename(
        defaultextension=".jpg",
        initialfile=f"{safe_title}.jpg",
        filetypes=[("JPEG Image", "*.jpg"), ("All Files", "*.*")]
    )
    if not path:
        return
    try:
        with open(path, "wb") as f:
            f.write(current_thumbnail_bytes)
        set_status("Thumbnail saved.", SUCCESS)
    except Exception as e:
        messagebox.showerror("Save Error", str(e))

def process_download(url, fmt, qual, policy, start=None, end=None):
    root.after(0, lambda: set_status("Starting download...", MUTED))

    # --- Live progress hook ---
    def progress_hook(d):
        if d['status'] == 'downloading':
            pct   = d.get('_percent_str', '').strip()
            speed = d.get('_speed_str', '').strip()
            eta   = d.get('_eta_str', '').strip()
            msg   = f"Downloading {pct}"
            if speed and speed not in ('', 'Unknown B/s'):
                msg += f"  {speed}"
            if eta and eta not in ('', 'Unknown'):
                msg += f"  ETA {eta}"
            root.after(0, lambda m=msg: set_status(m, MUTED))
        elif d['status'] == 'finished':
            root.after(0, lambda: set_status("Processing file...", MUTED))

    outtmpl = os.path.join(save_dir, '%(title)s.%(ext)s')

    ydl_opts = {
        'outtmpl':        outtmpl,
        'noplaylist':     True,
        'quiet':          True,
        'no_warnings':    True,
        'progress_hooks': [progress_hook],
    }

    # Use bundled FFmpeg if available (PyInstaller build)
    if FFMPEG_DIR:
        ydl_opts['ffmpeg_location'] = FFMPEG_DIR


    # --- Conflict policy ---
    if policy == "Skip Existing":
        ydl_opts['nooverwrites'] = True
    elif policy == "Overwrite":
        ydl_opts['nooverwrites'] = False
    # "Keep Both" is handled below

    # --- Format / quality ---
    if fmt == "mp4":
        if qual == "Best":
            format_str = (
                'bestvideo[ext=mp4]+bestaudio[ext=m4a]'
                '/bestvideo+bestaudio/best'
            )
        else:
            match  = re.search(r'(\d+)p', qual)
            height = match.group(1) if match else '1080'
            format_str = (
                f'bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]'
                f'/bestvideo[height<={height}]+bestaudio'
                f'/best[height<={height}]/best'
            )
        ydl_opts['format']              = format_str
        ydl_opts['merge_output_format'] = 'mp4'

    else:  # audio
        codec_name, codec_quality = AUDIO_CODEC_MAP.get(qual, ("mp3", "192"))
        ydl_opts['format'] = 'bestaudio/best'
        ydl_opts['postprocessors'] = [{
            'key':              'FFmpegExtractAudio',
            'preferredcodec':   codec_name,
            'preferredquality': codec_quality,
        }]

    # --- Time range clip ---
    if start is not None or end is not None:
        t_start = start if start is not None else 0
        t_end   = end   if end   is not None else float('inf')
        ydl_opts['download_ranges']         = download_range_func(None, [(t_start, t_end)])
        ydl_opts['force_keyframes_at_cuts'] = True

    try:
        # --- Keep Both: find a non-colliding filename before downloading ---
        if policy == "Keep Both":
            # Probe title without downloading
            probe_opts = {'quiet': True, 'no_warnings': True, 'skip_download': True,
                          'noplaylist': True}
            with yt_dlp.YoutubeDL(probe_opts) as ydl_probe:
                probe_info = ydl_probe.extract_info(url, download=False)
                raw_title  = probe_info.get('title', 'video')

            # Sanitise title the same way yt-dlp does (strip illegal chars)
            safe_title = re.sub(r'[\/*?:"<>|]', '_', raw_title).strip()
            if fmt == 'mp4':
                final_ext = 'mp4'
            else:
                codec_name, _ = AUDIO_CODEC_MAP.get(qual, ("mp3", "192"))
                final_ext = AUDIO_EXT_MAP.get(codec_name, 'mp3')
            base_name  = os.path.join(save_dir, f"{safe_title}.{final_ext}")

            # Find a free filename
            candidate = base_name
            counter   = 1
            base_no_ext = os.path.join(save_dir, safe_title)
            while os.path.exists(candidate):
                candidate = f"{base_no_ext} ({counter}).{final_ext}"
                counter  += 1

            # For mp4 the outtmpl must NOT include the extension so yt-dlp
            # can manage the merge; strip it and let merge_output_format add it.
            if fmt == 'mp4':
                ydl_opts['outtmpl']              = os.path.splitext(candidate)[0] + '.%(ext)s'
                ydl_opts['merge_output_format']  = 'mp4'
            else:
                ydl_opts['outtmpl'] = candidate

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        # --- Resolve real output path ---
        final_filename = None
        if info:
            requested = info.get('requested_downloads')
            if requested and isinstance(requested, list):
                final_filename = requested[0].get('filepath') or requested[0].get('filename')
            if not final_filename:
                final_filename = info.get('filepath') or info.get('_filename')

        # Fallback: newest file written to save_dir
        if not final_filename or not os.path.exists(final_filename):
            entries = [
                os.path.join(save_dir, f)
                for f in os.listdir(save_dir)
                if os.path.isfile(os.path.join(save_dir, f))
            ]
            if entries:
                final_filename = max(entries, key=os.path.getmtime)

        # --- Prepend resolution label to mp4 filename ---
        if fmt == 'mp4' and final_filename and os.path.exists(final_filename):
            actual_h = None
            if info:
                rd = info.get('requested_downloads')
                if rd and isinstance(rd, list):
                    actual_h = rd[0].get('height')
                if actual_h is None:
                    actual_h = info.get('height')
            label = height_to_label(actual_h)
            if label:
                folder   = os.path.dirname(final_filename)
                old_name = os.path.basename(final_filename)
                new_name = f"[{label}] {old_name}"
                new_path = os.path.join(folder, new_name)
                # Resolve collision
                if os.path.exists(new_path) and new_path != final_filename:
                    base, ext = os.path.splitext(new_name)
                    c = 1
                    while os.path.exists(os.path.join(folder, f"{base} ({c}){ext}")):
                        c += 1
                    new_path = os.path.join(folder, f"{base} ({c}){ext}")
                try:
                    os.rename(final_filename, new_path)
                    final_filename = new_path
                except Exception:
                    pass  # rename failed — keep original name

        # --- Prepend audio codec label to audio filename ---
        elif fmt == 'mp3' and final_filename and os.path.exists(final_filename):
            label = qual.upper()           # e.g. "MP3", "FLAC", "OGG", "OPUS"
            folder   = os.path.dirname(final_filename)
            old_name = os.path.basename(final_filename)
            new_name = f"[{label}] {old_name}"
            new_path = os.path.join(folder, new_name)
            # Resolve collision
            if os.path.exists(new_path) and new_path != final_filename:
                base, ext = os.path.splitext(new_name)
                c = 1
                while os.path.exists(os.path.join(folder, f"{base} ({c}){ext}")):
                    c += 1
                new_path = os.path.join(folder, f"{base} ({c}){ext}")
            try:
                os.rename(final_filename, new_path)
                final_filename = new_path
            except Exception:
                pass  # rename failed — keep original name


        abs_path = os.path.abspath(final_filename) if final_filename else save_dir
        root.after(0, update_ui_success, abs_path)

    except Exception as e:
        root.after(0, update_ui_error, str(e))

def height_to_label(h):
    """Convert a pixel height to a human-readable quality label."""
    if h is None:
        return None
    if h >= 2160: return "4K"
    if h >= 1440: return "1440p"
    if h >= 1080: return "1080p"
    if h >= 720:  return "720p"
    if h >= 480:  return "480p"
    if h >= 360:  return "360p"
    if h >= 240:  return "240p"
    return f"{h}p"

def _short_path(path, max_len=38):
    """Shorten a path for display: keep drive + last segment(s)."""
    if len(path) <= max_len:
        return path
    parts = path.replace("\\", "/").split("/")
    short = "..." + "/" + parts[-1]
    return short if len(short) <= max_len else short[:max_len]

def update_ui_success(filepath):
    global last_downloaded_file
    last_downloaded_file = filepath
    set_status("Done — file ready.", SUCCESS)
    open_folder_btn.set_enabled(True)

def update_ui_error(error_msg):
    set_status("Download failed.", ERROR)
    messagebox.showerror("yt-dlp Error", error_msg)

# Remembers the last chosen value for each mode so switching back restores it
_last_video_quality = _cfg.get("quality",      "1080p")
_last_audio_codec   = _cfg.get("audio_codec",  "MP3")

def on_format_change(*_):
    global _last_video_quality, _last_audio_codec
    fmt = format_toggle.get()
    if fmt == "mp3":
        # Snapshot current video quality before switching away
        _last_video_quality = quality_menu.get()
        quality_menu.set_options(AUDIO_CODECS, _last_audio_codec)
    else:
        # Snapshot current audio codec before switching away
        _last_audio_codec = quality_menu.get()
        quality_menu.set_options(VIDEO_QUALITIES, _last_video_quality)
    save_config()



# ---------------------------------------------------------------------------
# Window Management
# ---------------------------------------------------------------------------
root = tk.Tk()
root.withdraw()
root.title("SimpleYouTubeDownloader")
root.overrideredirect(True)
root.geometry(prev_geometry)
root.configure(bg=BG)

# Set taskbar / Alt-Tab icon
try:
    if getattr(sys, 'frozen', False):
        # When running as a PyInstaller exe the icon is embedded — use the exe itself
        root.iconbitmap(sys.executable)
    else:
        _icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icon.ico')
        if os.path.exists(_icon_path):
            root.iconbitmap(_icon_path)
except Exception:
    pass

def toggle_fullscreen(_=None):
    global is_fullscreen, prev_geometry
    if not is_fullscreen:
        prev_geometry = root.geometry()
        root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
    else: root.geometry(prev_geometry)
    is_fullscreen = not is_fullscreen

# ---------------------------------------------------------------------------
# Taskbar / Alt-Tab fix (Windows)
# ---------------------------------------------------------------------------
# overrideredirect(True) removes the native border AND drops the window from
# the taskbar / Alt-Tab list on Windows. That's what caused the "crash":
# Alt-Tab had nothing valid to switch to/from, and the old minimize_app()
# worked around the missing taskbar entry by toggling overrideredirect
# off -> iconify -> on again. Flipping overrideredirect while the window
# isn't fully viewable can raise a fatal Tcl error ("can't set
# overrideredirect: window not viewable"), which is what was killing the app.
#
# Fix: give the window a real taskbar/Alt-Tab identity via the Win32 API
# (WS_EX_APPWINDOW) once, at startup, so overrideredirect never has to be
# toggled again. Minimize/restore then just uses normal iconify/deiconify.
def enable_taskbar_presence():
    if sys.platform != "win32":
        root.deiconify()
        return
    try:
        import ctypes
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception:
        pass  # never let this break the app on non-standard setups
    finally:
        root.deiconify()

def minimize_app():
    if sys.platform == "win32":
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            ctypes.windll.user32.ShowWindow(hwnd, 6) # SW_MINIMIZE
        except Exception:
            root.iconify()
    else:
        root.iconify()

def close_app():
    pid = os.getpid()
    try:
        subprocess.run(f"taskkill /F /T /PID {pid}", shell=True, creationflags=0x08000000)
    except:
        pass
    root.destroy()
    sys.exit(0)

# Custom Title Bar
title_bar = tk.Frame(root, bg=TITLE_BG, height=32); title_bar.pack(fill=tk.X, side=tk.TOP)
title_bar.pack_propagate(False)
title_label = tk.Label(title_bar, text="SimpleYouTubeDownloader", bg=TITLE_BG, fg=MUTED, font=FONT_TITLE)
title_label.pack(side=tk.LEFT, padx=12)
FlatButton(title_bar, bg=TITLE_BG, hover_bg=ERROR, fg=FG, text="✕", command=close_app, width=4).pack(side=tk.RIGHT, fill=tk.Y)
FlatButton(title_bar, bg=TITLE_BG, hover_bg=BTN_HOV, fg=FG, text="⛶", command=toggle_fullscreen, width=4).pack(side=tk.RIGHT, fill=tk.Y)
FlatButton(title_bar, bg=TITLE_BG, hover_bg=BTN_HOV, fg=FG, text="—", command=minimize_app, width=4).pack(side=tk.RIGHT, fill=tk.Y)
FlatButton(title_bar, bg=TITLE_BG, hover_bg=BTN_HOV, fg=ACCENT, text="❤️Support Developer", font=FONT, command=lambda: webbrowser.open("https://www.paypal.com/paypalme/caveedits"), padx=10).pack(side=tk.RIGHT, fill=tk.Y)

# ---------------------------------------------------------------------------
# Window Dragging (move) + Resizing
# ---------------------------------------------------------------------------
# The previous version stored drag_data["x"]/["y"] as 0 by default (never
# None), and only bound drag handlers to the title bar + label. That part
# worked, but there was NO way at all to resize the window once it was
# small, because overrideredirect(True) strips out the OS resize border.
# We add an explicit resize grip in the bottom-right corner and make the
# move-drag logic reset itself cleanly on release so it never gets "stuck".
drag_data = {"x": None, "y": None}

def start_drag(event):
    if not is_fullscreen:
        drag_data["x"], drag_data["y"] = event.x, event.y

def do_drag(event):
    if not is_fullscreen and drag_data["x"] is not None:
        x = root.winfo_pointerx() - drag_data["x"]
        y = root.winfo_pointery() - drag_data["y"]
        root.geometry(f"+{x}+{y}")

def end_drag(_event):
    drag_data["x"], drag_data["y"] = None, None

for widget in (title_bar, title_label):
    widget.bind("<ButtonPress-1>", start_drag)
    widget.bind("<B1-Motion>", do_drag)
    widget.bind("<ButtonRelease-1>", end_drag)

# Layout
wrapper = tk.Frame(root, bg=BG)
wrapper.pack(fill=tk.BOTH, expand=True)

content = tk.Frame(wrapper, bg=BG)
content.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

panel_card = tk.Frame(content, bg=PANEL_BG, padx=30, pady=25, width=420, height=460)
panel_card.pack(side=tk.LEFT, padx=12, pady=24)
panel_card.pack_propagate(False)

url_input = CleanEntry(panel_card, PLACEHOLDER); url_input.pack(fill=tk.X, ipady=7)
url_input.bind("<FocusOut>", on_url_committed, add="+")
url_input.bind("<Return>", on_url_committed, add="+")
time_frame  = tk.Frame(panel_card, bg=PANEL_BG); time_frame.pack(fill=tk.X, pady=10)
end_input   = TimeEntry(time_frame, "End  (HH:MM:SS)")
start_input = TimeEntry(time_frame, "Start (HH:MM:SS)", next_widget=end_input)
start_input.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=7, padx=(0, 5))
end_input.pack(  side=tk.LEFT, fill=tk.X, expand=True, ipady=7, padx=(5, 0))

# Initialize quality_menu with the right options for the saved format
_init_quality_opts    = AUDIO_CODECS    if _cfg["format"] == "mp3" else VIDEO_QUALITIES
_init_quality_default = _cfg.get("audio_codec", "MP3") if _cfg["format"] == "mp3" else _cfg["quality"]
quality_menu  = CustomDropdown(panel_card, _init_quality_opts, _init_quality_default)
quality_menu.pack(fill=tk.X, ipady=4, pady=5)
conflict_menu = CustomDropdown(panel_card, ["Overwrite", "Keep Both", "Skip Existing"], _cfg["conflict"])
conflict_menu.pack(fill=tk.X, ipady=4, pady=5)
format_toggle = SegmentedToggle(panel_card, ["mp4", "mp3"], _cfg["format"])
format_toggle.pack(pady=10)
download_btn  = FlatButton(panel_card, bg=ACCENT, hover_bg=ACCENT_HOV, text="Download", command=start_download, font=FONT_BOLD)
download_btn.pack(fill=tk.X, ipady=8)

# Auto-save on any preference change; format toggle also swaps quality options
quality_menu.var.trace_add( "write", lambda *_: save_config())
conflict_menu.var.trace_add("write", lambda *_: save_config())
format_toggle.var.trace_add("write", on_format_change)



# Folder row: shows current save path + Change button
folder_row = tk.Frame(panel_card, bg=PANEL_BG)
folder_row.pack(fill=tk.X, pady=(6, 0))
folder_label = tk.Label(folder_row, text=_short_path(save_dir), bg=PANEL_BG, fg=MUTED, font=FONT_SM, anchor="w")
folder_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
FlatButton(folder_row, bg=FIELD_BG, hover_bg=BTN_HOV, fg=MUTED, text="📁 Change", command=choose_folder, font=FONT_SM).pack(side=tk.RIGHT)

# Footer: idle/status text + Open Folder link
footer = tk.Frame(panel_card, bg=PANEL_BG)
footer.pack(fill=tk.X, side=tk.BOTTOM, pady=(16, 0))

status_label = tk.Label(footer, text="System idling...", bg=PANEL_BG, fg=MUTED, font=FONT_SM)
status_label.pack(side=tk.LEFT)

open_folder_btn = LinkButton(footer, text="Open Folder", command=open_file_location)
open_folder_btn.pack(side=tk.RIGHT)

# --- Video preview panel (right side): title, thumbnail, views, save thumbnail ---
preview_card = tk.Frame(content, bg=PANEL_BG, padx=20, pady=20, width=300, height=460)
preview_card.pack(side=tk.LEFT, padx=12, pady=24)
preview_card.pack_propagate(False)

preview_heading = tk.Label(preview_card, text="VIDEO PREVIEW", bg=PANEL_BG, fg=MUTED, font=FONT_TITLE)
preview_heading.pack(anchor="w", pady=(0, 12))

thumb_frame = tk.Frame(preview_card, bg=FIELD_BG, width=THUMB_W, height=THUMB_H)
thumb_frame.pack(pady=(0, 12))
thumb_frame.pack_propagate(False)
thumb_label = tk.Label(thumb_frame, bg=FIELD_BG, fg=MUTED, text="No thumbnail yet", font=FONT_SM)
thumb_label.pack(fill=tk.BOTH, expand=True)

preview_title = tk.Label(preview_card, text="Paste a link to preview", bg=PANEL_BG, fg=FG, font=FONT_BOLD, wraplength=THUMB_W, justify=tk.LEFT, anchor="w")
preview_title.pack(fill=tk.X, pady=(0, 6))

preview_views = tk.Label(preview_card, text="", bg=PANEL_BG, fg=MUTED, font=FONT_SM, anchor="w")
preview_views.pack(fill=tk.X, pady=(0, 16))

save_thumb_btn = FlatButton(preview_card, bg=ACCENT, hover_bg=ACCENT_HOV, disabled_bg=ACCENT_DIS, text="Save Thumbnail", command=save_thumbnail, font=FONT)
save_thumb_btn.pack(fill=tk.X, ipady=8, side=tk.BOTTOM)
save_thumb_btn.set_enabled(False)

# Resize grip (bottom-right corner) so the window can be resized even
# though it has no native OS border (overrideredirect(True) removes it).
resize_grip = tk.Label(root, text="◢", bg=BG, fg=MUTED, font=("Segoe UI", 10), cursor="sizing")
resize_grip.place(relx=1.0, rely=1.0, anchor=tk.SE, x=-2, y=-2)

resize_data = {"x": None, "y": None, "w": None, "h": None}

def start_resize(event):
    if is_fullscreen:
        return
    resize_data["x"] = event.x_root
    resize_data["y"] = event.y_root
    resize_data["w"] = root.winfo_width()
    resize_data["h"] = root.winfo_height()

def do_resize(event):
    if is_fullscreen or resize_data["x"] is None:
        return
    dx = event.x_root - resize_data["x"]
    dy = event.y_root - resize_data["y"]
    new_w = max(MIN_WIDTH, resize_data["w"] + dx)
    new_h = max(MIN_HEIGHT, resize_data["h"] + dy)
    root.geometry(f"{new_w}x{new_h}")

def end_resize(_event):
    resize_data["x"], resize_data["y"] = None, None

resize_grip.bind("<ButtonPress-1>", start_resize)
resize_grip.bind("<B1-Motion>", do_resize)
resize_grip.bind("<ButtonRelease-1>", end_resize)

# Give the window a real taskbar entry so Alt-Tab and minimize behave like
# a normal app instead of crashing (see comment above enable_taskbar_presence).
root.update_idletasks()
enable_taskbar_presence()

# Safety net: if any future event-callback raises an exception, print it
# instead of letting it propagate and take down the whole mainloop.
def _safe_callback_exception(exc, val, tb):
    import traceback
    traceback.print_exception(exc, val, tb)

root.report_callback_exception = _safe_callback_exception

root.mainloop()