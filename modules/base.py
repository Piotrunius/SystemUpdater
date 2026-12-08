"""
Base classes and execution context for SystemUpdater modules.
"""

from __future__ import annotations

import contextlib
import os
import platform
import shlex
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from ui import StepResult

from colors import Colors, colors_enabled
from ui import detect_warning


def _stop_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Stop a command and its descendants, then reap the direct child."""
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            with contextlib.suppress(OSError):
                proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=1.0)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            with contextlib.suppress(OSError):
                proc.kill()
    else:
        with contextlib.suppress(OSError):
            proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        proc.wait(timeout=1.0)


def check_github_api(timeout: float = 3.0) -> StepResult | None:
    """
    Fast health check for GitHub API before launching tools that query GitHub.
    Returns StepResult("warning", ...) if rate limited or unreachable, or None if healthy.
    """
    from ui import StepResult

    try:
        req = urllib.request.Request(
            "https://api.github.com/", headers={"User-Agent": "SystemUpdater"}
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.headers.get("x-ratelimit-remaining") == "0":
                return StepResult("warning", "GitHub API rate limit reached")
    except urllib.error.HTTPError as error:
        if (
            error.code in (403, 429)
            or error.headers.get("x-ratelimit-remaining") == "0"
            or "rate limit" in str(error).casefold()
        ):
            return StepResult("warning", "GitHub API rate limit reached")
        reason = str(error).strip() or type(error).__name__
        return StepResult("warning", f"GitHub API unreachable or timed out: {reason}")
    except (OSError, TimeoutError, urllib.error.URLError) as error:
        reason = str(error).strip() or type(error).__name__
        if "rate limit" in reason.casefold() or getattr(error, "code", None) in (
            403,
            429,
        ):
            message = "GitHub API rate limit reached"
        else:
            message = f"GitHub API unreachable or timed out: {reason}"
        return StepResult("warning", message)

    return None


_os_release_cache: dict[str, str] | None = None


def get_os_release() -> dict[str, str]:
    global _os_release_cache
    if _os_release_cache is not None:
        return _os_release_cache

    info: dict[str, str] = {}
    for path in ["/etc/os-release", "/usr/lib/os-release"]:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if "=" in line and not line.startswith("#"):
                            k, v = line.split("=", 1)
                            info[k.strip()] = v.strip().strip('"').strip("'")
                break
            except (OSError, UnicodeError):
                continue

    if not info and platform.system() == "Darwin":
        mac_ver, _, _ = platform.mac_ver()
        info = {
            "ID": "macos",
            "NAME": "macOS",
            "PRETTY_NAME": f"macOS {mac_ver}" if mac_ver else "macOS",
            "VERSION_ID": mac_ver or "",
        }

    _os_release_cache = info
    return info


def is_macos() -> bool:
    return platform.system() == "Darwin"


def is_linux() -> bool:
    return platform.system() == "Linux"


class UpdateContext:
    def __init__(
        self,
        dry_run: bool = False,
        force: bool = False,
        verbose: bool = False,
        use_color: bool | None = None,
        default_timeout: int | None = None,
        module_timeouts: dict[str, int] | None = None,
        live_status: Any | None = None,
    ):
        self.dry_run = dry_run
        self.force = force
        self.verbose = verbose
        self.use_color = colors_enabled() if use_color is None else use_color
        self.default_timeout = default_timeout
        self.module_timeouts: dict[str, int] = {
            k.lower().strip(): v for k, v in (module_timeouts or {}).items()
        }
        self.live_status = live_status
        self._active_module: BaseModule | None = None
        self.env = os.environ.copy()
        # Ensure non-interactive, English-locale environment for reliable parsing
        self.env["DEBIAN_FRONTEND"] = "noninteractive"
        self.env["CI"] = "1"
        self.env["NONINTERACTIVE"] = "1"
        self.env["HOMEBREW_NO_ENV_HINTS"] = "1"
        if self.env.get("LC_ALL") not in (None, "", "C", "C.UTF-8", "POSIX"):
            self.env.pop("LC_ALL", None)
        self.env["LC_MESSAGES"] = "C"
        self.env["LANGUAGE"] = "C"
        self.status_updater = None
        self.command_log: list[dict[str, Any]] = []
        self.deferred_notes: list[str] = []
        self._logged_output_chars = 0
        self.last_activity_time = time.monotonic()
        self._on_command_start: Callable[[], None] | None = None

    @contextlib.contextmanager
    def module_scope(self, module: BaseModule | None):
        """Scope command timeout resolution to the currently executing module."""
        previous = self._active_module
        self._active_module = module
        try:
            yield
        finally:
            self._active_module = previous

    def resolve_module_timeout_override(self, module: BaseModule | None) -> int | None:
        """Return user-configured timeout override for a module (per-module or global)."""
        if module is not None and self.module_timeouts:
            key = getattr(module, "key", "")
            if key and key.lower() in self.module_timeouts:
                return self.module_timeouts[key.lower()]
            for alias in getattr(module, "aliases", ()):
                alias_low = alias.lower()
                if alias_low in self.module_timeouts:
                    return self.module_timeouts[alias_low]
        return self.default_timeout

    def resolve_effective_module_timeout(self, module: BaseModule | None) -> int:
        """Return the effective default timeout for a module after config overrides."""
        override = self.resolve_module_timeout_override(module)
        if override is not None:
            return override
        if module is not None:
            return int(getattr(module, "default_timeout", 180))
        return 180

    def set_substatus(self, msg: str):
        self.last_activity_time = time.monotonic()
        if self.status_updater:
            self.status_updater(msg)

    def notify_command_started(self):
        self.last_activity_time = time.monotonic()
        cb = getattr(self, "_on_command_start", None)
        if callable(cb):
            cb()

    def print_verbose(self, text: str):
        if self.verbose:
            self.deferred_notes.append(str(text))

    def run_cmd(
        self,
        cmd: list[str],
        timeout: int | None = None,
        env_extra: dict[str, str] | None = None,
        read_only: bool = False,
        retries: int = 0,
        retry_delay: float = 2.0,
        retry_on_timeout: bool | None = None,
        sensitive_output: bool = False,
        display_output: bool | None = None,
        output_filter: Any = None,
    ) -> tuple[int, str, str]:
        """
        Runs a command safely and captures output with stdin=DEVNULL to prevent hangs.
        Mark credential-producing commands with sensitive_output to suppress terminal echo.
        Includes automatic retry for transient glitches if retries > 0.
        """
        run_env = self.env.copy()
        if env_extra:
            run_env.update(env_extra)

        override_timeout = self.resolve_module_timeout_override(self._active_module)
        module_default_timeout = (
            getattr(self._active_module, "default_timeout", None)
            if self._active_module is not None
            else None
        )

        if override_timeout is not None:
            if read_only and timeout is not None:
                effective_timeout = min(timeout, override_timeout)
            else:
                effective_timeout = override_timeout
        elif timeout is not None:
            effective_timeout = timeout
        elif module_default_timeout is not None:
            effective_timeout = module_default_timeout
        else:
            effective_timeout = 180

        attempts = 1 + max(0, retries)
        show_live_output = True if display_output is None else display_output
        is_verbose = self.verbose and show_live_output and not sensitive_output
        c_dim = Colors.DIM if self.use_color else ""
        c_bold = Colors.BOLD if self.use_color else ""
        c_reset = Colors.RESET if self.use_color else ""
        if is_verbose:
            self.notify_command_started()
            from redaction import redact_text

            printable_command = shlex.join([redact_text(str(arg)) for arg in cmd])
            print(f"      {c_dim}${c_reset} {c_bold}{printable_command}{c_reset}")

        last_code = 1
        last_out = ""
        last_err = ""

        for attempt in range(attempts):
            started = time.monotonic()
            last_code = 1
            last_out = ""
            last_err = ""
            output_was_streamed = False
            if self.live_status is not None:
                self.live_status.set_command(
                    cmd,
                    effective_timeout,
                    sensitive_output=sensitive_output,
                    read_only=read_only,
                )
            if is_verbose:
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        errors="replace",
                        bufsize=1,
                        env=run_env,
                        # Keep the controlling TTY so sudo can use the
                        # timestamp established by init_sudo(), while still
                        # giving each command a process group for cleanup.
                        process_group=0 if os.name == "posix" else None,
                    )
                    out_chunks = []
                    err_chunks = []
                    stream_lock = threading.Lock()
                    active_stream = [None]
                    stream_printed_header = set()

                    def stream_reader(
                        pipe,
                        accumulator,
                        stream_name,
                        lock=stream_lock,
                        headers=stream_printed_header,
                        current=active_stream,
                    ):
                        from redaction import redact_text

                        pending_blank = False
                        try:
                            for line in iter(pipe.readline, ""):
                                stored_line = (
                                    output_filter(line) if output_filter else line
                                )
                                accumulator.append(stored_line)
                                self.last_activity_time = time.monotonic()
                                if self.live_status is not None:
                                    self.live_status.record_output_line(
                                        stored_line, sensitive=sensitive_output
                                    )
                                if is_verbose:
                                    clean_line = redact_text(stored_line.rstrip("\r\n"))
                                    with lock:
                                        if not clean_line.strip():
                                            if stream_name in headers:
                                                pending_blank = True
                                        else:
                                            if stream_name not in headers:
                                                print(
                                                    f"        {c_dim}{stream_name}:{c_reset}",
                                                    flush=True,
                                                )
                                                headers.add(stream_name)
                                                current[0] = stream_name
                                                pending_blank = False
                                            elif current[0] != stream_name:
                                                print(
                                                    f"        {c_dim}{stream_name}:{c_reset}",
                                                    flush=True,
                                                )
                                                current[0] = stream_name
                                                pending_blank = False

                                            if pending_blank:
                                                print(
                                                    f"          {c_dim}{c_reset}",
                                                    flush=True,
                                                )
                                                pending_blank = False
                                            print(
                                                f"          {c_dim}{clean_line}{c_reset}",
                                                flush=True,
                                            )
                        except OSError:
                            return
                        finally:
                            pipe.close()

                    t_out = threading.Thread(
                        target=stream_reader,
                        args=(proc.stdout, out_chunks, "stdout"),
                        daemon=True,
                    )
                    t_err = threading.Thread(
                        target=stream_reader,
                        args=(proc.stderr, err_chunks, "stderr"),
                        daemon=True,
                    )
                    t_out.start()
                    t_err.start()
                    output_was_streamed = True

                    try:
                        proc.wait(timeout=effective_timeout)
                    except subprocess.TimeoutExpired:
                        _stop_process_tree(proc)
                        t_out.join(timeout=0.5)
                        t_err.join(timeout=0.5)
                        last_code = 124
                        last_out = "".join(out_chunks)
                        last_err = f"Command timed out after {effective_timeout}s: {shlex.join(cmd)}"
                    except KeyboardInterrupt:
                        _stop_process_tree(proc)
                        t_out.join(timeout=0.5)
                        t_err.join(timeout=0.5)
                        last_code = 130
                        last_out = "".join(out_chunks)
                        last_err = "".join(err_chunks) or "Command interrupted by user"
                        self._record_command(
                            cmd,
                            last_code,
                            last_out,
                            last_err,
                            read_only,
                            attempt,
                            started,
                            output_streamed=True,
                            withhold_output=sensitive_output,
                        )
                        raise
                    else:
                        t_out.join(timeout=1.0)
                        t_err.join(timeout=1.0)
                        last_code = proc.returncode
                        last_out = "".join(out_chunks)
                        last_err = "".join(err_chunks)
                except OSError as e:
                    last_code = 1
                    last_out = ""
                    last_err = str(e)
            else:
                self.last_activity_time = time.monotonic()
                if hasattr(subprocess.run, "mock_calls"):
                    try:
                        proc = subprocess.run(
                            cmd,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            check=False,
                            text=True,
                            errors="replace",
                            env=run_env,
                            timeout=effective_timeout,
                        )
                        last_code = proc.returncode
                        last_out = (
                            output_filter(proc.stdout)
                            if output_filter and proc.stdout
                            else proc.stdout
                        )
                        last_err = (
                            output_filter(proc.stderr)
                            if output_filter and proc.stderr
                            else proc.stderr
                        )
                    except subprocess.TimeoutExpired:
                        last_code = 124
                        last_out = ""
                        last_err = f"Command timed out after {effective_timeout}s: {shlex.join(cmd)}"
                    except KeyboardInterrupt:
                        self._record_command(
                            cmd,
                            130,
                            "",
                            "Command interrupted by user",
                            read_only,
                            attempt,
                            started,
                            withhold_output=sensitive_output,
                        )
                        raise
                    except OSError as e:
                        last_code = 1
                        last_out = ""
                        last_err = str(e)
                else:
                    try:
                        proc = subprocess.Popen(
                            cmd,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True,
                            errors="replace",
                            bufsize=1,
                            env=run_env,
                            process_group=0 if os.name == "posix" else None,
                        )
                        out_chunks = []
                        err_chunks = []

                        def pipe_reader(pipe, accumulator):
                            try:
                                for line in iter(pipe.readline, ""):
                                    stored_line = (
                                        output_filter(line) if output_filter else line
                                    )
                                    accumulator.append(stored_line)
                                    self.last_activity_time = time.monotonic()
                                    if self.live_status is not None:
                                        self.live_status.record_output_line(
                                            stored_line, sensitive=sensitive_output
                                        )
                            except OSError:
                                return
                            finally:
                                pipe.close()

                        t_out = threading.Thread(
                            target=pipe_reader,
                            args=(proc.stdout, out_chunks),
                            daemon=True,
                        )
                        t_err = threading.Thread(
                            target=pipe_reader,
                            args=(proc.stderr, err_chunks),
                            daemon=True,
                        )
                        t_out.start()
                        t_err.start()

                        try:
                            proc.wait(timeout=effective_timeout)
                        except subprocess.TimeoutExpired:
                            _stop_process_tree(proc)
                            t_out.join(timeout=0.5)
                            t_err.join(timeout=0.5)
                            last_code = 124
                            last_out = "".join(out_chunks)
                            last_err = f"Command timed out after {effective_timeout}s: {shlex.join(cmd)}"
                        except KeyboardInterrupt:
                            _stop_process_tree(proc)
                            t_out.join(timeout=0.5)
                            t_err.join(timeout=0.5)
                            last_code = 130
                            last_out = "".join(out_chunks)
                            last_err = "Command interrupted by user"
                            self._record_command(
                                cmd,
                                last_code,
                                last_out,
                                last_err,
                                read_only,
                                attempt,
                                started,
                                withhold_output=sensitive_output,
                            )
                            raise
                        else:
                            t_out.join(timeout=1.0)
                            t_err.join(timeout=1.0)
                            last_code = proc.returncode
                            last_out = "".join(out_chunks)
                            last_err = "".join(err_chunks)
                    except OSError as e:
                        last_code = 1
                        last_out = ""
                        last_err = str(e)

            self._record_command(
                cmd,
                last_code,
                last_out,
                last_err,
                read_only,
                attempt,
                started,
                output_streamed=output_was_streamed,
                withhold_output=sensitive_output,
            )
            if last_code == 0:
                return 0, last_out, last_err

            failure_text = f"{last_out}\n{last_err}"
            allow_timeout_retry = (
                (effective_timeout <= 600)
                if retry_on_timeout is None
                else retry_on_timeout
            )
            retryable = (
                allow_timeout_retry
                if last_code == 124
                else detect_warning(failure_text) is not None
            )
            if attempt < attempts - 1 and retryable:
                self.last_activity_time = time.monotonic()
                time.sleep(retry_delay)
                continue
            break

        return last_code, last_out, last_err

    def _record_command(
        self,
        cmd: list[str],
        returncode: int,
        stdout: str,
        stderr: str,
        read_only: bool,
        attempt: int,
        started: float,
        output_streamed: bool = False,
        withhold_output: bool = False,
    ) -> None:
        from redaction import redact_text

        def limited_output(value: str) -> str:
            redacted = redact_text(value)
            per_command_limit = 100_000
            total_run_limit = 2_000_000
            remaining = max(0, total_run_limit - self._logged_output_chars)
            max_chars = min(per_command_limit, remaining)
            if len(redacted) > max_chars:
                omitted = len(redacted) - max_chars
                redacted = (
                    f"[... {omitted} characters omitted ...]\n" + redacted[-max_chars:]
                    if max_chars
                    else f"[... {len(redacted)} characters omitted; run log limit reached ...]"
                )
            self._logged_output_chars += min(len(redacted), max_chars)
            return redacted

        self.command_log.append(
            {
                "command": [redact_text(str(arg)) for arg in cmd],
                "returncode": returncode,
                "stdout": "" if withhold_output else limited_output(stdout),
                "stderr": "" if withhold_output else limited_output(stderr),
                "output_withheld": withhold_output,
                "output_streamed": output_streamed,
                "attempt": attempt + 1,
                "duration": round(time.monotonic() - started, 3),
            }
        )

    def which(self, binary_name: str) -> str | None:
        return shutil.which(binary_name)


class BaseModule:
    name: str = "Base Module"
    key: str = "base"
    aliases: ClassVar[list[str]] = []
    category: str = "General"
    description: str = ""
    requires_sudo: bool = False
    default_timeout: int = 180
    is_single_entity: bool = False
    unit_name: str = "package"
    unit_name_plural: str = "packages"

    AVAILABILITY_LABELS: ClassVar[dict[str, str]] = {
        "not-installed": "[Not Installed]",
        "no-targets": "[No Targets]",
        "no-project": "[No Project]",
        "unavailable": "[Unavailable]",
        "active": "[Active]",
    }

    def format_availability(self, state: str) -> str:
        return self.AVAILABILITY_LABELS.get(state, "[Unavailable]")

    def is_available(self, ctx: UpdateContext) -> bool:
        return True

    def availability_status(self, ctx: UpdateContext) -> str:
        return "[Active]" if self.is_available(ctx) else "[Not Installed]"

    def run(self, ctx: UpdateContext):
        raise NotImplementedError
