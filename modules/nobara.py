import os
from typing import ClassVar

from modules.base import BaseModule, UpdateContext, get_os_release
from ui import StepResult

IGNORED_DNF_TOKENS = {
    "package",
    "packages",
    "architecture",
    "version",
    "repository",
    "size",
    "transaction",
    "summary",
    "upgrading",
    "installing",
    "upgrading:",
    "installing:",
    "total",
    "download",
    "downloading",
    "complete!",
    "action",
    "upgraded",
    "installed",
    "replacing:",
    "replacing",
    "reinstalling:",
    "reinstalling",
}


def parse_dnf_packages(output: str) -> list[str]:
    packages = []
    capture = False
    pending_pkg = None  # name
    for line in output.splitlines():
        line_clean = line.strip()
        if not line_clean or line_clean.startswith(("=", "-")):
            continue
        if "Upgrading:" in line or "Installing:" in line or "Upgrading" in line:
            capture = True
            continue
        if line_clean.startswith(("Transaction Summary", "Transaction complete")):
            capture = False
            continue
        if capture:
            parts = line_clean.split()
            if (
                line_clean.startswith(("replacing ", "replacing:"))
                and pending_pkg
                and len(parts) >= 4
            ):
                packages.append(pending_pkg)
                pending_pkg = None
                continue
            if len(parts) >= 3:
                name = parts[0]
                arch = parts[1]
                if name.lower() not in IGNORED_DNF_TOKENS and arch in (
                    "x86_64",
                    "noarch",
                    "i686",
                    "aarch64",
                    "armv7hl",
                ):
                    if pending_pkg:
                        packages.append(pending_pkg)
                    pending_pkg = name
    if pending_pkg:
        packages.append(pending_pkg)
    return list(dict.fromkeys(packages))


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


class SystemPackagesModule(BaseModule):
    name = "System"
    key = "system"
    aliases: ClassVar[list[str]] = ["dnf", "rpm"]
    category = "System Core"
    description = "Performs full DNF system package upgrade"
    requires_sudo = True
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        if os.path.exists("/run/ostree-booted"):
            return False
        return ctx.which("dnf") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        os_info = get_os_release()
        distro_id = os_info.get("ID", "").lower()
        distro_like = os_info.get("ID_LIKE", "").lower()
        is_rpm_distro = (
            any(
                x in distro_id or x in distro_like
                for x in (
                    "fedora",
                    "nobara",
                    "rhel",
                    "centos",
                    "rocky",
                    "almalinux",
                    "ol",
                )
            )
            or os.path.exists("/etc/fedora-release")
            or os.path.exists("/etc/redhat-release")
        )
        return "[Not Installed]" if is_rpm_distro else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["sudo", "dnf", "upgrade", "--refresh", "-y"],
            timeout=self.default_timeout,
            retries=1,
            retry_delay=3.0,
        )

        if code != 0:
            return StepResult("error", "DNF upgrade failed", error_output=err or out)

        if "Nothing to do" in out:
            return StepResult("unchanged")

        # Parse upgraded packages
        upgraded_pkgs = parse_dnf_packages(out)
        count = len(upgraded_pkgs)

        # Check if DNF / RPM indicates a system reboot is required
        reboot_required = False
        if count > 0:
            dnf_bin = ctx.which("dnf")
            if dnf_bin:
                nr_code, _, _ = ctx.run_cmd(
                    [dnf_bin, "needs-restarting", "-C", "-r"], read_only=True
                )
                if nr_code == 1:
                    reboot_required = True
                elif nr_code != 0:
                    nr_bin = ctx.which("needs-restarting")
                    if nr_bin:
                        nr2_code, _, _ = ctx.run_cmd([nr_bin, "-r"], read_only=True)
                        if nr2_code == 1:
                            reboot_required = True

            msg = f"{count} package{'s' if count != 1 else ''} upgraded"
            return StepResult(
                "ok", msg, details=upgraded_pkgs, reboot_required=reboot_required
            )

        return StepResult("ok", "System packages upgraded successfully")
