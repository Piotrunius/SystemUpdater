"""
Homebrew package manager module (Formulae and Casks).
"""

import os
import re

from modules.base import BaseModule, UpdateContext
from ui import StepResult

BREW_CANDIDATE_PATHS = [
    "/opt/homebrew/bin/brew",
    "/usr/local/bin/brew",
    "/home/linuxbrew/.linuxbrew/bin/brew",
]


def find_brew_bin(ctx: UpdateContext) -> str | None:
    found = ctx.which("brew")
    if found:
        return found
    for p in BREW_CANDIDATE_PATHS:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


class BrewModule(BaseModule):
    name = "Homebrew"
    key = "brew"
    category = "Containers & Packages"
    description = "Updates Homebrew taps, formulae, and desktop casks"
    default_timeout = 900

    def is_available(self, ctx: UpdateContext) -> bool:
        return find_brew_bin(ctx) is not None

    def _extract_brew_error(self, out: str | None, err: str | None) -> str:
        combined = (err or "") + "\n" + (out or "")
        lines = []
        for line in combined.splitlines():
            s = line.strip()
            if not s:
                continue
            if (
                s.startswith("Error:")
                or "failed" in s.lower()
                or "not there" in s.lower()
            ):
                lines.append(s)
        if lines:
            return "\n".join(dict.fromkeys(lines))
        meaningful = [
            ln.strip()
            for ln in combined.splitlines()
            if ln.strip()
            and not ln.strip().startswith(("==>", "✔︎", "Warning: Temporary"))
        ]
        return (
            "\n".join(meaningful[-3:])
            if meaningful
            else (err or out or "command failed").strip()
        )

    def run(self, ctx: UpdateContext) -> StepResult:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return StepResult(
                "error",
                "Homebrew cannot update while SystemUpdater is running as root",
                error_output="Run SystemUpdater as the normal user to update Homebrew.",
            )

        brew_bin = find_brew_bin(ctx) or "brew"

        # 1. brew update
        u_code, u_out, u_err = ctx.run_cmd([brew_bin, "update"], timeout=180)
        if u_code != 0:
            return StepResult(
                "error",
                "Homebrew repository update failed",
                error_output=self._extract_brew_error(u_out, u_err),
            )

        # 2. brew upgrade (formulae and casks)
        up_code, up_out, up_err = ctx.run_cmd(
            [brew_bin, "upgrade"], timeout=self.default_timeout
        )
        cask_code, cask_out, cask_err = ctx.run_cmd(
            [brew_bin, "upgrade", "--cask"], timeout=self.default_timeout
        )

        combined_out = (up_out or "") + "\n" + (cask_out or "")

        upgraded = []
        for line in combined_out.splitlines():
            line_str = line.strip()
            # 1. Matches: "==> Upgrading <name>"
            m_up = re.match(r"==> Upgrading\s+([\w\.\-\@\/]+)", line_str)
            if m_up:
                upgraded.append(m_up.group(1))
                continue

            # 2. Matches table rows like: "systemd 262 -> 262_1"
            m_table = re.match(r"^([\w\.\-\@\/]+)\s+[^\s]+\s+->\s+[^\s]+", line_str)
            if (
                m_table
                and not line_str.startswith("==>")
                and not line_str.startswith("Warning:")
            ):
                upgraded.append(m_table.group(1))

        upgraded = list(dict.fromkeys(upgraded))

        failed_commands = []
        if up_code != 0:
            failed_commands.append(
                f"Formulae: {self._extract_brew_error(up_out, up_err)}"
            )
        if cask_code != 0:
            failed_commands.append(
                f"Casks: {self._extract_brew_error(cask_out, cask_err)}"
            )
        if failed_commands:
            return StepResult(
                "error",
                "Homebrew upgrade failed",
                details=upgraded,
                error_output="\n".join(failed_commands),
            )

        if upgraded:
            count = len(upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
            )

        return StepResult("unchanged")
