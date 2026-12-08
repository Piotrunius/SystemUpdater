#!/usr/bin/env python3
"""
SystemUpdater - Unified, resilient, and standardized system update engine.
Crafted for Nobara Linux with modular architecture and flicker-free TUI.
"""

import argparse
import contextlib
import difflib
import fcntl
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
SELF_UPDATE_REPOSITORY = "https://github.com/Piotrunius/SystemUpdater.git"
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import sudo
from cli_spec import CATEGORY_ALIASES, CLI_CATEGORIES
from colors import colors_enabled
from completions import (
    generate_bash_completion,
    generate_fish_completion,
    generate_zsh_completion,
    install_completions,
)
from config import DEFAULT_CONFIG_PATH, get_config
from history_store import (
    HistoryStore,
    classify_run_status,
    print_history,
    print_run_log,
)
from live_status import (
    LiveStatusWriter,
    format_timeout_label,
    get_run_lock_path,
    print_live_status,
    read_live_status,
)
from modules import get_all_modules
from modules.base import BaseModule, UpdateContext
from notifications import send_notification
from reboot import get_reboot_trigger_details
from redaction import redact_text
from ui import UI, StepResult, format_duration_whole, suppress_terminal_echo


def git_output(*args, timeout=3):
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=SCRIPT_DIR,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def get_version():
    """Use the nearest release tag and exact source commit as the version."""
    if is_homebrew_install():
        try:
            with open(
                os.path.join(SCRIPT_DIR, "VERSION"), encoding="utf-8"
            ) as version_file:
                return version_file.read().strip() or "unknown"
        except OSError:
            return "unknown"

    commit = git_output("rev-parse", "--short=12", "HEAD")
    if not commit:
        return "unknown"
    description = git_output("describe", "--tags", "--long", "--always")
    if description:
        parts = description.rsplit("-", 2)
        if len(parts) == 3 and parts[1].isdigit():
            return (
                f"{parts[0]}+{commit}"
                if parts[1] == "0"
                else f"{parts[0]}+{parts[1]}.g{commit}"
            )
    return commit


def is_homebrew_install():
    """Detect a Homebrew-managed installation created by its formula."""
    return os.path.isfile(os.path.join(SCRIPT_DIR, ".homebrew-install"))


