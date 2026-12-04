from __future__ import annotations

import importlib
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

try:
    import yt_dlp
except ImportError:
    yt_dlp = None


QUALITY_OPTIONS = ("Best available", "4320p", "2160p", "1440p", "1080p", "720p", "480p", "360p")
AUDIO_OPTIONS = ("Best available (original)", "MP3", "M4A", "WAV")


def parse_playlist_items(value: str) -> set[int]:
    items: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            raise ValueError("Use comma-separated item numbers or ranges, such as 1,3,5-8.")
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2 or not all(bound.strip().isdigit() for bound in bounds):
                raise ValueError("Use positive item numbers and ranges, such as 1,3,5-8.")
            start, end = (int(bound.strip()) for bound in bounds)
            if start < 1 or end < start:
                raise ValueError("Playlist ranges must start at 1 or higher and end after they start.")
            items.update(range(start, end + 1))
        else:
            if not part.isdigit() or int(part) < 1:
                raise ValueError("Use positive item numbers, such as 1,3,5-8.")
            items.add(int(part))
    return items


def playlist_only_url(url: str) -> str:
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if not any(key == "list" and value for key, value in query):
        return url
    playlist_query = [
        (key, value) for key, value in query if key not in {"v", "index", "start_radio"}
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(playlist_query), parts.fragment)
    )


@dataclass
class DownloadTab:
    number: int
    url: str = ""
    folder: str = field(default_factory=lambda: str(Path.home() / "Downloads"))
    quality: str = "720p"
    download_mode: str = "Video"
    audio_format: str = AUDIO_OPTIONS[0]
    start: str = "1"
    end: str = ""
    skip: str = ""
    is_playlist: bool = False
    loaded_url: str | None = None
    download_url: str | None = None
    entries: list[tuple[int, str]] = field(default_factory=list)
    selected_indices: set[int] = field(default_factory=set)
    info: str = "No video loaded"
    status: str = "Paste a video or playlist URL to get started."
    loading: bool = False
    running: bool = False
    downloaded: bool = False
    settings_tab: str = "video"


class YTDownloadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("YT Download")
        self.geometry("900x700")
        self.minsize(720, 560)

        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.jobs = [DownloadTab(number=1)]
        self.active_job = self.jobs[0]
        self.entries: list[tuple[int, str]] = []
        self.entry_vars: list[tuple[int, tk.BooleanVar]] = []
        self.entry_titles: dict[int, str] = {}
        self.yt_dlp = yt_dlp
        self.ffmpeg_path = self._find_ffmpeg()
        self.dependencies_loading = False

        self.url_var = tk.StringVar()
        self.folder_var = tk.StringVar(value=str(Path.home() / "Downloads"))
        self.quality_var = tk.StringVar(value="720p")
        self.audio_var = tk.StringVar(value=AUDIO_OPTIONS[0])
        self.start_var = tk.StringVar(value="1")
        self.end_var = tk.StringVar()
        self.skip_var = tk.StringVar()
        self.status_var = tk.StringVar(value=self.active_job.status)

        self._style_ui()
        self._build_ui()
        self._refresh_job_tabs()
        self.after(100, self._process_events)
        if self.yt_dlp is None or self.ffmpeg_path is None:
            self._setup_yt_dlp()

    def _style_ui(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TFrame", background="#f3f6fb")
        style.configure(
            "TLabel",
            background="#f3f6fb",
            foreground="#17263c",
            font=("Segoe UI", 10),
        )
        style.configure(
            "TLabelframe",
            background="#f3f6fb",
            bordercolor="#dce4ef",
            relief="solid",
        )
        style.configure(
            "TLabelframe.Label",
            background="#f3f6fb",
            foreground="#17263c",
            font=("Segoe UI", 10, "bold"),
        )
        style.configure(
            "TNotebook",
            background="#f3f6fb",
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background="#e6ebf3",
            foreground="#41536c",
            padding=(18, 9),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#ffffff")],
            foreground=[("selected", "#235dff")],
        )
        style.configure(
            "JobTab.TButton",
            background="#e6ebf3",
            foreground="#41536c",
            borderwidth=0,
            padding=(13, 8),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "JobTab.TButton",
            background=[("active", "#d9e3f5")],
            foreground=[("active", "#235dff")],
        )
        style.configure(
            "JobTabSelected.TButton",
            background="#ffffff",
            foreground="#235dff",
            borderwidth=0,
            padding=(13, 8),
            font=("Segoe UI", 10, "bold"),
        )
        style.configure(
            "Primary.TButton",
            background="#235dff",
            foreground="#ffffff",
            borderwidth=0,
            padding=(16, 9),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("disabled", "#aab8d2"), ("active", "#1749d0")],
            foreground=[("disabled", "#f4f6fb")],
        )
        style.configure("TEntry", padding=8)
        style.configure("TCombobox", padding=6)

    def _build_ui(self) -> None:
        self.configure(background="#f3f6fb")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)

        header = ttk.Frame(self, padding=(18, 18, 18, 10))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="YT Download", font=("Segoe UI", 20, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            header,
            text="Download videos or choose individual items from a playlist.",
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        self.job_tabs_frame = ttk.Frame(self, padding=(18, 0, 18, 8))
        self.job_tabs_frame.grid(row=1, column=0, sticky="ew")
        self.job_tabs_frame.columnconfigure(0, weight=1)

        source = ttk.LabelFrame(self, text="Video or playlist", padding=12)
        source.grid(row=2, column=0, sticky="ew", padx=18, pady=(4, 8))
        source.columnconfigure(0, weight=1)
        self.url_entry = ttk.Entry(source, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.load_button = ttk.Button(
            source, text="Load", command=self._load_url, style="Primary.TButton"
        )
        self.load_button.grid(row=0, column=1)
        self.info_label = ttk.Label(source, text="No video loaded")
        self.info_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        destination = ttk.LabelFrame(self, text="Save to", padding=12)
        destination.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 8))
        destination.columnconfigure(0, weight=1)
        ttk.Entry(destination, textvariable=self.folder_var).grid(
            row=0, column=0, sticky="ew", padx=(0, 8)
        )
        ttk.Button(destination, text="Browse…", command=self._choose_folder).grid(
            row=0, column=1
        )

        self.tabs = ttk.Notebook(self)
        self.tabs.grid(row=4, column=0, sticky="nsew", padx=18, pady=(0, 8))
        self.video_tab = ttk.Frame(self.tabs, padding=16)
        self.playlist_tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(self.video_tab, text="Video / audio")
        self.tabs.add(self.playlist_tab, text="Playlist")
        self._build_video_tab()
        self._build_playlist_tab()

        footer = ttk.Frame(self, padding=(18, 4, 18, 16))
        footer.grid(row=5, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(footer, textvariable=self.status_var)
        self.status_label.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=150)
        self.progress.grid(row=0, column=1, padx=10)
        self.download_button = ttk.Button(
            footer,
            text="Download",
            command=self._start_download,
            state="disabled",
            style="Primary.TButton",
        )
        self.download_button.grid(row=0, column=2)

    def _refresh_job_tabs(self) -> None:
        for child in self.job_tabs_frame.winfo_children():
            child.destroy()
        for job in self.jobs:
            if job.running:
                marker = "  ·  Downloading"
            elif job.loading:
                marker = "  ·  Loading"
            elif job.downloaded:
                marker = "  ·  Done"
            elif job.status == "An error occurred.":
                marker = "  ·  Error"
            elif job.loaded_url:
                marker = "  ·  Ready"
            else:
                marker = ""
            style = (
                "JobTabSelected.TButton"
                if job is self.active_job
                else "JobTab.TButton"
            )
            ttk.Button(
                self.job_tabs_frame,
                text=f"Tab {job.number}{marker}",
                command=lambda selected=job: self._select_job(selected),
                style=style,
            ).pack(side="left", padx=(0, 5))
        ttk.Button(
            self.job_tabs_frame,
            text="+",
            command=self._add_job,
            style="Primary.TButton",
            width=3,
        ).pack(side="left")

    def _save_active_job(self) -> None:
        job = self.active_job
        job.url = self.url_var.get()
        job.folder = self.folder_var.get()
        job.quality = self.quality_var.get()
        job.audio_format = self.audio_var.get()
        job.download_mode = self.mode_var.get()
        job.start = self.start_var.get()
        job.end = self.end_var.get()
        job.skip = self.skip_var.get()
        if self.tabs.select() == str(self.playlist_tab):
            job.settings_tab = "playlist"
        else:
            job.settings_tab = "video"
        job.selected_indices = {
            index for index, variable in self.entry_vars if variable.get()
        }

    def _restore_job(self, job: DownloadTab) -> None:
        self.active_job = job
        self.url_var.set(job.url)
        self.folder_var.set(job.folder)
        self.quality_var.set(job.quality)
        self.audio_var.set(job.audio_format)
        self.mode_var.set(job.download_mode)
        self.start_var.set(job.start)
        self.end_var.set(job.end)
        self.skip_var.set(job.skip)
        self.entries = job.entries
        self.info_label.configure(text=job.info)
        self._render_playlist()
        self.tabs.select(self.playlist_tab if job.settings_tab == "playlist" else self.video_tab)
        self._update_format_controls()
        self.status_var.set(job.status)
        self._set_controls_state()
        if job.loading or job.running:
            self.progress.start(10)
        else:
            self.progress.stop()
        self._refresh_job_tabs()

    def _select_job(self, job: DownloadTab) -> None:
        if job is self.active_job:
            return
        self._save_active_job()
        self._restore_job(job)

    def _add_job(self) -> None:
        self._save_active_job()
        job = DownloadTab(
            number=max(item.number for item in self.jobs) + 1,
            loading=self.dependencies_loading,
            status=(
                "Setting up yt-dlp and FFmpeg…"
                if self.dependencies_loading
                else "Paste a video or playlist URL to get started."
            ),
        )
        self.jobs.append(job)
        self._restore_job(job)
        self.url_entry.focus_set()

    def _set_controls_state(self) -> None:
        job = self.active_job
        self.load_button.configure(
            state="disabled" if job.loading or self.dependencies_loading else "normal"
        )
        self.download_button.configure(
            state=(
                "normal"
                if job.loaded_url == self.url_var.get().strip()
                and not job.loading
                and not job.running
                and not self.dependencies_loading
                else "disabled"
            )
        )

    def _build_video_tab(self) -> None:
        self.video_tab.columnconfigure(1, weight=1)
        ttk.Label(self.video_tab, text="Download type").grid(row=0, column=0, sticky="w")
        self.mode_var = tk.StringVar(value="Video")
        mode = ttk.Combobox(
            self.video_tab,
            textvariable=self.mode_var,
            values=("Video", "Audio only"),
            state="readonly",
            width=24,
        )
        mode.grid(row=0, column=1, sticky="w", padx=(12, 0))
        mode.bind("<<ComboboxSelected>>", self._update_format_controls)

        self.quality_label = ttk.Label(self.video_tab, text="Maximum video quality")
        self.quality_label.grid(row=1, column=0, sticky="w", pady=(16, 0))
        self.quality_combo = ttk.Combobox(
            self.video_tab,
            textvariable=self.quality_var,
            values=QUALITY_OPTIONS,
            state="readonly",
            width=24,
        )
        self.quality_combo.grid(row=1, column=1, sticky="w", padx=(12, 0), pady=(16, 0))

        self.audio_label = ttk.Label(self.video_tab, text="Audio format")
        self.audio_label.grid(row=2, column=0, sticky="w", pady=(16, 0))
        self.audio_combo = ttk.Combobox(
            self.video_tab,
            textvariable=self.audio_var,
            values=AUDIO_OPTIONS,
            state="readonly",
            width=24,
        )
        self.audio_combo.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=(16, 0))
        ttk.Label(
            self.video_tab,
            text=(
                "Converted audio formats (MP3, M4A, WAV) require FFmpeg. "
                "Best available keeps the source audio format."
            ),
            wraplength=700,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(18, 0))
        self._update_format_controls()

    def _build_playlist_tab(self) -> None:
        self.playlist_tab.columnconfigure(0, weight=1)
        self.playlist_tab.rowconfigure(2, weight=1)

        controls = ttk.Frame(self.playlist_tab)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(controls, text="Select all", command=lambda: self._select_all(True)).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(controls, text="Clear selection", command=lambda: self._select_all(False)).pack(
            side="left", padx=(0, 14)
        )
        ttk.Label(controls, text="Start").pack(side="left")
        self.start_entry = ttk.Spinbox(
            controls, from_=1, to=999999, textvariable=self.start_var, width=8
        )
        self.start_entry.pack(side="left", padx=(6, 12))
        ttk.Label(controls, text="End").pack(side="left")
        self.end_entry = ttk.Entry(controls, textvariable=self.end_var, width=8)
        self.end_entry.pack(side="left", padx=(6, 12))
        ttk.Label(controls, text="Skip").pack(side="left")
        self.skip_entry = ttk.Entry(controls, textvariable=self.skip_var, width=24)
        self.skip_entry.pack(side="left", padx=(6, 0), fill="x", expand=True)

        format_controls = ttk.Frame(self.playlist_tab)
        format_controls.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(format_controls, text="Download").pack(side="left")
        self.playlist_mode_combo = ttk.Combobox(
            format_controls,
            textvariable=self.mode_var,
            values=("Video", "Audio only"),
            state="readonly",
            width=14,
        )
        self.playlist_mode_combo.pack(side="left", padx=(6, 14))
        self.playlist_mode_combo.bind(
            "<<ComboboxSelected>>", self._update_format_controls
        )

        self.playlist_quality_label = ttk.Label(format_controls, text="Quality")
        self.playlist_quality_label.pack(side="left")
        self.playlist_quality_combo = ttk.Combobox(
            format_controls,
            textvariable=self.quality_var,
            values=QUALITY_OPTIONS,
            state="readonly",
            width=18,
        )
        self.playlist_quality_combo.pack(side="left", padx=(6, 14))

        self.playlist_audio_label = ttk.Label(format_controls, text="Audio format")
        self.playlist_audio_label.pack(side="left")
        self.playlist_audio_combo = ttk.Combobox(
            format_controls,
            textvariable=self.audio_var,
            values=AUDIO_OPTIONS,
            state="readonly",
            width=27,
        )
        self.playlist_audio_combo.pack(side="left", padx=(6, 0))

        list_frame = ttk.Frame(self.playlist_tab)
        list_frame.grid(row=2, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        scrollbar = ttk.Scrollbar(
            list_frame, orient="vertical"
        )
        self.playlist_rows = ttk.Treeview(
            list_frame,
            show="tree",
            selectmode="none",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self.playlist_rows.yview)
        self.playlist_rows.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.playlist_rows.bind("<Button-1>", self._toggle_playlist_item)
        self.playlist_rows.insert(
            "", "end", iid="empty", text="Load a playlist to select items."
        )
        self._update_format_controls()

    def _update_format_controls(self, _event: tk.Event[Any] | None = None) -> None:
        is_audio = self.mode_var.get() == "Audio only"
        self.quality_label.configure(state="disabled" if is_audio else "normal")
        self.quality_combo.configure(state="disabled" if is_audio else "readonly")
        self.audio_label.configure(state="normal" if is_audio else "disabled")
        self.audio_combo.configure(state="readonly" if is_audio else "disabled")
        if hasattr(self, "playlist_quality_combo"):
            self.playlist_quality_label.configure(
                state="disabled" if is_audio else "normal"
            )
            self.playlist_quality_combo.configure(
                state="disabled" if is_audio else "readonly"
            )
            self.playlist_audio_label.configure(
                state="normal" if is_audio else "disabled"
            )
            self.playlist_audio_combo.configure(
                state="readonly" if is_audio else "disabled"
            )

    def _choose_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.folder_var.get())
        if selected:
            self.folder_var.set(selected)

    @staticmethod
    def _find_ffmpeg() -> str | None:
        ffmpeg_path = shutil.which("ffmpeg")
        if ffmpeg_path:
            return ffmpeg_path
        try:
            imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
            ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, OSError, RuntimeError):
            return None
        return ffmpeg_path if Path(ffmpeg_path).is_file() else None

    def _setup_yt_dlp(self) -> None:
        if self.dependencies_loading:
            return
        self.dependencies_loading = True
        for job in self.jobs:
            job.loading = True
            job.status = "Setting up yt-dlp and FFmpeg…"
        self.status_var.set(self.active_job.status)
        self._set_controls_state()
        self._refresh_job_tabs()
        threading.Thread(target=self._install_yt_dlp, daemon=True).start()

    def _install_yt_dlp(self) -> None:
        try:
            packages = []
            if self.yt_dlp is None:
                packages.append("yt-dlp")
            if self.ffmpeg_path is None:
                packages.append("imageio-ffmpeg")
            if packages:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "install",
                        "--user",
                        "--upgrade",
                        *packages,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=300,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
                if result.returncode:
                    details = (result.stderr or result.stdout).strip()
                    raise RuntimeError(
                        details[-2500:] or f"pip exited with code {result.returncode}."
                    )
            importlib.invalidate_caches()
            module = self.yt_dlp or importlib.import_module("yt_dlp")
            ffmpeg_path = self._find_ffmpeg()
            if ffmpeg_path is None:
                raise RuntimeError(
                    "FFmpeg was installed but its executable could not be found. "
                    "Check your internet connection and retry."
                )
            self.events.put(("dependencies_ready", (module, ffmpeg_path)))
        except Exception as error:
            self.events.put(("dependency_error", str(error)))

    def _load_url(self) -> None:
        if self.dependencies_loading:
            self.status_var.set("Setting up yt-dlp and FFmpeg…")
            return
        if self.yt_dlp is None or self.ffmpeg_path is None:
            if messagebox.askretrycancel(
                "Downloader setup needed",
                "yt-dlp or FFmpeg is not installed. Retry setup now? An internet connection is required.",
            ):
                self._setup_yt_dlp()
            return
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Paste a video or playlist URL first.")
            return
        job = self.active_job
        if job.loading or job.running:
            return

        extract_url = playlist_only_url(url)
        has_playlist = any(
            key == "list" and value
            for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
        )
        job.url = url
        job.loaded_url = None
        job.download_url = None
        job.loading = True
        job.info = "Reading playlist quickly…" if has_playlist else "Reading URL…"
        job.status = "Loading all playlist items…" if has_playlist else "Loading video…"
        self.entries = []
        job.entries = self.entries
        job.selected_indices.clear()
        self.info_label.configure(text=job.info)
        self._set_controls_state()
        self.status_var.set(job.status)
        self.progress.start(10)
        self._refresh_job_tabs()
        self._render_playlist()
        threading.Thread(
            target=self._inspect_url,
            args=(job.number, url, extract_url),
            daemon=True,
        ).start()

    def _inspect_url(self, job_number: int, url: str, extract_url: str) -> None:
        try:
            if self.yt_dlp is None:
                raise RuntimeError("yt-dlp is not installed.")
            options: dict[str, Any] = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noplaylist": False,
            }
            if any(
                key == "list" and value
                for key, value in parse_qsl(
                    urlsplit(url).query, keep_blank_values=True
                )
            ):
                options["extract_flat"] = "in_playlist"
                options["ignoreerrors"] = True
            with self.yt_dlp.YoutubeDL(options) as downloader:
                info = downloader.extract_info(extract_url, download=False)
            self.events.put(("loaded", (job_number, url, extract_url, info)))
        except Exception as error:
            self.events.put(("error", (job_number, f"Could not load URL: {error}")))

    def _show_loaded_info(
        self,
        job: DownloadTab,
        url: str,
        extract_url: str,
        info: dict[str, Any],
    ) -> None:
        job.loaded_url = url
        job.download_url = extract_url
        job.loading = False
        job.downloaded = False
        raw_entries = info.get("entries")
        if raw_entries is not None:
            job.is_playlist = True
            job.entries = []
            for position, entry in enumerate(raw_entries, start=1):
                if not entry:
                    continue
                index = entry.get("playlist_index") or position
                title = entry.get("title") or entry.get("id") or "Untitled video"
                job.entries.append((int(index), str(title)))

            title = info.get("title") or "Playlist"
            job.info = f"Playlist: {title} — {len(job.entries)} items"
            job.selected_indices = {index for index, _ in job.entries}
            job.settings_tab = "playlist"
        else:
            job.is_playlist = False
            job.entries = []
            job.selected_indices.clear()
            title = info.get("title") or "Video"
            job.info = f"Video: {title}"
            job.settings_tab = "video"
        job.status = "Ready. Existing completed files will be left untouched."
        if job is self.active_job:
            self.entries = job.entries
            self.info_label.configure(text=job.info)
            self._render_playlist()
            self.tabs.select(
                self.playlist_tab if job.settings_tab == "playlist" else self.video_tab
            )
            self.status_var.set(job.status)
            self.progress.stop()
            self._set_controls_state()
        self._refresh_job_tabs()

    def _render_playlist(self) -> None:
        children = self.playlist_rows.get_children()
        if children:
            self.playlist_rows.delete(*children)
        self.entry_vars = []
        self.entry_titles = dict(self.entries)
        if not self.entries:
            self.playlist_rows.insert(
                "", "end", iid="empty", text="No downloadable playlist items were found."
            )
            return

        for index, title in self.entries:
            selected = tk.BooleanVar(value=index in self.active_job.selected_indices)
            self.entry_vars.append((index, selected))
            self.playlist_rows.insert(
                "",
                "end",
                iid=str(index),
                text=f"{'☑' if selected.get() else '☐'}  {index}. {title}",
            )

    def _toggle_playlist_item(self, event: tk.Event[Any]) -> None:
        item = self.playlist_rows.identify_row(event.y)
        if not item.isdigit():
            return
        index = int(item)
        for item_index, variable in self.entry_vars:
            if item_index == index:
                variable.set(not variable.get())
                self.playlist_rows.item(
                    item,
                    text=f"{'☑' if variable.get() else '☐'}  {index}. "
                    f"{self.entry_titles[index]}",
                )
                self._save_active_job()
                break

    def _select_all(self, selected: bool) -> None:
        for index, variable in self.entry_vars:
            variable.set(selected)
            if self.playlist_rows.exists(str(index)):
                self.playlist_rows.item(
                    str(index),
                    text=f"{'☑' if selected else '☐'}  {index}. "
                    f"{self.entry_titles[index]}",
                )
        self._save_active_job()

    def _start_download(self) -> None:
        if self.dependencies_loading:
            self.status_var.set("Setting up yt-dlp and FFmpeg…")
            return
        if self.yt_dlp is None or self.ffmpeg_path is None:
            if messagebox.askretrycancel(
                "Downloader setup needed",
                "yt-dlp or FFmpeg is not installed. Retry setup now? An internet connection is required.",
            ):
                self._setup_yt_dlp()
            return
        job = self.active_job
        url = self.url_var.get().strip()
        folder = Path(self.folder_var.get()).expanduser()
        if not url:
            messagebox.showwarning("Missing URL", "Load a video or playlist first.")
            return
        if job.loaded_url != url:
            messagebox.showwarning(
                "Load URL first",
                "The URL has changed. Load it first so its video or playlist items can be checked.",
            )
            return
        if not folder.is_dir():
            messagebox.showwarning("Invalid folder", "Choose an existing output folder.")
            return
        if job.loading or job.running:
            return

        is_playlist = job.is_playlist
        selected_indices: list[int] | None = None
        if is_playlist:
            try:
                start_at = int(self.start_var.get())
                if start_at < 1:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("Invalid start item", "Enter a playlist item number of 1 or more.")
                return
            end_text = self.end_var.get().strip()
            if end_text:
                try:
                    end_at = int(end_text)
                    if end_at < start_at:
                        raise ValueError
                except ValueError:
                    messagebox.showwarning(
                        "Invalid end item",
                        "Enter an end item number that is the same as or greater than the start.",
                    )
                    return
            else:
                end_at = None
            try:
                skipped_indices = (
                    parse_playlist_items(self.skip_var.get().strip())
                    if self.skip_var.get().strip()
                    else set()
                )
            except ValueError as error:
                messagebox.showwarning("Invalid skip list", str(error))
                return
            selected_indices = [
                index
                for index, variable in self.entry_vars
                if variable.get()
                and index >= start_at
                and (end_at is None or index <= end_at)
                and index not in skipped_indices
            ]
            if not selected_indices:
                messagebox.showwarning(
                    "Nothing selected",
                    "No selected playlist items remain in the start/end range after skipping items.",
                )
                return

        job.running = True
        job.status = "Preparing download…"
        audio_only = self.mode_var.get() == "Audio only"
        quality = self.quality_var.get()
        audio_format = self.audio_var.get()
        self._set_controls_state()
        self.status_var.set(job.status)
        self.progress.start(10)
        self._refresh_job_tabs()
        threading.Thread(
            target=self._download,
            args=(
                job.number,
                job.download_url or url,
                str(folder),
                is_playlist,
                selected_indices,
                audio_only,
                quality,
                audio_format,
            ),
            daemon=True,
        ).start()

    def _download(
        self,
        job_number: int,
        url: str,
        folder: str,
        is_playlist: bool,
        selected_indices: list[int] | None,
        audio_only: bool,
        quality: str,
        audio_format: str,
    ) -> None:
        try:
            if self.yt_dlp is None:
                raise RuntimeError("yt-dlp is not installed.")
            if self.ffmpeg_path is None:
                raise RuntimeError(
                    "FFmpeg is missing. Restart the app while connected to the internet "
                    "to install it automatically."
                )
            if audio_only:
                name = "%(playlist_index)02d - %(title)s" if is_playlist else "%(title)s"
                output_template = str(Path(folder) / f"{name} - audio.%(ext)s")
                format_selector = "bestaudio/best"
            else:
                if quality == "Best available":
                    format_selector = "bestvideo*+bestaudio/best"
                else:
                    height = int(quality.removesuffix("p"))
                    format_selector = (
                        f"bestvideo[height<={height}]+bestaudio/"
                        f"best[height<={height}]"
                    )
                name = "%(playlist_index)02d - %(title)s" if is_playlist else "%(title)s"
                output_template = str(Path(folder) / f"{name} - %(height)sp.%(ext)s")

            options: dict[str, Any] = {
                "format": format_selector,
                "outtmpl": output_template,
                "noplaylist": not is_playlist,
                "continuedl": True,
                "nooverwrites": True,
                "overwrites": False,
                "ffmpeg_location": self.ffmpeg_path,
                "progress_hooks": [
                    lambda data: self._progress_hook(job_number, data)
                ],
                "quiet": True,
                "no_warnings": True,
            }
            if selected_indices is not None:
                options["playlist_items"] = ",".join(map(str, selected_indices))
            if audio_only and audio_format != "Best available (original)":
                options["postprocessors"] = [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": audio_format.lower(),
                    }
                ]

            with self.yt_dlp.YoutubeDL(options) as downloader:
                result = downloader.download([url])
            if result != 0:
                raise RuntimeError(f"yt-dlp reported download error code {result}.")
            self.events.put(("downloaded", (job_number, result)))
        except Exception as error:
            self.events.put(("error", (job_number, f"Download failed: {error}")))

    def _progress_hook(self, job_number: int, data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "downloading":
            name = Path(data.get("filename", "")).name
            percent = data.get("_percent_str", "").strip()
            speed = data.get("_speed_str", "").strip()
            self.events.put(
                ("progress", (job_number, f"{name}  {percent}  {speed}"))
            )
        elif status == "finished":
            self.events.put(
                (
                    "progress",
                    (
                        job_number,
                        f"Processing: {Path(data.get('filename', '')).name}",
                    ),
                )
            )

    def _find_job(self, number: int) -> DownloadTab | None:
        return next((job for job in self.jobs if job.number == number), None)

    def _process_events(self) -> None:
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "dependencies_ready":
                    self.yt_dlp, self.ffmpeg_path = payload
                    self.dependencies_loading = False
                    for job in self.jobs:
                        job.loading = False
                        job.status = "Ready. yt-dlp and FFmpeg are installed."
                    self.status_var.set(self.active_job.status)
                    self.progress.stop()
                    self._set_controls_state()
                    self._refresh_job_tabs()
                elif event == "dependency_error":
                    self.dependencies_loading = False
                    for job in self.jobs:
                        job.loading = False
                        job.status = "Setup failed. Retry from Load."
                    self.status_var.set(self.active_job.status)
                    self.progress.stop()
                    self._set_controls_state()
                    self._refresh_job_tabs()
                    messagebox.showerror(
                        "Could not set up yt-dlp",
                        "Automatic setup failed. You can retry from the Load button.\n\n"
                        f"{payload}",
                    )
                elif event == "loaded":
                    job_number, url, extract_url, info = payload
                    job = self._find_job(job_number)
                    if job is not None:
                        if job is self.active_job:
                            self._save_active_job()
                        if job.url == url:
                            self._show_loaded_info(job, url, extract_url, info)
                        else:
                            job.loading = False
                            job.status = "URL changed before loading finished."
                            if job is self.active_job:
                                self.status_var.set(job.status)
                                self.progress.stop()
                                self._set_controls_state()
                            self._refresh_job_tabs()
                elif event == "progress":
                    job_number, status = payload
                    job = self._find_job(job_number)
                    if job is not None:
                        job.status = status
                        if job is self.active_job:
                            self.status_var.set(status)
                elif event == "downloaded":
                    job_number, _result = payload
                    job = self._find_job(job_number)
                    if job is not None:
                        job.running = False
                        job.status = "Download finished."
                        if job is self.active_job:
                            self.status_var.set(job.status)
                            self.progress.stop()
                            self._set_controls_state()
                            messagebox.showinfo(
                                "Download complete",
                                f"Tab {job.number} finished. Check the output folder for files.",
                            )
                        self._refresh_job_tabs()
                elif event == "error":
                    job_number, error = payload
                    job = self._find_job(job_number)
                    if job is not None:
                        job.loading = False
                        job.running = False
                        job.status = "An error occurred."
                        if job is self.active_job:
                            self.status_var.set(job.status)
                            self.progress.stop()
                            self._set_controls_state()
                            messagebox.showerror("YT Download", error)
                        self._refresh_job_tabs()
        except queue.Empty:
            pass
        self.after(100, self._process_events)


if __name__ == "__main__":
    app = YTDownloadApp()
    app.mainloop()
