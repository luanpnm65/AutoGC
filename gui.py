"""Simple Windows desktop launcher and control panel for AutoGC."""
from __future__ import annotations

from pathlib import Path
import queue
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import emulator

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent

# Battle cast slots offered in custom cast mode, in battle order. Hero skill
# numbers follow the battle log names; the home-grid Hero slot is shown too
# (skill1 is Hero slot 4, skill9 is Hero slot 12).
CAST_GUI_SLOTS = (
    ("archer1", "Archer 1"),
    ("archer2", "Archer 2"),
    *((f"skill{idx}", f"Skill {idx} · ô {idx + 3}") for idx in range(1, 10)),
)


class AutoGCGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AutoGC · Grow Castle Assistant")
        self.root.geometry("1000x760")
        self.root.minsize(850, 650)
        self.root.configure(bg="#0b1120")
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.instances: dict[str, str] = {}
        self.bot_process: subprocess.Popen | None = None
        self.conf_path: Path | None = None
        self.adb_path: Path | None = None

        self.mode = tk.StringVar(value="wave")
        self.instance_choice = tk.StringVar()
        self.player_path = tk.StringVar()
        self.seconds = tk.StringVar(value="0")
        self.tap_enabled = tk.BooleanVar(value=False)
        self.captcha_enabled = tk.BooleanVar(value=True)
        self.ads_enabled = tk.BooleanVar(value=True)
        self.humanize_enabled = tk.BooleanVar(value=True)
        self.upgrade = tk.StringVar(value="Không nâng cấp")
        self.upgrade_gems = tk.StringVar(value="50")
        self.hero_slot = tk.StringVar(value="3")
        self.cast_mode = tk.StringVar(value="auto")
        self.cast_slot_vars = {}
        self._cast_controls = []

        self._style()
        self._build()
        self.root.after(120, self._drain_events)
        self.root.after(350, self.refresh_instances)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#0b1120")
        style.configure("Card.TFrame", background="#111b2e")
        style.configure("TLabel", background="#0b1120", foreground="#e5edf8", font=("Segoe UI", 10))
        style.configure("Muted.TLabel", foreground="#92a4bd", font=("Segoe UI", 9))
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"), foreground="#f4f7fb")
        style.configure("Section.TLabel", background="#111b2e", font=("Segoe UI", 12, "bold"), foreground="#f4f7fb")
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(12, 8), background="#233550", foreground="#eff6ff")
        style.map("TButton", background=[("active", "#31496b"), ("disabled", "#283244")])
        style.configure("Accent.TButton", background="#4f8cff", foreground="white")
        style.map("Accent.TButton", background=[("active", "#6aa0ff")])
        style.configure("Stop.TButton", background="#9a3847", foreground="white")
        style.map("Stop.TButton", background=[("active", "#bb4556")])
        style.configure("TCheckbutton", background="#111b2e", foreground="#dbe6f5", font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", "#111b2e")])
        style.configure("TCombobox", padding=6)
        style.configure("TEntry", padding=6)

    def _build(self):
        shell = ttk.Frame(self.root)
        shell.pack(fill="both", expand=True, padx=24, pady=18)
        top = ttk.Frame(shell)
        top.pack(fill="x", pady=(0, 16))
        title_area = ttk.Frame(top)
        title_area.pack(side="left", fill="x", expand=True)
        ttk.Label(title_area, text="AutoGC", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_area, text="Bảng điều khiển Grow Castle · BlueStacks 5", style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        self.status = tk.Label(top, text="●  Sẵn sàng", bg="#0b1120", fg="#64dca1", font=("Segoe UI", 10, "bold"))
        self.status.pack(side="right", padx=6)

        tap_bar = ttk.Frame(shell, style="Card.TFrame", padding=(12, 8))
        tap_bar.pack(fill="x", pady=(0, 12))
        ttk.Checkbutton(tap_bar, text="Gửi thao tác chạm thật (--tap)", variable=self.tap_enabled).pack(anchor="w")
        ttk.Label(tap_bar, text="Mặc định chỉ xem trước. Muốn bấm vào game: tích ô trên rồi nhấn CHẠY AUTOGC.", style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(4, 0))

        body = ttk.Frame(shell)
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body)
        sidebar.pack(side="left", fill="y", padx=(0, 14))
        settings_canvas = tk.Canvas(sidebar, width=390, bg="#0b1120", highlightthickness=0)
        settings_scroll = ttk.Scrollbar(sidebar, orient="vertical", command=settings_canvas.yview)
        settings_canvas.configure(yscrollcommand=settings_scroll.set)
        settings_scroll.pack(side="right", fill="y")
        settings_canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(settings_canvas)
        settings_window = settings_canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind("<Configure>", lambda event: settings_canvas.configure(scrollregion=settings_canvas.bbox("all")))
        settings_canvas.bind("<Configure>", lambda event: settings_canvas.itemconfigure(settings_window, width=event.width))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        emu_card = self._card(left, "GIẢ LẬP")
        emu_card.pack(fill="x", pady=(0, 12))
        ttk.Label(emu_card, text="Instance BlueStacks", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        row = ttk.Frame(emu_card, style="Card.TFrame")
        row.pack(fill="x")
        self.instance_box = ttk.Combobox(row, textvariable=self.instance_choice, width=28)
        self.instance_box.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="↻", width=3, command=self.refresh_instances).pack(side="left", padx=(6, 0))
        self.instance_hint = ttk.Label(emu_card, text="Đang tìm BlueStacks...", style="Muted.TLabel", wraplength=310)
        self.instance_hint.pack(anchor="w", pady=(6, 10))
        ttk.Label(emu_card, text="Đường dẫn HD-Player.exe (nếu cần)", style="Muted.TLabel").pack(anchor="w", pady=(0, 5))
        path_row = ttk.Frame(emu_card, style="Card.TFrame")
        path_row.pack(fill="x", pady=(0, 10))
        ttk.Entry(path_row, textvariable=self.player_path, width=28).pack(side="left", fill="x", expand=True)
        ttk.Button(path_row, text="Chọn", command=self._browse_player).pack(side="left", padx=(6, 0))
        ttk.Button(emu_card, text="MỞ BLUESTACKS", style="Accent.TButton", command=self.open_bluestacks).pack(fill="x", pady=(0, 10))

        run_card = self._card(left, "CẤU HÌNH AUTO")
        run_card.pack(fill="x", pady=(0, 12))
        ttk.Label(run_card, text="Chế độ chơi", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        ttk.Combobox(run_card, textvariable=self.mode, state="readonly", values=("wave", "replay", "skip", "skip10", "skip20", "skip30")).pack(fill="x")
        ttk.Label(run_card, text="Giới hạn thời gian (giây, 0 = không giới hạn)", style="Muted.TLabel", wraplength=310).pack(anchor="w", pady=(12, 5))
        ttk.Entry(run_card, textvariable=self.seconds).pack(fill="x")
        ttk.Label(run_card, text="Nâng cấp tự động", style="Muted.TLabel").pack(anchor="w", pady=(12, 5))
        ttk.Combobox(run_card, textvariable=self.upgrade, state="readonly", values=("Không nâng cấp", "Hero", "Tháp")).pack(fill="x")
        upgrade_row = ttk.Frame(run_card, style="Card.TFrame")
        upgrade_row.pack(fill="x", pady=(7, 0))
        ttk.Label(upgrade_row, text="Ngưỡng kim cương", style="Muted.TLabel").pack(side="left")
        ttk.Entry(upgrade_row, textvariable=self.upgrade_gems, width=7).pack(side="right")
        hero_row = ttk.Frame(run_card, style="Card.TFrame")
        hero_row.pack(fill="x", pady=(7, 10))
        ttk.Label(hero_row, text="Ô Hero (1–12)", style="Muted.TLabel").pack(side="left")
        ttk.Combobox(hero_row, textvariable=self.hero_slot, state="readonly", values=tuple(str(n) for n in range(1, 13)), width=5).pack(side="right")

        cast_card = self._card(left, "CAST SKILL TÙY CHỈNH")
        cast_card.pack(fill="x", pady=(0, 12))
        ttk.Label(cast_card, text="Chế độ cast skill", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        ttk.Radiobutton(cast_card, text="Tự động (như cũ)", variable=self.cast_mode, value="auto", command=self._sync_cast_controls).pack(anchor="w")
        ttk.Radiobutton(cast_card, text="Tùy chỉnh theo ô", variable=self.cast_mode, value="custom", command=self._sync_cast_controls).pack(anchor="w", pady=(3, 6))
        ttk.Label(cast_card, text="Tùy chỉnh: chỉ cast các ô đã chọn, tối đa số lần mỗi trận (nhập ∞ = không giới hạn). Smith khi máu < 50% vẫn như cũ. Nếu chọn Skill 9 (ô Hero 12) thì ô này cast cả ở trận thường.", style="Muted.TLabel", wraplength=310).pack(anchor="w", pady=(0, 8))
        cast_grid = ttk.Frame(cast_card, style="Card.TFrame")
        cast_grid.pack(fill="x", pady=(0, 8))
        for position, (token, label) in enumerate(CAST_GUI_SLOTS):
            enabled = tk.BooleanVar(value=False)
            count = tk.StringVar(value="∞")
            self.cast_slot_vars[token] = (enabled, count)
            cell = ttk.Frame(cast_grid, style="Card.TFrame")
            cell.grid(row=position // 2, column=position % 2, sticky="w", padx=(0, 8), pady=2)
            check = ttk.Checkbutton(cell, text=label, variable=enabled)
            check.pack(side="left")
            entry = ttk.Entry(cell, textvariable=count, width=5)
            entry.pack(side="left", padx=(4, 0))
            self._cast_controls.extend((check, entry))
        cast_buttons = ttk.Frame(cast_card, style="Card.TFrame")
        cast_buttons.pack(fill="x", pady=(0, 10))
        select_all = ttk.Button(cast_buttons, text="Chọn tất cả ∞", command=self._select_all_cast_slots)
        select_all.pack(side="left")
        clear = ttk.Button(cast_buttons, text="Bỏ chọn hết", command=self._clear_cast_slots)
        clear.pack(side="left", padx=(6, 0))
        self._cast_controls.extend((select_all, clear))
        self._sync_cast_controls()

        option_card = self._card(left, "TÙY CHỌN")
        option_card.pack(fill="x")
        ttk.Checkbutton(option_card, text="Bật tự giải CAPTCHA", variable=self.captcha_enabled).pack(anchor="w", pady=(10, 4))
        ttk.Checkbutton(option_card, text="Tự xem quảng cáo nhận vàng", variable=self.ads_enabled).pack(anchor="w", pady=4)
        ttk.Checkbutton(option_card, text="Humanize thao tác", variable=self.humanize_enabled).pack(anchor="w", pady=4)
        warning = tk.Label(option_card, text="Mặc định chỉ xem trước. Bật chạm thật sẽ điều khiển game.", bg="#111b2e", fg="#f5c36a", font=("Segoe UI", 8), wraplength=300, justify="left")
        warning.pack(anchor="w", pady=(0, 10))

        logs_card = self._card(right, "NHẬT KÝ HOẠT ĐỘNG")
        logs_card.pack(fill="both", expand=True)
        log_header = ttk.Frame(logs_card, style="Card.TFrame")
        log_header.pack(fill="x", pady=(8, 7))
        ttk.Label(log_header, text="Thông tin từ AutoGC sẽ xuất hiện ở đây", style="Muted.TLabel").pack(side="left")
        ttk.Button(log_header, text="Xóa", command=self._clear_log).pack(side="right")
        logbox = ttk.Frame(logs_card, style="Card.TFrame")
        logbox.pack(fill="both", expand=True, pady=(0, 10))
        self.log = tk.Text(logbox, bg="#080e19", fg="#c7d5e8", insertbackground="#ffffff", relief="flat", wrap="word", font=("Consolas", 9), padx=12, pady=10, state="disabled")
        scroll = ttk.Scrollbar(logbox, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=(12, 0))
        self.start_button = ttk.Button(buttons, text="▶  CHẠY AUTOGC", style="Accent.TButton", command=self.start_bot)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="■  DỪNG", style="Stop.TButton", command=self.stop_bot, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        ttk.Label(buttons, text="Dừng tool không đóng BlueStacks.", style="Muted.TLabel").pack(side="right")
        ttk.Label(shell, text="AutoGC · chạy trên Windows với BlueStacks 5 · Dữ liệu nhật ký không gửi ra ngoài", style="Muted.TLabel").pack(anchor="w", pady=(12, 0))

    def _card(self, parent, heading):
        frame = ttk.Frame(parent, style="Card.TFrame", padding=(14, 12))
        ttk.Label(frame, text=heading, style="Section.TLabel").pack(anchor="w")
        return frame

    def _sync_cast_controls(self):
        state = "normal" if self.cast_mode.get() == "custom" else "disabled"
        for widget in self._cast_controls:
            widget.configure(state=state)

    def _select_all_cast_slots(self):
        for enabled, count in self.cast_slot_vars.values():
            enabled.set(True)
            count.set("∞")

    def _clear_cast_slots(self):
        for enabled, _count in self.cast_slot_vars.values():
            enabled.set(False)

    def refresh_instances(self):
        self.status.configure(text="●  Đang dò giả lập...", fg="#f5c36a")
        threading.Thread(target=self._discover_worker, daemon=True).start()

    def _discover_worker(self):
        try:
            conf = emulator.find_bluestacks_conf()
            adb = emulator.find_bluestacks_adb(conf_path=conf)
            windows = emulator.list_bluestacks_windows()
            keys = [window.instance_key for window in windows if window.instance_key]
            instances = emulator.parse_bluestacks_conf(conf, running_keys=keys) if conf else []
            status_by_key = {window.instance_key: window for window in windows if window.instance_key}
            rows = []
            for inst in instances:
                window = status_by_key.get(inst.key)
                label = f"{inst.display_name}  ·  {inst.key}"
                label += "  ·  đang mở" if window else "  ·  đã tắt"
                rows.append((label, inst.key, inst.adb_port, inst.adb_enabled))
            if not rows:
                for idx, window in enumerate(windows):
                    key = window.instance_key or str(idx)
                    rows.append((f"{window.title or 'BlueStacks'}  ·  {key}  ·  đang mở", key, None, False))
            self.events.put(("instances", (conf, adb, rows, None)))
        except Exception as exc:
            self.events.put(("instances", (None, None, [], str(exc))))

    def _drain_events(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "instances":
                    self._apply_instances(payload)
                elif event == "log":
                    self._append_log(str(payload))
                elif event == "bot_exit":
                    self._bot_finished(payload)
        except queue.Empty:
            pass
        self.root.after(120, self._drain_events)

    def _apply_instances(self, payload):
        conf, adb, rows, error = payload
        self.conf_path, self.adb_path = conf, adb
        previous = self.instance_choice.get()
        self.instances = {label: key for label, key, _, _ in rows}
        labels = list(self.instances)
        self.instance_box.configure(values=labels)
        if previous in labels:
            self.instance_choice.set(previous)
        elif labels:
            self.instance_choice.set(labels[0])
        if error and not rows:
            self.instance_hint.configure(text=f"Không dò được tự động: {error}\nBạn có thể chọn HD-Player.exe ở trên.")
            self.status.configure(text="●  Chưa tìm thấy BlueStacks", fg="#f5c36a")
        elif rows:
            running = sum("đang mở" in row[0] for row in rows)
            self.instance_hint.configure(text=f"{len(rows)} instance · {running} đang mở" + (f"\nConfig: {conf}" if conf else ""))
            self.status.configure(text="●  Sẵn sàng", fg="#64dca1")
            self._append_log(f"Đã nhận diện {len(rows)} instance BlueStacks.")
        else:
            self.instance_hint.configure(text="Không tìm thấy instance. Hãy kiểm tra BlueStacks đã cài đặt hoặc chọn file HD-Player.exe.")
            self.status.configure(text="●  Chưa có instance", fg="#f5c36a")

    def _browse_player(self):
        path = filedialog.askopenfilename(title="Chọn BlueStacks HD-Player.exe", filetypes=(("HD-Player.exe", "HD-Player.exe"), ("Executable", "*.exe")))
        if path:
            self.player_path.set(path)

    def _selected_key(self):
        choice = self.instance_choice.get().strip()
        return self.instances.get(choice, choice)

    def _resolve_player(self):
        raw = self.player_path.get().strip()
        player = None
        if raw:
            player = Path(raw).expanduser()
            if player.is_dir():
                player /= "HD-Player.exe"
            if not player.is_file():
                raise FileNotFoundError(f"Không tìm thấy HD-Player.exe tại: {player}")
        else:
            for candidate in (
                (self.adb_path.parent / "HD-Player.exe") if self.adb_path else None,
                (self.conf_path.parent / "HD-Player.exe") if self.conf_path else None,
                (self.conf_path.parent.parent / "HD-Player.exe") if self.conf_path else None,
            ):
                if candidate and candidate.is_file():
                    player = candidate
                    break
            if player is None:
                adb = emulator.find_bluestacks_adb(conf_path=self.conf_path)
                candidate = adb.parent / "HD-Player.exe"
                if candidate.is_file():
                    player = candidate
        if player is None:
            raise FileNotFoundError("Không tìm thấy HD-Player.exe. Hãy dùng nút Chọn để duyệt tới file này.")

        if self.adb_path is None:
            for name in ("HD-Adb.exe", "adb.exe"):
                candidate = player.parent / name
                if candidate.is_file():
                    self.adb_path = candidate
                    break
        if self.conf_path is None and self.adb_path is not None:
            self.conf_path = emulator.find_bluestacks_conf(adb_path=self.adb_path)
        return player

    def open_bluestacks(self):
        try:
            player = self._resolve_player()
            key = self._selected_key()
            command = [str(player)]
            if key:
                command.extend(("--instance", key))
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(command, cwd=str(player.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags)
            self.status.configure(text="●  Đang mở BlueStacks", fg="#64dca1")
            self._append_log(f"Đã gửi lệnh mở BlueStacks: {' '.join(command)}")
        except Exception as exc:
            messagebox.showerror("Không mở được BlueStacks", str(exc), parent=self.root)
            self._append_log(f"LỖI mở BlueStacks: {exc}")

    def _build_autoplay_command(self):
        seconds_text = self.seconds.get().strip()
        try:
            seconds = float(seconds_text)
            gems = int(self.upgrade_gems.get().strip())
        except ValueError as exc:
            raise ValueError("Thời gian và ngưỡng kim cương phải là số hợp lệ.") from exc
        if seconds < 0 or gems < 1:
            raise ValueError("Thời gian phải >= 0 và ngưỡng kim cương phải >= 1.")
        key = self._selected_key()
        if not key:
            raise ValueError("Chưa có instance BlueStacks. Hãy làm mới danh sách hoặc nhập mã instance.")
        if getattr(sys, "frozen", False):
            worker = ROOT / "AutoGC-worker.exe"
            if not worker.is_file():
                raise FileNotFoundError("Thiếu AutoGC-worker.exe. Hãy giải nén toàn bộ thư mục AutoGC.")
            command = [str(worker)]
        else:
            command = [sys.executable, "-u", str(ROOT / "autoplay.py")]
        command += ["--instance", key, "--mode", self.mode.get(), "--seconds", str(seconds)]
        if self.tap_enabled.get():
            command.append("--tap")
        command.append("--auto-captcha" if self.captcha_enabled.get() else "--no-auto-captcha")
        command.append("--ads" if self.ads_enabled.get() else "--no-ads")
        command.append("--humanize" if self.humanize_enabled.get() else "--no-humanize")
        if self.upgrade.get() == "Hero":
            command += ["--upgrade-hero", str(gems), "--hero-slot", self.hero_slot.get()]
        elif self.upgrade.get() == "Tháp":
            command += ["--upgrade-tower", str(gems)]
        cast_mode = self.cast_mode.get() if getattr(self, "cast_mode", None) else "auto"
        if cast_mode not in ("auto", "custom"):
            raise ValueError("Chế độ cast skill phải là Tự động hoặc Tùy chỉnh.")
        if cast_mode == "custom":
            parts = []
            for token, (enabled, count) in (getattr(self, "cast_slot_vars", None) or {}).items():
                if not enabled.get():
                    continue
                text = str(count.get()).strip().lower()
                if text in ("∞", "inf", "infinity", "unlimited", "*"):
                    parts.append(f"{token}=inf")
                    continue
                try:
                    limit = int(text)
                except ValueError:
                    raise ValueError(f"Số lần cast cho {token} phải là số >= 1 hoặc ∞ (hiện nhập: {count.get()!r}).") from None
                if limit < 1:
                    raise ValueError(f"Số lần cast cho {token} phải là số >= 1 hoặc ∞.")
                parts.append(f"{token}={limit}")
            if not parts:
                raise ValueError("Chế độ cast tùy chỉnh: hãy chọn ít nhất 1 ô skill để cast.")
            command += ["--cast-mode", "custom", "--cast-plan", ",".join(parts)]
        if self.adb_path:
            command += ["--adb", str(self.adb_path)]
        if self.conf_path:
            command += ["--conf", str(self.conf_path)]
        return command

    def start_bot(self):
        if self.bot_process and self.bot_process.poll() is None:
            return
        try:
            command = self._build_autoplay_command()
        except Exception as exc:
            messagebox.showerror("Kiểm tra cấu hình", str(exc), parent=self.root)
            return
        mode = "CHẠM THẬT" if self.tap_enabled.get() else "XEM TRƯỚC (không bấm)"
        if self.tap_enabled.get() and not messagebox.askyesno("Xác nhận điều khiển game", "AutoGC sẽ gửi thao tác chạm thật vào game. Bạn đã mở Grow Castle và muốn tiếp tục?", parent=self.root):
            return
        self._append_log(f"Khởi chạy ({mode}): {' '.join(command)}")
        try:
            self.bot_process = subprocess.Popen(command, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            messagebox.showerror("Không khởi chạy được AutoGC", str(exc), parent=self.root)
            return
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status.configure(text="●  AutoGC đang chạy", fg="#64dca1")
        threading.Thread(target=self._read_bot_output, args=(self.bot_process,), daemon=True).start()

    def _read_bot_output(self, process):
        if process.stdout:
            for line in process.stdout:
                self.events.put(("log", line.rstrip()))
        code = process.wait()
        self.events.put(("bot_exit", code))

    def stop_bot(self):
        process = self.bot_process
        if process and process.poll() is None:
            process.terminate()
            self._append_log("Đã gửi yêu cầu dừng AutoGC.")

    def _bot_finished(self, code):
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.status.configure(text="●  AutoGC đã dừng", fg="#92a4bd")
        self._append_log(f"AutoGC kết thúc (mã thoát {code}).")
        self.bot_process = None

    def _append_log(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _close(self):
        if self.bot_process and self.bot_process.poll() is None:
            if not messagebox.askyesno("Thoát giao diện", "AutoGC vẫn đang chạy. Dừng AutoGC và đóng giao diện?", parent=self.root):
                return
            self.bot_process.terminate()
        self.root.destroy()


def main():
    if sys.platform != "win32":
        print("Giao diện AutoGC và điều khiển BlueStacks được thiết kế để chạy trên Windows.", file=sys.stderr)
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AutoGC.Desktop")
    root = tk.Tk()
    AutoGCGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