def latest_homebrew_version():
    """Read the current formula version directly from the Homebrew tap repository."""
    url = "https://raw.githubusercontent.com/Piotrunius/homebrew-tap/main/Formula/systemupdater.rb"
    request = urllib.request.Request(url, headers={"User-Agent": "SystemUpdater"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            formula = response.read().decode("utf-8")
        match = re.search(r'(?m)^\s*version\s+["\']([^"\']+)["\']\s*$', formula)
        return match.group(1) if match else None
    except (OSError, TimeoutError, urllib.error.URLError, UnicodeDecodeError):
        return None


def latest_remote_commit():
    """Return the upstream branch commit, if the repository has a configured upstream."""
    upstream = git_output(
        "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"
    )
    if not upstream or "/" not in upstream:
        return None
    remote, branch = upstream.split("/", 1)
    result = git_output("ls-remote", remote, f"refs/heads/{branch}", timeout=8)
    if result:
        return result.split()[0][:12]
    return None


def latest_upstream_version():
    """Read the latest release version from GitHub releases or the Homebrew formula."""
    url = "https://api.github.com/repos/Piotrunius/SystemUpdater/releases/latest"
    request = urllib.request.Request(url, headers={"User-Agent": "SystemUpdater"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
            tag = data.get("tag_name")
            if tag:
                return tag.lstrip("v").strip()
    except (
        OSError,
        TimeoutError,
        urllib.error.URLError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ):
        return latest_homebrew_version()
    return latest_homebrew_version()


def parse_semver(v: str | None) -> tuple[int, int, int]:
    if not v:
        return (0, 0, 0)
    clean = str(v).lstrip("v").strip()
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", clean)
    if match:
        major, minor, patch = match.groups()
        return (int(major), int(minor), int(patch))
    return (0, 0, 0)


class VersionAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if is_homebrew_install():
            current = get_version()
        else:
            tag = git_output("describe", "--tags", "--abbrev=0")
            current = tag.lstrip("v").strip() if tag else get_version()

        latest = (
            latest_homebrew_version()
            if is_homebrew_install()
            else latest_upstream_version()
        )
        ui = UI(use_color=sys.stdout.isatty() and colors_enabled())
        ui.print_header("System Updater")
        ui.print_category("Version")
        ui.print_result(
            "Installed version",
            StepResult("unchanged", current),
            show_duration=False,
        )
        if latest:
            ui.print_result(
                "Latest version",
                StepResult("unchanged", latest),
                show_duration=False,
            )
            is_up_to_date = parse_semver(current) >= parse_semver(latest)
            status_text = "up to date" if is_up_to_date else "update available"
            ui.print_result(
                "Status",
                StepResult("unchanged", status_text),
                show_duration=False,
            )
        else:
            ui.print_result(
                "Latest version",
                StepResult("unchanged", "check unavailable"),
                show_duration=False,
            )
        parser.exit()


def self_update():
    """Fast-forward a clean checkout and restart using the updated source."""
    started = time.monotonic()

    if is_homebrew_install():
        return None

    def result(status, message, details=None):
        return status, message, max(0.1, time.monotonic() - started), details or []

    updated_version = os.environ.pop("SYSUPDATE_UPDATED_VERSION", None)
    if updated_version:
        duration = float(os.environ.pop("SYSUPDATE_UPDATE_DURATION", "0.1"))
        old_version = os.environ.pop("SYSUPDATE_OLD_VERSION", None)
        details = (
            [f"{old_version} -> {updated_version}"]
            if old_version and old_version != updated_version
            else [updated_version]
        )
        return "ok", "updated", duration, details
    if not git_output("rev-parse", "--is-inside-work-tree"):
        return result("skipped", "not a Git checkout")
    if git_output("status", "--porcelain", timeout=5):
        return result(
            "warning",
            "Update skipped because local changes were detected.",
        )
    upstream = git_output(
        "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"
    )
    remote_names = (git_output("remote", timeout=5) or "").splitlines()
    current_branch = git_output("symbolic-ref", "--quiet", "--short", "HEAD")

    if upstream and "/" in upstream:
        remote, branch = upstream.split("/", 1)
        update_ref = upstream
        fetch_refspec = f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}"
    elif "origin" in remote_names:
        remote = "origin"
        default_branch = git_output(
            "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"
        )
        if default_branch:
            branch = default_branch.removeprefix("origin/")
        else:
            remote_head = git_output("ls-remote", "--symref", remote, "HEAD", timeout=8)
            branch = next(
                (
                    line.split("refs/heads/", 1)[1].split("\t", 1)[0]
                    for line in (remote_head or "").splitlines()
                    if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD")
                ),
                current_branch or "main",
            )
        update_ref = f"refs/remotes/{remote}/{branch}"
        fetch_refspec = f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}"
    else:
        remote = SELF_UPDATE_REPOSITORY
        branch = current_branch or "main"
        update_ref = "FETCH_HEAD"
        fetch_refspec = branch

    try:
        fetched = subprocess.run(
            ["git", "fetch", "--quiet", remote, fetch_refspec],
            cwd=SCRIPT_DIR,
            check=False,
            capture_output=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return result(
            "warning",
            "update skipped",
            ["The upstream could not be reached to check for updates."],
        )
    if fetched.returncode != 0:
        return result(
            "warning",
            "update skipped",
            ["The upstream could not be reached to check for updates."],
        )
    behind = git_output("rev-list", "--count", f"HEAD..{update_ref}")
    if not behind or behind == "0":
        return result("unchanged", "up to date")
    old_version = get_version()
    try:
        merged = subprocess.run(
            ["git", "merge", "--ff-only", "--quiet", update_ref],
            cwd=SCRIPT_DIR,
            check=False,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return result("warning", "update skipped", ["The fast-forward update failed."])
    if merged.returncode != 0:
        return result(
            "warning",
            "update skipped",
            ["The local branch cannot be updated with a fast-forward."],
        )
    os.environ["SYSUPDATE_OLD_VERSION"] = old_version
    os.environ["SYSUPDATE_UPDATED_VERSION"] = get_version()
    os.environ["SYSUPDATE_UPDATE_DURATION"] = str(max(0.1, time.monotonic() - started))
    os.execv(
        sys.executable,
        [sys.executable, os.path.join(SCRIPT_DIR, "main.py"), *sys.argv[1:]],
    )


def edit_config(config_path: str):
    expanded = os.path.abspath(os.path.expanduser(config_path))
    os.makedirs(os.path.dirname(expanded), exist_ok=True)
    if not os.path.exists(expanded):
        example_path = os.path.join(SCRIPT_DIR, "config.example.toml")
        if os.path.exists(example_path):
            shutil.copy(example_path, expanded)
        else:
            with open(expanded, "w") as f:
                f.write("# SystemUpdater configuration\n")

    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        for candidate in ["micro", "nano", "vim", "vi"]:
            if shutil.which(candidate):
                editor = candidate
                break
    if not editor:
        editor = "nano"

    try:
        editor_command = shlex.split(editor)
    except ValueError as error:
        print(f"Error: Invalid editor command: {error}", file=sys.stderr)
        sys.exit(2)
    if not editor_command:
        print("Error: Editor command is empty.", file=sys.stderr)
        sys.exit(2)

    try:
        result = subprocess.run([*editor_command, expanded], check=False)
    except OSError as error:
        print(f"Error: Could not start editor: {error}", file=sys.stderr)
        sys.exit(1)
    if result.returncode != 0:
        sys.exit(result.returncode)
    sys.exit(0)


class HelpFormatter(argparse.RawDescriptionHelpFormatter):
    def __init__(self, *args, **kwargs):
        kwargs["max_help_position"] = 34
        terminal_width = shutil.get_terminal_size(fallback=(100, 24)).columns
        kwargs["width"] = max(terminal_width, 100)
        super().__init__(*args, **kwargs)


def parse_args():
    prog_name = "sysupdate"
    if sys.argv and sys.argv[0]:
        base = os.path.basename(sys.argv[0])
        if not base.endswith(".py"):
            prog_name = base

    parser = argparse.ArgumentParser(
        prog=prog_name,
        formatter_class=HelpFormatter,
        epilog=f"""
Examples:
  {prog_name}                 Run complete system update
  {prog_name} --only dnf,brew Update only DNF and Homebrew packages
  {prog_name} --category dev  Update all development environment tools
  {prog_name} --no-sudo       Run only unprivileged updates without sudo
  {prog_name} --skip docker   Run everything except Docker containers
  {prog_name} --edit-config   Open configuration file in $EDITOR
  {prog_name} --list          List all supported modules and system availability
  {prog_name} --status        Inspect the currently running update session
  {prog_name} --history       List recent update runs
  {prog_name} --show-log ID   Show a saved update run
  {prog_name} --reboot        Reboot system after update if required by kernel or firmware
""",
    )

    parser.add_argument(
        "--version",
        action=VersionAction,
        nargs=0,
        help="Show installed and latest available version",
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Force execution (bypass snapshot cooldown and pre-flight skips)",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Suppress live step progress, show only final summary and errors",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Stream update command output live; keep internal probes quiet",
    )
    parser.add_argument(
        "--notify",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Send a desktop notification on completion",
    )
    parser.add_argument(
        "--generate-completion",
        nargs="?",
        const="auto",
        choices=["auto", "bash", "zsh", "fish"],
        metavar="SHELL",
        help="Install shell completions (auto-detects shells or bash/zsh/fish)",
    )
    parser.add_argument(
        "--only",
        type=str,
        help="Comma-separated module keys or aliases to run (e.g. 'dnf,brew')",
    )
    parser.add_argument(
        "--skip",
        type=str,
        help="Comma-separated module keys to skip",
    )
    parser.add_argument(
        "-c",
        "--category",
        type=str,
        help="Comma-separated categories to run (e.g. 'system', 'dev', 'gaming')",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry only modules that failed or were interrupted in the last run",
    )
    parser.add_argument(
        "--no-sudo",
        action="store_true",
        help="Skip all modules requiring administrator (sudo) privileges",
    )
    parser.add_argument(
        "--no-snapshot",
        action="store_true",
        help="Skip protective system snapshot",
    )
    parser.add_argument(
        "--self-update",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable automatic Git self-update",
    )
    parser.add_argument(
        "--skip-on-battery",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Skip update run when running on battery power",
    )
    parser.add_argument(
        "--check-network",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Verify network connectivity before running updates",
    )
    parser.add_argument(
        "--config",
        type=str,
        metavar="PATH",
        help="Path to custom configuration TOML file",
    )
    parser.add_argument(
        "--edit-config",
        action="store_true",
        help="Open configuration file in $EDITOR",
    )
    parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="List all registered modules and check their availability",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Inspect the currently running update session",
    )
    parser.add_argument(
        "-r",
        "--reboot",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Reboot system after updates if required (e.g. kernel, firmware)",
    )
    history_group = parser.add_mutually_exclusive_group()
    history_group.add_argument(
        "--history",
        nargs="?",
        const=10,
        type=int,
        metavar="COUNT",
        help="List recent update runs (default: 10, maximum: 30)",
    )
    history_group.add_argument(
        "--show-log",
        metavar="RUN_ID",
        help="Show saved command output for a run listed by --history",
    )
    history_group.add_argument(
        "--last",
        action="store_true",
        help="Show saved command output for the most recent update run",
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="Do not record this run or its command logs in history",
    )

    return parser.parse_args()


def handle_sigterm(signum, frame):
    raise KeyboardInterrupt


def is_on_battery() -> bool:
    """Return True when the host is clearly running on battery power."""
    sys_name = platform.system()
    if sys_name == "Linux":
        ps_dir = "/sys/class/power_supply"
        if not os.path.isdir(ps_dir):
            return False
        saw_mains = False
        mains_online = False
        saw_discharging = False
        try:
            for entry in os.listdir(ps_dir):
                base = os.path.join(ps_dir, entry)
                type_path = os.path.join(base, "type")
                if not os.path.isfile(type_path):
                    continue
                with open(type_path, encoding="utf-8") as tf:
                    ps_type = tf.read().strip().lower()
                if ps_type == "mains":
                    saw_mains = True
                    online_path = os.path.join(base, "online")
                    if os.path.isfile(online_path):
                        with open(online_path, encoding="utf-8") as of:
                            if of.read().strip() == "1":
                                mains_online = True
                elif ps_type == "battery":
                    status_path = os.path.join(base, "status")
                    if os.path.isfile(status_path):
                        with open(status_path, encoding="utf-8") as sf:
                            if sf.read().strip().lower() == "discharging":
                                saw_discharging = True
        except OSError:
            return False
        if saw_mains:
            return not mains_online
        return saw_discharging

    if sys_name == "Darwin":
        pmset = shutil.which("pmset")
        if not pmset:
            return False
        try:
            res = subprocess.run(
                [pmset, "-g", "batt"],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            return "Battery Power" in (res.stdout or "")
        except (OSError, subprocess.SubprocessError):
            return False

    return False


def is_network_available(timeout: float = 3.0) -> bool:
    """Return True when at least one external HTTPS endpoint accepts a TCP connection."""
    for host in ("1.1.1.1", "8.8.8.8", "github.com"):
        try:
            with socket.create_connection((host, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


@contextlib.contextmanager
def acquire_run_lock():
    """Acquire a non-blocking single-instance lock for update runs."""
    lock_path = get_run_lock_path()

    with open(lock_path, "a+", encoding="utf-8") as fd:
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                "Error: Another SystemUpdater run is already in progress. Run 'sysupdate --status' to inspect it.",
                file=sys.stderr,
            )
            sys.exit(1)
        fd.seek(0)
        fd.truncate()
        fd.write(f"{os.getpid()}\n")
        fd.flush()
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)


def _validate_filter_tokens(
    tokens: list[str],
    valid_set: set[str],
    flag_name: str,
) -> tuple[list[str], list[str]]:
    known: list[str] = []
    unknown: list[str] = []
    for token in tokens:
        if not token:
            continue
        if token in valid_set:
            known.append(token)
        else:
            unknown.append(token)
            matches = difflib.get_close_matches(
                token, sorted(valid_set), n=1, cutoff=0.6
            )
            hint = f" (did you mean '{matches[0]}'?)" if matches else ""
            print(
                f"Warning: Unknown value '{token}' in {flag_name}{hint}.",
                file=sys.stderr,
            )
    return known, unknown


def _format_history_modules(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "name": item["name"],
            "key": item.get("key", ""),
            "category": getattr(item.get("module"), "category", "")
            or item.get("category", ""),
            "status": item["result"].status,
            "message": redact_text(item["result"].message),
            "duration": round(item["result"].duration, 2),
            "details": [redact_text(str(detail)) for detail in item["result"].details],
            "warnings": [
                redact_text(str(warning)) for warning in item["result"].warnings
            ],
            "error_output": redact_text(item["result"].error_output),
            "reboot_required": bool(getattr(item["result"], "reboot_required", False)),
            "commands": item.get("commands", []),
        }
        for item in results
    ]


def main():
    signal.signal(signal.SIGTERM, handle_sigterm)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, handle_sigterm)

    args = parse_args()
    cfg = get_config(config_path=args.config)

    if args.generate_completion:
        all_mods = get_all_modules(cfg)
        target = args.generate_completion.lower().strip()

        # If user explicitly specified a shell and output is piped/redirected, emit raw script
        if target in ("bash", "zsh", "fish") and not sys.stdout.isatty():
            if target == "bash":
                print(generate_bash_completion(all_mods))
            elif target == "zsh":
                print(generate_zsh_completion(all_mods))
            elif target == "fish":
                print(generate_fish_completion(all_mods))
            sys.exit(0)

        # Interactive or auto mode: install directly to detected shell locations
        installed = install_completions(all_mods, target_shell=target)
        if installed:
            print("Installed shell completions:")
            for label, path in installed:
                print(f"  • {label}: {path}")
            print("\nReload your shell or start a new terminal session to activate.")
        else:
            print("No supported shells detected for completion installation.")
        sys.exit(0)

    history_store = HistoryStore()
    if args.history is not None:
        if args.history < 1 or args.history > 30:
            print("Error: --history count must be between 1 and 30.", file=sys.stderr)
            sys.exit(2)
        print_history(history_store.list_runs(30), limit=args.history)
        sys.exit(0)
    if args.show_log:
        run_data = history_store.load(args.show_log)
        if run_data is None:
            print(
                f"Error: No saved update run found for ID {args.show_log!r}.",
                file=sys.stderr,
            )
            sys.exit(1)
        previous_runs = history_store.list_runs(30)
        matching_index = next(
            (
                index
                for index, item in enumerate(previous_runs)
                if item.get("id") == args.show_log
            ),
            None,
        )
        if matching_index is not None:
            run_data = dict(run_data)
            run_data["status"] = classify_run_status(
                run_data, previous_runs[matching_index + 1 :]
            )
        print_run_log(run_data)
        sys.exit(0)
    if args.last:
        previous_runs = history_store.list_runs(30)
        if not previous_runs:
            print("No saved update runs found.", file=sys.stderr)
            sys.exit(1)
        latest = previous_runs[0]
        latest_id = str(latest.get("id", ""))
        loaded = history_store.load(latest_id) if latest_id else None
        run_data = dict(loaded if loaded is not None else latest)
        run_data["status"] = classify_run_status(run_data, previous_runs[1:])
        print_run_log(run_data)
        sys.exit(0)

    quiet_mode = args.quiet if args.quiet is not None else cfg.quiet
    verbose_mode = args.verbose if args.verbose is not None else cfg.verbose
    if args.verbose is True and args.quiet is None:
        quiet_mode = False
    if args.quiet is True and args.verbose is None:
        verbose_mode = False

    no_sudo_mode = args.no_sudo or cfg.no_sudo
    no_snapshot_mode = args.no_snapshot or cfg.no_snapshot
    no_history_mode = args.no_history or cfg.no_history
    reboot_requested_mode = args.reboot if args.reboot is not None else cfg.reboot
    notify_mode = args.notify if args.notify is not None else cfg.notifications_enabled
    self_update_mode = (
        args.self_update if args.self_update is not None else cfg.self_update
    )
    skip_on_battery_mode = (
        args.skip_on_battery
        if args.skip_on_battery is not None
        else cfg.skip_on_battery
    )
    check_network_mode = (
        args.check_network if args.check_network is not None else cfg.check_network
    )

    if args.edit_config:
        edit_config(args.config or DEFAULT_CONFIG_PATH)

    if args.status:
        print_live_status(read_live_status())
        sys.exit(0)

    use_color = sys.stdout.isatty() and colors_enabled()
    ctx = UpdateContext(
        force=args.force,
        verbose=False,
        use_color=use_color,
        default_timeout=cfg.command_timeout,
        module_timeouts=cfg.module_timeouts,
    )
    all_modules: list[BaseModule] = get_all_modules(cfg)
    known_module_ids = {
        ident.lower()
        for m in all_modules
        for ident in (m.key, *getattr(m, "aliases", []))
        if ident
    }
    for timeout_key in cfg.module_timeouts:
        if timeout_key not in known_module_ids:
            matches = difflib.get_close_matches(
                timeout_key, sorted(known_module_ids), n=1, cutoff=0.6
            )
            hint = f" (did you mean '{matches[0]}'?)" if matches else ""
            warn_msg = f"Unknown module '{timeout_key}' in [timeouts]{hint}"
            if warn_msg not in cfg.warnings:
                cfg.warnings.append(warn_msg)

    # List modules mode
    if args.list:
        if cfg.load_error:
            print(
                f"Warning: Could not load configuration from {cfg.config_path}; "
                f"using defaults. {cfg.load_error}",
                file=sys.stderr,
            )
        for cfg_warn in cfg.warnings:
            print(f"Warning: {cfg_warn}", file=sys.stderr)
        print(f"{'Key':<14} {'Name':<24} {'Status':<16} {'Timeout':<9} {'Description'}")
        print("─" * 80)
        for m in all_modules:
            status = m.availability_status(ctx)
            timeout_lbl = format_timeout_label(ctx.resolve_effective_module_timeout(m))
            print(
                f"{m.key:<14} {m.name:<24} {status:<16} {timeout_lbl:<9} {m.description}"
            )
        sys.exit(0)

    if skip_on_battery_mode and not args.force and is_on_battery():
        print("Skipping update run because the system is running on battery power.")
        sys.exit(0)

    if check_network_mode and not args.force and not is_network_available():
        print(
            "Error: Network connectivity check failed; aborting update run.",
            file=sys.stderr,
        )
        sys.exit(1)

    with acquire_run_lock(), LiveStatusWriter() as live_status:
        self_update_result = None
        if self_update_mode and not is_homebrew_install():
            live_status.set_phase(
                "Checking updates", category="Self-Update", command="git fetch"
            )
            self_update_result = self_update()

        live_status.set_phase("Scanning modules", category="Initialization")

        # Filter modules
        known_category_tokens = {
            *(c.lower() for c in CLI_CATEGORIES),
            *(a.lower() for a in CATEGORY_ALIASES),
            *(
                getattr(m, "category", "").lower()
                for m in all_modules
                if getattr(m, "category", "")
            ),
        }

        if args.retry_failed:
            recent = history_store.list_runs(1)
            if not recent:
                print("No previous update runs found in history.")
                sys.exit(0)
            failed_keys = [
                str(mod.get("key") or mod.get("name") or "").strip().lower()
                for mod in (recent[0].get("modules") or [])
                if mod.get("status") in ("error", "interrupted", "cancelled")
            ]
            failed_keys = [k for k in failed_keys if k]
            if not failed_keys:
                print("No failed or interrupted modules in the last run.")
                sys.exit(0)
            selected_keys: list[str] | None = failed_keys
            selected_categories: list[str] | None = None
        elif args.only:
            raw_only = [k.strip().lower() for k in args.only.split(",") if k.strip()]
            known_only, unknown_only = _validate_filter_tokens(
                raw_only, known_module_ids, "--only"
            )
            if raw_only and not known_only and unknown_only:
                print(
                    "Error: No valid module keys specified in --only.",
                    file=sys.stderr,
                )
                sys.exit(2)
            selected_keys = raw_only
            selected_categories = None
        elif args.category:
            raw_cats = [
                c.strip().lower() for c in args.category.split(",") if c.strip()
            ]
            resolved_cats: list[str] = [CATEGORY_ALIASES.get(c) or c for c in raw_cats]
            valid_cat_check = known_category_tokens
            known_cats = [
                c for c in resolved_cats if any(c in tok for tok in valid_cat_check)
            ]
            unknown_cats = [c for c in resolved_cats if c not in known_cats]
            for uc in unknown_cats:
                matches = difflib.get_close_matches(
                    uc, sorted(CLI_CATEGORIES), n=1, cutoff=0.6
                )
                hint = f" (did you mean '{matches[0]}'?)" if matches else ""
                print(
                    f"Warning: Unknown category '{uc}' in --category{hint}.",
                    file=sys.stderr,
                )
            if resolved_cats and not known_cats and unknown_cats:
                print(
                    "Error: No valid categories specified in --category.",
                    file=sys.stderr,
                )
                sys.exit(2)
            selected_keys = None
            selected_categories = resolved_cats
        else:
            selected_keys = cfg.only_keys if cfg.only_keys else None
            selected_categories = (
                [CATEGORY_ALIASES.get(c, c) for c in cfg.categories]
                if cfg.categories
                else None
            )

        skip_keys = (
            [k.strip().lower() for k in args.skip.split(",") if k.strip()]
            if args.skip
            else []
        )
        if args.skip:
            _validate_filter_tokens(skip_keys, known_module_ids, "--skip")
        if cfg.skip_keys:
            skip_keys.extend(cfg.skip_keys)

        skip_categories = (
            [CATEGORY_ALIASES.get(c.lower(), c.lower()) for c in cfg.skip_categories]
            if cfg.skip_categories
            else []
        )

        if no_snapshot_mode:
            skip_keys.append("snapshot")

        modules_to_run: list[BaseModule] = []
        for m in all_modules:
            m_identifiers = {
                m.key.lower(),
                *(a.lower() for a in getattr(m, "aliases", [])),
            }
            if selected_keys and not (m_identifiers & set(selected_keys)):
                continue
            cat_lower = getattr(m, "category", "").lower()
            if selected_categories and not any(
                sc in cat_lower for sc in selected_categories
            ):
                continue
            if skip_categories and any(sc in cat_lower for sc in skip_categories):
                continue
            if no_sudo_mode and getattr(m, "requires_sudo", False):
                continue
            if (m_identifiers & set(skip_keys)) or (m_identifiers & cfg.disabled_keys):
                continue
            if m.is_available(ctx):
                modules_to_run.append(m)

        if not modules_to_run:
            print("No matching or available modules selected to run.")
            sys.exit(0)

        # Availability checks can run read-only queries; history records update work only.
        ctx.command_log.clear()
        ctx._logged_output_chars = 0

        # Check if any selected module requires sudo upfront
        needs_sudo = any(getattr(m, "requires_sudo", False) for m in modules_to_run)
        try:
            if needs_sudo:
                if not sudo.is_sudo_active():
                    live_status.set_phase(
                        "Awaiting sudo authentication",
                        category="Authentication",
                        command="sudo -v",
                    )
                if not sudo.init_sudo(interactive=sys.stdin.isatty()):
                    print(
                        "Error: Administrator privileges (sudo) required but could not be obtained."
                    )
                    sys.exit(1)
        except KeyboardInterrupt:
            sudo.stop_sudo_keeper()
            sys.exit(130)

        ctx.verbose = verbose_mode
        ui = UI(quiet=quiet_mode, verbose=verbose_mode, use_color=use_color)
        ui.print_header("System Updater")

        results = []
        if cfg.load_error:
            results.append(
                {
                    "name": "Configuration",
                    "key": "config",
                    "category": "System Protection",
                    "result": StepResult(
                        "warning",
                        f"Could not load configuration; using defaults: {cfg.load_error}",
                    ),
                }
            )
        for cfg_warn in cfg.warnings:
            results.append(
                {
                    "name": "Configuration",
                    "key": "config",
                    "category": "System Protection",
                    "result": StepResult("warning", cfg_warn),
                }
            )
        total_start = time.time()
        started_at = datetime.now(UTC)
        run_id = history_store.new_run_id(started_at)
        current_category = None
        self_update_printed = False
        ctx.live_status = live_status

        try:
            with suppress_terminal_echo():
                total_steps = len(modules_to_run)
                for step_idx, m in enumerate(modules_to_run, start=1):
                    if m.category != current_category:
                        current_category = m.category
                        ui.print_category(current_category)
                        if (
                            current_category == "Containers & Packages"
                            and self_update_result
                        ):
                            self_update_step = StepResult(
                                *self_update_result[:2],
                                duration=self_update_result[2],
                                details=self_update_result[3],
                            )
                            ui.print_result(
                                "SystemUpdater",
                                self_update_step,
                            )
                            results.append(
                                {
                                    "name": "SystemUpdater",
                                    "key": "self_update",
                                    "category": "Containers & Packages",
                                    "result": self_update_step,
                                }
                            )
                            self_update_printed = True
                    command_start = len(ctx.command_log)
                    live_status.start_step(
                        step_idx,
                        total_steps,
                        m,
                        ctx.resolve_effective_module_timeout(m),
                    )
                    try:
                        with ctx.module_scope(m):
                            step_res = ui.run_step(
                                m.name, lambda mod=m: mod.run(ctx), ctx=ctx, module=m
                            )
                    except KeyboardInterrupt:
                        results.append(
                            {
                                "name": m.name,
                                "key": m.key,
                                "module": m,
                                "result": getattr(ui, "last_interrupted_result", None)
                                or StepResult(
                                    "interrupted",
                                    "Cancelled by user",
                                ),
                                "commands": ctx.command_log[command_start:],
                            }
                        )
                        raise
                    results.append(
                        {
                            "name": m.name,
                            "key": m.key,
                            "module": m,
                            "result": step_res,
                            "commands": ctx.command_log[command_start:],
                        }
                    )
                if self_update_result and not self_update_printed:
                    ui.print_category("Containers & Packages")
                    self_update_step = StepResult(
                        *self_update_result[:2],
                        duration=self_update_result[2],
                        details=self_update_result[3],
                    )
                    ui.print_result(
                        "SystemUpdater",
                        self_update_step,
                    )
                    results.append(
                        {
                            "name": "SystemUpdater",
                            "key": "self_update",
                            "category": "Containers & Packages",
                            "result": self_update_step,
                        }
                    )
        except KeyboardInterrupt:
            sudo.stop_sudo_keeper()
            total_elapsed = time.time() - total_start
            update_count = sum(
                r["result"].status == "ok"
                and r.get("key") != "snapshot"
                and getattr(r.get("module"), "category", "") != "System Protection"
                for r in results
            )
            reboot_needed = any(
                getattr(r.get("result"), "reboot_required", False) for r in results
            )
            if not no_history_mode:
                history_data = {
                    "id": run_id,
                    "started_at": started_at.isoformat(),
                    "finished_at": datetime.now(UTC).isoformat(),
                    "duration": round(total_elapsed, 2),
                    "status": "interrupted",
                    "update_count": update_count,
                    "reboot_required": reboot_needed,
                    "modules": _format_history_modules(results),
                }
                with contextlib.suppress(OSError):
                    history_store.save(history_data)

            if notify_mode:
                dur_str = format_duration_whole(total_elapsed, minimum=1)
                send_notification(
                    "System Update Interrupted",
                    f"Cancelled by user • {dur_str}",
                    urgency="normal",
                    category="device",
                )
            ui.print_summary(results, total_elapsed, interrupted=True)
            sys.exit(130)
        finally:
            ctx.live_status = None
            live_status.cleanup()
            sudo.stop_sudo_keeper()

        total_elapsed = time.time() - total_start
        finished_at = datetime.now(UTC)
        has_failures = any(r["result"].status == "error" for r in results)
        update_count = sum(
            r["result"].status == "ok"
            and r.get("key") != "snapshot"
            and getattr(r.get("module"), "category", "") != "System Protection"
            for r in results
        )
        reboot_needed = any(
            getattr(r.get("result"), "reboot_required", False) for r in results
        )

        if not no_history_mode:
            history_data = {
                "id": run_id,
                "started_at": started_at.isoformat(),
                "finished_at": finished_at.isoformat(),
                "duration": round(total_elapsed, 2),
                "status": "unknown",
                "update_count": update_count,
                "reboot_required": reboot_needed,
                "modules": _format_history_modules(results),
            }
            history_data["status"] = classify_run_status(
                history_data, history_store.list_runs(30)
            )
            try:
                history_store.save(history_data)
            except OSError as error:
                results.append(
                    {
                        "name": "Run History",
                        "key": "history",
                        "result": StepResult(
                            "warning",
                            "Could not save update history",
                            error_output=str(error),
                        ),
                    }
                )

        ui.print_summary(results, total_elapsed)

        if notify_mode:
            only_err = cfg.notifications_only_on_error_or_reboot
            if not (only_err and not (has_failures or reboot_needed)):
                dur_str = format_duration_whole(total_elapsed, minimum=1)

                if has_failures:
                    failed_names = [
                        r["name"] for r in results if r["result"].status == "error"
                    ]
                    if failed_names:
                        top_failed = ", ".join(failed_names[:2])
                        rem = len(failed_names) - 2
                        failed_detail = (
                            f"Failed: {top_failed} +{rem} more"
                            if rem > 0
                            else f"Failed: {top_failed}"
                        )
                    else:
                        failed_detail = "Update encountered errors"
                    send_notification(
                        "System Update Failed",
                        f"{failed_detail} • {dur_str}",
                        urgency="critical",
                        category="device.error",
                    )
                elif reboot_needed:
                    reboot_items = [
                        r
                        for r in results
                        if getattr(r.get("result"), "reboot_required", False)
                    ]
                    reboot_pkgs: list[str] = []
                    for item in reboot_items:
                        reboot_pkgs.extend(get_reboot_trigger_details(item))

                    if reboot_pkgs:
                        count = len(reboot_pkgs)
                        noun = "package requires" if count == 1 else "packages require"
                        reboot_detail = f"{count} {noun} restart"
                    elif reboot_items:
                        names = [r["name"] for r in reboot_items]
                        reboot_detail = f"Restart needed by {', '.join(names[:2])}"
                    else:
                        reboot_detail = "System restart required"
                    send_notification(
                        "System Restart Required",
                        f"{reboot_detail} • {dur_str}",
                        urgency="critical",
                        category="device",
                    )
                elif any(r["result"].status == "warning" for r in results):
                    warn_names = [
                        r["name"] for r in results if r["result"].status == "warning"
                    ]
                    if warn_names:
                        top_warn = ", ".join(warn_names[:2])
                        rem = len(warn_names) - 2
                        warn_detail = (
                            f"Warnings: {top_warn} +{rem} more"
                            if rem > 0
                            else f"Warnings: {top_warn}"
                        )
                    else:
                        warn_detail = "Completed with warnings"
                    send_notification(
                        "System Update Warnings",
                        f"{warn_detail} • {dur_str}",
                        urgency="normal",
                        category="device",
                    )
                elif update_count > 0:
                    noun = "update" if update_count == 1 else "updates"
                    send_notification(
                        "System Update Complete",
                        f"{update_count} {noun} applied • {dur_str}",
                        urgency="normal",
                        category="device",
                    )
                else:
                    send_notification(
                        "System Up To Date",
                        f"All components up to date • {dur_str}",
                        urgency="low",
                        category="device",
                    )

        if reboot_requested_mode and reboot_needed:
            if has_failures:
                print(
                    "Skipping automatic reboot because one or more update modules failed.",
                    file=sys.stderr,
                )
            else:
                print("Rebooting system as requested by --reboot...")
                sys.stdout.flush()
                reboot_command = (
                    ["sudo", "-n", "shutdown", "-r", "now"]
                    if platform.system() == "Darwin"
                    else ["systemctl", "reboot"]
                )
                reboot_requested = False
                try:
                    reboot_requested = (
                        subprocess.run(reboot_command, check=False).returncode == 0
                    )
                except OSError:
                    reboot_requested = False
                if not reboot_requested:
                    try:
                        reboot_requested = (
                            subprocess.run(
                                ["sudo", "-n", "reboot"], check=False
                            ).returncode
                            == 0
                        )
                    except OSError:
                        reboot_requested = False
                if not reboot_requested:
                    print(
                        "Error: Could not request a reboot. Please restart the system manually.",
                        file=sys.stderr,
                    )
                    has_failures = True

        sys.exit(1 if has_failures else 0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
