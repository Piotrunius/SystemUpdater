"""
Nobara-specific repository synchronization module.
"""

import os
from typing import ClassVar

from modules.base import BaseModule, UpdateContext, get_os_release
from modules.system_pm import parse_dnf_packages
from ui import StepResult


class RepoSyncModule(BaseModule):
    name = "Repositories"
    key = "reposync"
    aliases: ClassVar[list[str]] = ["repos"]
    category = "System Core"
    description = (
        "Synchronizes Nobara repository configs, GPG keys, and updater packages"
    )
    requires_sudo = True
    default_timeout = 300

    def is_available(self, ctx: UpdateContext) -> bool:
        if ctx.which("dnf") is None:
            return False
        os_info = get_os_release()
        return os_info.get("ID") == "nobara" or os.path.exists("/etc/nobara-release")

    def availability_status(self, ctx: UpdateContext) -> str:
        os_info = get_os_release()
        is_nobara = os_info.get("ID") == "nobara" or os.path.exists(
            "/etc/nobara-release"
        )
        if not is_nobara:
            return "[Unavailable]"
        return "[Active]" if self.is_available(ctx) else "[Not Installed]"

    def run(self, ctx: UpdateContext) -> StepResult:
        sync_cmd = [
            "sudo",
            "dnf",
            "update",
            "nobara-repos",
            "nobara-gpg-keys",
            "fedora-repos",
            "fedora-gpg-keys",
            "nobara-updater",
            "--refresh",
            "-y",
            "-q",
        ]
        # Allow 1 retry in case of transient repository network glitch or lock
        code, out, err = ctx.run_cmd(
            sync_cmd, timeout=self.default_timeout, retries=1, retry_delay=3.0
        )

        if code != 0:
            return StepResult(
                "error", "Repository sync failed", error_output=err or out
            )

        upgraded = parse_dnf_packages(out)
        if upgraded:
            msg = f"{len(upgraded)} package{'s' if len(upgraded) != 1 else ''} updated"
            return StepResult("ok", msg, details=upgraded)

        if "Complete!" in out or "Nothing to do" in out or "Upgrading" in out:
            # If dnf upgraded something but package names weren't in output (e.g. quiet mode)
            if "Upgrading" in out:
                return StepResult("ok", "Repositories and core updater updated")
            return StepResult("unchanged")

        return StepResult("unchanged")
