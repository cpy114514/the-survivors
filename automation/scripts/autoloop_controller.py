import json
import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

APP_TITLE = "Unity AI Loop Controller"
DEFAULT_CONFIG_PATH = Path.home() / ".unity_ai_loop_controller.json"
POLL_MS = 400
LOG_TAIL_BYTES = 16000


@dataclass
class AppConfig:
    work_root: str = r"D:\AIGameDeveloper\TheSurvivors_work"
    python_exe: str = "python"
    loop_script: str = r"D:\AIGameDeveloper\TheSurvivors_work\automation\scripts\autoloop.py"
    task_file: str = r"D:\AIGameDeveloper\TheSurvivors_work\automation\tasks\next-task.txt"
    state_log_file: str = r"D:\AIGameDeveloper\TheSurvivors_work\automation\state\last-run.txt"
    test_summary_file: str = r"D:\AIGameDeveloper\TheSurvivors_work\reports\latest-test-summary.txt"
    mode: str = "manual"  # manual / interval / continuous
    interval_minutes: int = 60
    auto_restart_on_failure: bool = True
    stop_after_failures: int = 3
    launch_hidden: bool = False


class Controller:
    def __init__(self, config: AppConfig, event_queue: queue.Queue):
        self.config = config
        self.event_queue = event_queue
        self._lock = threading.Lock()
        self._running = False
        self._paused = False
        self._thread: Optional[threading.Thread] = None
        self._current_process: Optional[subprocess.Popen] = None
        self._last_exit_code: Optional[int] = None
        self._failure_count = 0
        self._next_run_at: Optional[float] = None
        self._mode = config.mode
        self._interval_minutes = config.interval_minutes
        self._pending_run_now = False

    def status_snapshot(self):
        with self._lock:
            return {
                "running": self._running,
                "paused": self._paused,
                "mode": self._mode,
                "interval_minutes": self._interval_minutes,
                "last_exit_code": self._last_exit_code,
                "failure_count": self._failure_count,
                "next_run_at": self._next_run_at,
                "process_alive": self._current_process is not None and self._current_process.poll() is None,
            }

    def apply_runtime_settings(self, mode: str, interval_minutes: int):
        with self._lock:
            self._mode = mode
            self._interval_minutes = max(1, int(interval_minutes))
            now = time.time()
            if self._mode == "interval":
                self._next_run_at = now + self._interval_minutes * 60
            elif self._mode == "continuous":
                self._next_run_at = now
            else:
                self._next_run_at = None
        self.event_queue.put(("info", f"Applied settings: mode={mode}, interval={interval_minutes} minute(s)."))

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._paused = False
            self._thread = threading.Thread(target=self._main_loop, daemon=True)
            self._thread.start()
        self.event_queue.put(("info", "Controller started."))

    def stop(self):
        proc = None
        with self._lock:
            self._running = False
            self._paused = False
            proc = self._current_process
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                self.event_queue.put(("warn", "Active run terminated."))
            except Exception as exc:
                self.event_queue.put(("error", f"Failed to terminate active run: {exc}"))
        self.event_queue.put(("info", "Controller stopped."))

    def pause(self):
        with self._lock:
            self._paused = True
        self.event_queue.put(("info", "Controller paused."))

    def resume(self):
        with self._lock:
            self._paused = False
            if self._mode == "continuous":
                self._next_run_at = time.time()
            elif self._mode == "interval" and self._next_run_at is None:
                self._next_run_at = time.time() + self._interval_minutes * 60
        self.event_queue.put(("info", "Controller resumed."))

    def run_now(self):
        with self._lock:
            self._pending_run_now = True
            self._next_run_at = time.time()
        self.event_queue.put(("info", "Manual run requested."))

    def kill_active_run(self):
        with self._lock:
            proc = self._current_process
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                self.event_queue.put(("warn", "Killed active run."))
            except Exception as exc:
                self.event_queue.put(("error", f"Could not kill active run: {exc}"))
        else:
            self.event_queue.put(("info", "No active run to kill."))

    def _main_loop(self):
        while True:
            with self._lock:
                if not self._running:
                    break
                paused = self._paused
                mode = self._mode
                next_run_at = self._next_run_at
                pending_run_now = self._pending_run_now
                active = self._current_process is not None and self._current_process.poll() is None

            if paused:
                time.sleep(0.3)
                continue

            if active:
                time.sleep(0.3)
                continue

            now = time.time()
            should_run = False

            if pending_run_now:
                should_run = True
            elif mode == "continuous":
                should_run = True
            elif mode == "interval" and next_run_at is not None and now >= next_run_at:
                should_run = True
            elif mode == "manual":
                should_run = False

            if should_run:
                self._launch_once()
                continue

            time.sleep(0.3)

    def _launch_once(self):
        with self._lock:
            self._pending_run_now = False

        cfg = self.config
        work_root = Path(cfg.work_root)
        loop_script = Path(cfg.loop_script)

        if not work_root.exists():
            self.event_queue.put(("error", f"Work root not found: {work_root}"))
            time.sleep(1)
            return
        if not loop_script.exists():
            self.event_queue.put(("error", f"Loop script not found: {loop_script}"))
            time.sleep(1)
            return

        cmd = [cfg.python_exe, str(loop_script)]
        self.event_queue.put(("info", f"Starting run: {' '.join(cmd)}"))

        creationflags = 0
        startupinfo = None
        if os.name == "nt" and cfg.launch_hidden:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = subprocess.CREATE_NO_WINDOW

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(work_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
            with self._lock:
                self._current_process = proc
        except Exception as exc:
            self.event_queue.put(("error", f"Failed to start run: {exc}"))
            return

        output_lines = []
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                output_lines.append(line)
                self.event_queue.put(("proc", line))
            proc.wait()
        finally:
            exit_code = proc.returncode
            with self._lock:
                self._current_process = None
                self._last_exit_code = exit_code

        if exit_code == 0:
            with self._lock:
                self._failure_count = 0
                if self._mode == "interval":
                    self._next_run_at = time.time() + self._interval_minutes * 60
                elif self._mode == "manual":
                    self._next_run_at = None
                elif self._mode == "continuous":
                    self._next_run_at = time.time()
            self.event_queue.put(("success", f"Run finished successfully (exit {exit_code})."))
        else:
            with self._lock:
                self._failure_count += 1
                failure_count = self._failure_count
                if self._mode == "interval":
                    self._next_run_at = time.time() + self._interval_minutes * 60
                elif self._mode == "continuous":
                    self._next_run_at = time.time() + 10
            self.event_queue.put(("error", f"Run finished with exit code {exit_code}."))
            if failure_count >= self.config.stop_after_failures:
                self.event_queue.put(("error", f"Reached {failure_count} failures. Controller stopped."))
                self.stop()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1180x760")
        self.minsize(1020, 680)

        self.event_queue: queue.Queue = queue.Queue()
        self.config_obj = self.load_config()
        self.controller = Controller(self.config_obj, self.event_queue)

        self.work_root_var = tk.StringVar(value=self.config_obj.work_root)
        self.python_exe_var = tk.StringVar(value=self.config_obj.python_exe)
        self.loop_script_var = tk.StringVar(value=self.config_obj.loop_script)
        self.task_file_var = tk.StringVar(value=self.config_obj.task_file)
        self.state_log_var = tk.StringVar(value=self.config_obj.state_log_file)
        self.summary_file_var = tk.StringVar(value=self.config_obj.test_summary_file)
        self.mode_var = tk.StringVar(value=self.config_obj.mode)
        self.interval_var = tk.IntVar(value=self.config_obj.interval_minutes)
        self.hidden_var = tk.BooleanVar(value=self.config_obj.launch_hidden)

        self.status_var = tk.StringVar(value="Idle")
        self.next_run_var = tk.StringVar(value="-")
        self.failures_var = tk.StringVar(value="0")
        self.exit_var = tk.StringVar(value="-")

        self._build_ui()
        self.after(POLL_MS, self._poll)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_config(self) -> AppConfig:
        if DEFAULT_CONFIG_PATH.exists():
            try:
                raw = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
                return AppConfig(**raw)
            except Exception:
                pass
        return AppConfig()

    def save_config(self):
        cfg = AppConfig(
            work_root=self.work_root_var.get().strip(),
            python_exe=self.python_exe_var.get().strip(),
            loop_script=self.loop_script_var.get().strip(),
            task_file=self.task_file_var.get().strip(),
            state_log_file=self.state_log_var.get().strip(),
            test_summary_file=self.summary_file_var.get().strip(),
            mode=self.mode_var.get().strip(),
            interval_minutes=max(1, int(self.interval_var.get())),
            launch_hidden=bool(self.hidden_var.get()),
        )
        self.config_obj = cfg
        self.controller.config = cfg
        DEFAULT_CONFIG_PATH.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
        self.controller.apply_runtime_settings(cfg.mode, cfg.interval_minutes)
        self._append_log("[info] Settings saved.")

    def _build_ui(self):
        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)

        top = ttk.Frame(root)
        top.pack(fill="x")

        left = ttk.LabelFrame(top, text="Paths", padding=10)
        left.pack(side="left", fill="both", expand=True)

        self._path_row(left, 0, "Work root", self.work_root_var, folder=True)
        self._path_row(left, 1, "Python exe", self.python_exe_var, file=True)
        self._path_row(left, 2, "Loop script", self.loop_script_var, file=True)
        self._path_row(left, 3, "Task file", self.task_file_var, file=True)
        self._path_row(left, 4, "State log", self.state_log_var, file=True)
        self._path_row(left, 5, "Test summary", self.summary_file_var, file=True)

        right = ttk.LabelFrame(top, text="Controls", padding=10)
        right.pack(side="left", fill="y", padx=(12, 0))

        ttk.Label(right, text="Mode").grid(row=0, column=0, sticky="w")
        mode_box = ttk.Combobox(right, textvariable=self.mode_var, values=["manual", "interval", "continuous"], state="readonly", width=16)
        mode_box.grid(row=0, column=1, sticky="ew", pady=(0, 8))

        ttk.Label(right, text="Interval (minutes)").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(right, from_=1, to=1440, textvariable=self.interval_var, width=10).grid(row=1, column=1, sticky="w", pady=(0, 8))

        ttk.Checkbutton(right, text="Launch hidden", variable=self.hidden_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))

        btns = ttk.Frame(right)
        btns.grid(row=3, column=0, columnspan=2, sticky="ew")
        ttk.Button(btns, text="Save settings", command=self.save_config).pack(fill="x", pady=2)
        ttk.Button(btns, text="Start", command=self.start_controller).pack(fill="x", pady=2)
        ttk.Button(btns, text="Pause", command=self.controller.pause).pack(fill="x", pady=2)
        ttk.Button(btns, text="Resume", command=self.controller.resume).pack(fill="x", pady=2)
        ttk.Button(btns, text="Run once now", command=self.controller.run_now).pack(fill="x", pady=2)
        ttk.Button(btns, text="Kill active run", command=self.controller.kill_active_run).pack(fill="x", pady=2)
        ttk.Button(btns, text="Stop", command=self.controller.stop).pack(fill="x", pady=2)

        status_frame = ttk.LabelFrame(root, text="Status", padding=10)
        status_frame.pack(fill="x", pady=(12, 0))

        self._status_pair(status_frame, 0, 0, "State", self.status_var)
        self._status_pair(status_frame, 0, 2, "Next run", self.next_run_var)
        self._status_pair(status_frame, 0, 4, "Failures", self.failures_var)
        self._status_pair(status_frame, 0, 6, "Last exit", self.exit_var)

        middle = ttk.Panedwindow(root, orient="horizontal")
        middle.pack(fill="both", expand=True, pady=(12, 0))

        task_frame = ttk.LabelFrame(middle, text="Current task", padding=8)
        log_frame = ttk.LabelFrame(middle, text="Controller log", padding=8)
        middle.add(task_frame, weight=1)
        middle.add(log_frame, weight=2)

        self.task_text = ScrolledText(task_frame, wrap="word", height=18)
        self.task_text.pack(fill="both", expand=True)
        self._load_task_file_into_editor()

        task_btns = ttk.Frame(task_frame)
        task_btns.pack(fill="x", pady=(8, 0))
        ttk.Button(task_btns, text="Reload task", command=self._load_task_file_into_editor).pack(side="left", padx=4)
        ttk.Button(task_btns, text="Save task", command=self._save_task_file_from_editor).pack(side="left", padx=4)
        ttk.Button(task_btns, text="Open task file", command=lambda: self._open_path(self.task_file_var.get())).pack(side="left", padx=4)

        self.log_text = ScrolledText(log_frame, wrap="word", height=24)
        self.log_text.pack(fill="both", expand=True)

        bottom = ttk.Frame(root)
        bottom.pack(fill="both", expand=False, pady=(12, 0))

        summary_frame = ttk.LabelFrame(bottom, text="Latest test summary", padding=8)
        summary_frame.pack(side="left", fill="both", expand=True)
        state_frame = ttk.LabelFrame(bottom, text="Latest autoloop state log", padding=8)
        state_frame.pack(side="left", fill="both", expand=True, padx=(12, 0))

        self.summary_text = ScrolledText(summary_frame, wrap="word", height=10)
        self.summary_text.pack(fill="both", expand=True)
        self.state_text = ScrolledText(state_frame, wrap="word", height=10)
        self.state_text.pack(fill="both", expand=True)

        self._refresh_file_views()

    def _path_row(self, parent, row, label, var, folder=False, file=False):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        entry = ttk.Entry(parent, textvariable=var, width=90)
        entry.grid(row=row, column=1, sticky="ew", padx=(8, 8), pady=4)
        if folder:
            ttk.Button(parent, text="Browse", command=lambda: self._browse_folder(var)).grid(row=row, column=2, pady=4)
        elif file:
            ttk.Button(parent, text="Browse", command=lambda: self._browse_file(var)).grid(row=row, column=2, pady=4)
        parent.grid_columnconfigure(1, weight=1)

    def _status_pair(self, parent, row, col, label, var):
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=2)
        ttk.Label(parent, textvariable=var).grid(row=row, column=col + 1, sticky="w", padx=(0, 18), pady=2)

    def _browse_folder(self, var):
        path = filedialog.askdirectory(initialdir=var.get() or os.getcwd())
        if path:
            var.set(path)

    def _browse_file(self, var):
        path = filedialog.askopenfilename(initialdir=str(Path(var.get()).parent) if var.get() else os.getcwd())
        if path:
            var.set(path)

    def _open_path(self, path_str):
        if not path_str:
            return
        path = Path(path_str)
        if path.exists():
            os.startfile(str(path))
        else:
            messagebox.showwarning(APP_TITLE, f"Path not found:\n{path}")

    def _load_task_file_into_editor(self):
        path = Path(self.task_file_var.get())
        text = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
        self.task_text.delete("1.0", tk.END)
        self.task_text.insert("1.0", text)

    def _save_task_file_from_editor(self):
        path = Path(self.task_file_var.get())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.task_text.get("1.0", tk.END), encoding="utf-8")
        self._append_log(f"[info] Saved task file: {path}")

    def _append_log(self, text: str):
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)

    def _tail_text(self, path_str: str) -> str:
        path = Path(path_str)
        if not path.exists():
            return ""
        try:
            with path.open("rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - LOG_TAIL_BYTES))
                data = f.read().decode("utf-8", errors="replace")
            return data
        except Exception as exc:
            return f"Failed to read {path}: {exc}"

    def _refresh_file_views(self):
        summary = self._tail_text(self.summary_file_var.get())
        state = self._tail_text(self.state_log_var.get())

        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert("1.0", summary)
        self.state_text.delete("1.0", tk.END)
        self.state_text.insert("1.0", state)

    def start_controller(self):
        self.save_config()
        self.controller.start()

    def _poll(self):
        while True:
            try:
                level, msg = self.event_queue.get_nowait()
            except queue.Empty:
                break
            prefix = {
                "info": "[info] ",
                "warn": "[warn] ",
                "error": "[error] ",
                "success": "[ok] ",
                "proc": "[proc] ",
            }.get(level, "")
            self._append_log(prefix + msg)

        snap = self.controller.status_snapshot()
        if snap["running"]:
            if snap["paused"]:
                self.status_var.set("Paused")
            elif snap["process_alive"]:
                self.status_var.set("Running")
            else:
                self.status_var.set("Waiting")
        else:
            self.status_var.set("Stopped")

        if snap["next_run_at"]:
            self.next_run_var.set(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(snap["next_run_at"])))
        else:
            self.next_run_var.set("-")
        self.failures_var.set(str(snap["failure_count"]))
        self.exit_var.set("-" if snap["last_exit_code"] is None else str(snap["last_exit_code"]))

        self._refresh_file_views()
        self.after(POLL_MS, self._poll)

    def on_close(self):
        if self.controller.status_snapshot()["running"]:
            if not messagebox.askyesno(APP_TITLE, "Controller is still running. Stop it and close?"):
                return
            self.controller.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
