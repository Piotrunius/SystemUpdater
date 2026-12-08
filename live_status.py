"""
Live runtime status persistence and terminal inspector for `sysupdate --status`.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import shlex
import sys
import tempfile
import threading
import time
from collections import deque
from typing import Any, Self

from colors import Colors, colors_enabled
from config import xdg_directory
from redaction import ANSI_ESCAPE_PATTERN, TERMINAL_CONTROL_PATTERN, redact_text
from ui import classify_spinner_state, format_duration_whole

_OUTPUT_FLUSH_INTERVAL = 0.25
_MAX_RECENT_LINES = 10
_MAX_LINE_CHARS = 240


def get_run_lock_path() -> str:
    """Return the canonical single-instance lock file path for SystemUpdater."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    if runtime_dir and os.path.isabs(runtime_dir) and os.path.isdir(runtime_dir):
        return os.path.join(runtime_dir, "sysupdate.lock")
    state_dir = os.path.join(
        xdg_directory("XDG_STATE_HOME", "~/.local/state"), "sysupdate"
    )
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    return os.path.join(state_dir, "run.lock")


def is_run_lock_held(lock_path: str | None = None) -> bool:
    """Return True when an active SystemUpdater instance currently holds the flock."""
    target = lock_path or get_run_lock_path()
    if not os.path.isfile(target):
        return False
    try:
        with open(target, "a+", encoding="utf-8") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as err:
                return err.errno in (errno.EACCES, errno.EAGAIN)
            else:
                with contextlib.suppress(OSError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                return False
    except OSError:
        return False


def get_live_status_path() -> str:
    """Return the runtime path for the active update session status JSON file."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    if runtime_dir and os.path.isabs(runtime_dir) and os.path.isdir(runtime_dir):
        return os.path.join(runtime_dir, "sysupdate.status.json")
    state_dir = os.path.join(
        xdg_directory("XDG_STATE_HOME", "~/.local/state"), "sysupdate"
    )
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    return os.path.join(state_dir, "status.json")


def _clean_output_line(raw: str) -> str:
    trimmed = raw.rstrip("\r\n")
    segments = trimmed.split("\r") if "\r" in trimmed else [trimmed]
    chosen = ""
    for segment in reversed(segments):
        candidate = ANSI_ESCAPE_PATTERN.sub("", segment)
        candidate = TERMINAL_CONTROL_PATTERN.sub("", candidate).strip()
        if candidate:
            chosen = candidate
            break
    if not chosen:
        return ""
    redacted = redact_text(chosen)
    if len(redacted) > _MAX_LINE_CHARS:
        return redacted[: _MAX_LINE_CHARS - 3].rstrip() + "..."
    return redacted


class LiveStatusWriter:
    """Thread-safe atomic writer for active SystemUpdater execution state."""

    def __init__(self, path: str | None = None):
        self.path = path or get_live_status_path()
        self._lock = threading.Lock()
        self._pid = os.getpid()
        self._run_started_at = time.time()
        self._step_index = 0
        self._step_total = 0
        self._module_key = ""
        self._module_name = ""
        self._module_category = ""
        self._step_started_at = self._run_started_at
        self._last_activity_at = self._run_started_at
        self._module_timeout = 180
        self._command: str | None = None
        self._command_timeout: int | None = None
        self._output_withheld = False
        self._recent_output: deque[str] = deque(maxlen=_MAX_RECENT_LINES)
        self._last_flush_mono = 0.0

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: object,
        _exc: object,
        _tb: object,
    ) -> None:
        self.cleanup()

    def set_phase(
        self,
        phase_name: str,
        category: str = "Initialization",
        timeout: int = 180,
        command: str | None = None,
    ) -> None:
        """Record a pre-module lifecycle phase (e.g. self-update, discovery, sudo prompt)."""
        now = time.time()
        with self._lock:
            self._step_index = 0
            self._step_total = 0
            self._module_key = "init"
            self._module_name = phase_name
            self._module_category = category
            self._step_started_at = now
            self._last_activity_at = now
            self._module_timeout = int(timeout)
            self._command = redact_text(command) if command else None
            self._command_timeout = None
            self._output_withheld = False
            self._recent_output.clear()
            self._flush_locked()

    def start_step(
        self,
        step_index: int,
        step_total: int,
        module: Any,
        module_timeout: int,
    ) -> None:
        now = time.time()
        with self._lock:
            self._step_index = step_index
            self._step_total = step_total
            self._module_key = str(getattr(module, "key", "") or "")
            self._module_name = str(getattr(module, "name", "") or "Update")
            self._module_category = str(getattr(module, "category", "") or "")
            self._step_started_at = now
            self._last_activity_at = now
            self._module_timeout = int(module_timeout)
            self._command = None
            self._command_timeout = None
            self._output_withheld = False
            self._recent_output.clear()
            self._flush_locked()

    def set_command(
        self,
        cmd: list[str],
        timeout: int | None,
        sensitive_output: bool = False,
        read_only: bool = False,
    ) -> None:
        now = time.time()
        formatted = shlex.join([redact_text(str(arg)) for arg in cmd])
        with self._lock:
            self._last_activity_at = now
            if read_only and self._command is not None:
                return
            self._command = formatted
            self._command_timeout = int(timeout) if timeout is not None else None
            self._output_withheld = bool(sensitive_output)
            self._recent_output.clear()
            self._flush_locked()

    def record_output_line(self, line: str, sensitive: bool = False) -> None:
        now_wall = time.time()
        now_mono = time.monotonic()
        with self._lock:
            self._last_activity_at = now_wall
            if sensitive:
                self._output_withheld = True
            else:
                cleaned = _clean_output_line(line)
                if cleaned:
                    self._recent_output.append(cleaned)
            if now_mono - self._last_flush_mono >= _OUTPUT_FLUSH_INTERVAL:
                self._flush_locked()

    def cleanup(self) -> None:
        with self._lock, contextlib.suppress(OSError):
            if os.path.exists(self.path):
                os.unlink(self.path)

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "pid": self._pid,
            "run_started_at": self._run_started_at,
            "step_index": self._step_index,
            "step_total": self._step_total,
            "module_key": self._module_key,
            "module_name": self._module_name,
            "module_category": self._module_category,
            "step_started_at": self._step_started_at,
            "last_activity_at": self._last_activity_at,
            "module_timeout": self._module_timeout,
            "command": self._command,
            "command_timeout": self._command_timeout,
            "output_withheld": self._output_withheld,
            "recent_output": [] if self._output_withheld else list(self._recent_output),
        }

    def _flush_locked(self) -> None:
        parent_dir = os.path.dirname(self.path)
        if parent_dir:
            os.makedirs(parent_dir, mode=0o700, exist_ok=True)
        payload = json.dumps(self._snapshot_locked(), ensure_ascii=False)
        fd, tmp_path = tempfile.mkstemp(
            prefix=".sysupdate-status-", suffix=".tmp", dir=parent_dir or "."
        )
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
            os.replace(tmp_path, self.path)
            self._last_flush_mono = time.monotonic()
        except OSError:
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)


def _is_pid_alive(pid: Any) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_live_status(
    path: str | None = None,
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """Read and validate the active update session status, or return None."""
    target = path or get_live_status_path()
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not _is_pid_alive(data.get("pid")):
        return None
    if (path is None or lock_path is not None) and not is_run_lock_held(lock_path):
        return None
    return data


def format_timeout_label(seconds: int) -> str:
    """Format a timeout duration cleanly (e.g. '30m', '1m 30s', '45s')."""
    total = max(1, int(seconds))
    if total < 60:
        return f"{total}s"
    minutes, rem = divmod(total, 60)
    if rem == 0:
        return f"{minutes}m"
    return f"{minutes}m {rem:02d}s"


def _status_marker(state: str, use_color: bool) -> str:
    if not use_color:
        return "[:]"
    if state == "active":
        inner = Colors.BOLD_CYAN
    elif state == "working":
        inner = Colors.DIM_CYAN
    else:
        inner = Colors.GRAY
    return (
        f"{Colors.DIM}[{Colors.RESET}{inner}:{Colors.RESET}{Colors.DIM}]{Colors.RESET}"
    )


def _clip_line(text: str, max_len: int) -> str:
    if max_len <= 4 or len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def print_live_status(
    status: dict[str, Any] | None,
    use_color: bool | None = None,
    terminal_width: int | None = None,
) -> None:
    """Render the active update status report or inactive notice."""
    if status is None:
        print("No active update run.")
        return

    color = (
        (sys.stdout.isatty() and colors_enabled()) if use_color is None else use_color
    )
    if terminal_width is None:
        try:
            width = min(os.get_terminal_size().columns, 80)
        except OSError:
            width = 80
    else:
        width = min(terminal_width, 80)

    def c(code: str) -> str:
        return code if color else ""

    now = time.time()
    run_started = float(status.get("run_started_at") or now)
    step_started = float(status.get("step_started_at") or now)
    last_activity = float(status.get("last_activity_at") or step_started)

    run_elapsed = max(0.0, now - run_started)
    step_elapsed = max(0.0, now - step_started)
    silence = max(0.0, now - last_activity)

    module_timeout = status.get("module_timeout")
    command_timeout = status.get("command_timeout")
    effective_timeout = (
        int(command_timeout)
        if isinstance(command_timeout, int) and not isinstance(command_timeout, bool)
        else (
            int(module_timeout)
            if isinstance(module_timeout, int) and not isinstance(module_timeout, bool)
            else 180
        )
    )

    state = classify_spinner_state(silence, effective_timeout)
    marker = _status_marker(state, color)

    run_dur_str = format_duration_whole(run_elapsed, minimum=1)
    step_elapsed_whole = max(1, int(step_elapsed + 0.5))
    step_dur_str = format_duration_whole(step_elapsed_whole, minimum=1)

    header_prefix = f"── System Updater ─ Live Status ─ {run_dur_str} "
    header_dashes = "─" * max(0, width - len(header_prefix))
    print()
    print(
        f"{c(Colors.BOLD)}{c(Colors.CYAN)}{header_prefix}{header_dashes}{c(Colors.RESET)}"
    )

    module_name = str(status.get("module_name") or "System")
    print(
        f"  {marker} {module_name}: {state} {c(Colors.GRAY)}({step_dur_str}){c(Colors.RESET)}"
    )

    step_index = int(status.get("step_index") or 0)
    step_total = int(status.get("step_total") or 0)
    module_key = str(status.get("module_key") or "")
    module_category = str(status.get("module_category") or "")
    if step_total > 0:
        cat_suffix = f" ({module_category})" if module_category else ""
        print(
            f"      {c(Colors.DIM)}Step:{c(Colors.RESET)}    {step_index}/{step_total}{cat_suffix}"
        )
    elif module_category:
        print(f"      {c(Colors.DIM)}Phase:{c(Colors.RESET)}   {module_category}")

    if module_key != "init":
        timeout_str = format_timeout_label(effective_timeout)
        remaining = max(0, effective_timeout - step_elapsed_whole)
        remaining_str = format_duration_whole(remaining, minimum=0)
        print(
            f"      {c(Colors.DIM)}Timeout:{c(Colors.RESET)} {timeout_str} ({remaining_str} remaining)"
        )

    command = status.get("command")
    if isinstance(command, str) and command.strip():
        cmd_clipped = _clip_line(command.strip(), max(20, width - 17))
        print(
            f"      {c(Colors.DIM)}Command:{c(Colors.RESET)} $ {c(Colors.BOLD)}{cmd_clipped}{c(Colors.RESET)}"
        )

    output_withheld = bool(status.get("output_withheld"))
    raw_lines = status.get("recent_output")
    recent_lines = (
        [str(line) for line in raw_lines if str(line).strip()]
        if isinstance(raw_lines, list)
        else []
    )

    if output_withheld or recent_lines:
        print()
        out_prefix = "── Recent Output "
        out_dashes = "─" * max(0, width - len(out_prefix))
        print(f"{c(Colors.BOLD_CYAN)}{out_prefix}{out_dashes}{c(Colors.RESET)}")
        if output_withheld:
            print(f"    {c(Colors.DIM)}(output withheld){c(Colors.RESET)}")
        else:
            max_out_len = max(20, width - 4)
            for line in recent_lines:
                print(
                    f"    {c(Colors.DIM)}{_clip_line(line, max_out_len)}{c(Colors.RESET)}"
                )

    print(f"{c(Colors.CYAN)}" + "─" * width + f"{c(Colors.RESET)}")
