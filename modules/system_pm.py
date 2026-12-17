"""
Universal system package managers for all major Linux distributions:
- DNF / RPM (Fedora, Nobara, RHEL, CentOS, Rocky, AlmaLinux)
- APT (Debian, Ubuntu, Linux Mint, Pop!_OS, Kali)
- Pacman / AUR (Arch Linux, Manjaro, EndeavourOS, CachyOS)
- Zypper (openSUSE Tumbleweed, Leap)
- APK (Alpine Linux)
- XBPS (Void Linux)
"""

import os
import re
from typing import ClassVar

from modules.base import BaseModule, UpdateContext, get_os_release
from reboot import check_system_reboot_required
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


def _is_distro_family(*names: str) -> bool:
    os_info = get_os_release()
    distro_id = os_info.get("ID", "").lower()
    distro_like = os_info.get("ID_LIKE", "").lower()
    return any(name in distro_id or name in distro_like for name in names)


class SystemPackagesModule(BaseModule):
    name = "System"
    key = "dnf"
    aliases: ClassVar[list[str]] = ["rpm", "system"]
    category = "System Core"
    description = "Updates system packages via DNF"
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


class AptModule(BaseModule):
    name = "System"
    key = "apt"
    aliases: ClassVar[list[str]] = ["deb", "debian", "ubuntu", "system"]
    category = "System Core"
    description = "Updates system packages via APT"
    requires_sudo = True
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("apt-get") is not None and ctx.which("dpkg") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        is_debian = _is_distro_family(
            "debian",
            "ubuntu",
            "linuxmint",
            "pop",
            "kali",
            "elementary",
            "neon",
            "zorin",
            "raspbian",
        ) or os.path.exists("/etc/debian_version")
        return "[Not Installed]" if is_debian else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        env = {"DEBIAN_FRONTEND": "noninteractive"}

        # 1. Update package lists
        u_code, u_out, u_err = ctx.run_cmd(
            ["sudo", "apt-get", "update", "-q"], env_extra=env, timeout=180
        )
        if u_code != 0:
            refresh_output = u_err or u_out
            if "Failed to fetch" in refresh_output:
                return StepResult(
                    "warning",
                    "APT repository refresh encountered network warnings",
                    error_output=refresh_output,
                )
            return StepResult(
                "error", "APT repository refresh failed", error_output=refresh_output
            )

        # 2. Upgrade packages
        up_code, up_out, up_err = ctx.run_cmd(
            [
                "sudo",
                "apt-get",
                "dist-upgrade",
                "-y",
                "-o",
                "Dpkg::Options::=--force-confdef",
                "-o",
                "Dpkg::Options::=--force-confold",
            ],
            env_extra=env,
            timeout=self.default_timeout,
        )

        if up_code != 0:
            return StepResult(
                "error", "APT upgrade failed", error_output=up_err or up_out
            )

        # Parse upgraded packages from apt output
        # Matches: "Setting up package (version) ..." or "Preparing to unpack .../package_version_arch.deb"
        upgraded = []
        for line in (up_out or "").splitlines():
            m = re.search(r"Setting up\s+([\w\.\-]+)\s+\(([^)]+)\)", line)
            if m:
                upgraded.append(m.group(1))
            else:
                m2 = re.search(
                    r"Preparing to unpack \S+/([a-zA-Z0-9\.\-]+)_([a-zA-Z0-9\.\-\:\+~]+)_[^._]+\.deb",
                    line,
                )
                if m2:
                    upgraded.append(m2.group(1))

        upgraded = list(dict.fromkeys(upgraded))

        # 3. Clean up obsolete packages
        cleanup_code, _, _ = ctx.run_cmd(
            ["sudo", "apt-get", "autoremove", "-y", "-q"], env_extra=env, timeout=120
        )
        cleanup_warnings = []
        if cleanup_code != 0:
            cleanup_warnings.append("APT autoremove failed")

        if upgraded:
            count = len(upgraded)
            reboot_needed = os.path.exists("/run/reboot-required") or os.path.exists(
                "/var/run/reboot-required"
            )
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                warnings=cleanup_warnings,
                reboot_required=reboot_needed,
            )

        if "0 upgraded, 0 newly installed" in up_out:
            return StepResult("unchanged", warnings=cleanup_warnings)

        return StepResult("unchanged", warnings=cleanup_warnings)


class PacmanModule(BaseModule):
    name = "System"
    key = "pacman"
    aliases: ClassVar[list[str]] = ["arch", "aur", "yay", "paru", "system"]
    category = "System Core"
    description = "Updates system and AUR packages via Pacman / Yay / Paru"
    requires_sudo = True
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("pacman") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        is_arch = _is_distro_family(
            "arch", "manjaro", "endeavouros", "cachyos", "artix", "garuda"
        ) or os.path.exists("/etc/arch-release")
        return "[Not Installed]" if is_arch else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        aur_helper = None
        if not is_root:
            for candidate in ["yay", "paru"]:
                if ctx.which(candidate):
                    aur_helper = candidate
                    break

        if aur_helper:
            cmd = [aur_helper, "-Syu", "--noconfirm"]
        elif is_root:
            cmd = ["pacman", "-Syu", "--noconfirm"]
        else:
            cmd = ["sudo", "pacman", "-Syu", "--noconfirm"]

        code, out, err = ctx.run_cmd(cmd, timeout=self.default_timeout)
        if code != 0:
            return StepResult(
                "error",
                f"{aur_helper or 'pacman'} upgrade failed",
                error_output=err or out,
            )

        if "there is nothing to do" in out.lower():
            return StepResult("unchanged")

        # Parse upgraded packages from pacman output
        # Matches: "upgrading foo (1.0 -> 2.0)" or "installing bar (1.0 -> 2.0)"
        upgraded = []
        for line in out.splitlines():
            m = re.search(
                r"(?:upgrading|installing)\s+([\w\.\-_]+)\s+\([^)]*->\s*([^)]+)\)", line
            )
            if m:
                upgraded.append(m.group(1))

        upgraded = list(dict.fromkeys(upgraded))
        if upgraded:
            count = len(upgraded)
            reboot_needed, _ = check_system_reboot_required(upgraded_packages=upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                reboot_required=reboot_needed,
            )

        return StepResult("ok", "System packages upgraded")


class ZypperModule(BaseModule):
    name = "System"
    key = "zypper"
    aliases: ClassVar[list[str]] = ["suse", "opensuse", "system"]
    category = "System Core"
    description = "Updates system packages via Zypper"
    requires_sudo = True
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("zypper") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        is_suse = _is_distro_family(
            "opensuse", "suse", "tumbleweed", "leap"
        ) or os.path.exists("/etc/SuSE-release")
        return "[Not Installed]" if is_suse else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        os_info = get_os_release()
        is_tumbleweed = (
            "tumbleweed" in os_info.get("ID", "").lower()
            or "tumbleweed" in os_info.get("PRETTY_NAME", "").lower()
        )
        subcmd = "dup" if is_tumbleweed else "update"

        # Do not proceed with stale repository metadata if refresh fails.
        refresh_code, refresh_out, refresh_err = ctx.run_cmd(
            ["sudo", "zypper", "--non-interactive", "refresh"], timeout=180
        )
        if refresh_code != 0:
            return StepResult(
                "error",
                "zypper repository refresh failed",
                error_output=refresh_err or refresh_out,
            )

        code, out, err = ctx.run_cmd(
            [
                "sudo",
                "zypper",
                "--non-interactive",
                subcmd,
                "--auto-agree-with-licenses",
            ],
            timeout=self.default_timeout,
        )

        if code != 0:
            return StepResult(
                "error", f"zypper {subcmd} failed", error_output=err or out
            )

        if "Nothing to do" in out or "No updates found" in out:
            return StepResult("unchanged")

        upgraded = []
        for line in out.splitlines():
            # Matches: "Installing: foo-1.2.3" or "Upgrading: bar-2.3.4"
            m = re.search(
                r"(?:Installing|Upgrading):\s+([\w\.\-_]+)-([0-9][\w\.\-_]*)", line
            )
            if m:
                upgraded.append(m.group(1))

        upgraded = list(dict.fromkeys(upgraded))
        if upgraded:
            count = len(upgraded)
            reboot_needed, _ = check_system_reboot_required(upgraded_packages=upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                reboot_required=reboot_needed,
            )

        return StepResult("ok", "System packages upgraded")


class ApkModule(BaseModule):
    name = "System"
    key = "apk"
    aliases: ClassVar[list[str]] = ["alpine", "system"]
    category = "System Core"
    description = "Updates system packages via APK"
    requires_sudo = True
    default_timeout = 600

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("apk") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        is_alpine = _is_distro_family("alpine", "postmarketos") or os.path.exists(
            "/etc/alpine-release"
        )
        return "[Not Installed]" if is_alpine else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["sudo", "apk", "upgrade", "--update"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult("error", "apk upgrade failed", error_output=err or out)

        if "OK:" in out and "Upgrading" not in out:
            return StepResult("unchanged")

        upgraded = []
        for line in out.splitlines():
            # Matches: "(1/5) Upgrading foo (1.0 -> 2.0)" or "Upgrading foo"
            m = re.search(r"Upgrading\s+([\w\.\-_]+)(?:\s+\([^)]*\))?", line)
            if m:
                upgraded.append(m.group(1))

        upgraded = list(dict.fromkeys(upgraded))
        if upgraded:
            count = len(upgraded)
            reboot_needed, _ = check_system_reboot_required(upgraded_packages=upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                reboot_required=reboot_needed,
            )

        return StepResult("unchanged")


class XbpsModule(BaseModule):
    name = "System"
    key = "xbps"
    aliases: ClassVar[list[str]] = ["void", "system"]
    category = "System Core"
    description = "Updates system packages via XBPS"
    requires_sudo = True
    default_timeout = 1200

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("xbps-install") is not None

    def availability_status(self, ctx: UpdateContext) -> str:
        if self.is_available(ctx):
            return "[Active]"
        is_void = _is_distro_family("void")
        return "[Not Installed]" if is_void else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["sudo", "xbps-install", "-Syu", "-y"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult("error", "xbps-install failed", error_output=err or out)

        if "0 to update" in out or "up to date" in out.lower():
            return StepResult("unchanged")

        upgraded = []
        for line in out.splitlines():
            # Matches: "foo-1.0_1: updating to 2.0_1 ..."
            m = re.search(r"([\w\.\-_]+)-[0-9].*:\s+updating to\s+([\w\.\-_]+)", line)
            if m:
                upgraded.append(m.group(1))

        upgraded = list(dict.fromkeys(upgraded))
        if upgraded:
            count = len(upgraded)
            reboot_needed, _ = check_system_reboot_required(upgraded_packages=upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                reboot_required=reboot_needed,
            )

        return StepResult("ok", "System packages upgraded")


class BootcModule(BaseModule):
    name = "System"
    key = "bootc"
    aliases: ClassVar[list[str]] = ["system"]
    category = "System Core"
    description = "Upgrades bootable container OS image via bootc"
    requires_sudo = True
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("bootc") is not None and os.path.exists("/run/ostree-booted")

    def availability_status(self, ctx: UpdateContext) -> str:
        return "[Active]" if self.is_available(ctx) else "[Unavailable]"

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["sudo", "bootc", "upgrade"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult("error", "bootc upgrade failed", error_output=err or out)

        combined = f"{out or ''}\n{err or ''}".lower()
        if (
            "no changes" in combined
            or "already up to date" in combined
            or "up-to-date" in combined
        ):
            return StepResult("unchanged")

        return StepResult(
            "ok",
            "OS image staged for next boot",
            reboot_required=True,
        )


class RpmOstreeModule(BaseModule):
    name = "System"
    key = "ostree"
    aliases: ClassVar[list[str]] = [
        "rpm-ostree",
        "silverblue",
        "kinoite",
        "bazzite",
        "system",
    ]
    category = "System Core"
    description = "Upgrades immutable Fedora/Silverblue/Bazzite OS via rpm-ostree"
    requires_sudo = False
    default_timeout = 1800

    def is_available(self, ctx: UpdateContext) -> bool:
        return (
            ctx.which("rpm-ostree") is not None
            and os.path.exists("/run/ostree-booted")
            and ctx.which("bootc") is None
        )

    def availability_status(self, ctx: UpdateContext) -> str:
        return "[Active]" if self.is_available(ctx) else "[Unavailable]"

    @staticmethod
    def _parse_upgraded(output: str) -> list[str]:
        packages: list[str] = []
        in_upgraded = False
        for line in output.splitlines():
            stripped = line.strip()
            if stripped.startswith("Upgraded:"):
                in_upgraded = True
                continue
            if in_upgraded:
                if not stripped or not line.startswith((" ", "\t")):
                    in_upgraded = False
                    continue
                if ":" in stripped or " -> " in stripped:
                    pkg = stripped.split(":", 1)[0].split("->", 1)[0].split()[0].strip()
                    if pkg:
                        packages.append(pkg)
        return list(dict.fromkeys(packages))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["rpm-ostree", "upgrade"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "rpm-ostree upgrade failed", error_output=err or out
            )

        combined = f"{out or ''}\n{err or ''}"
        lowered = combined.lower()
        if "no upgrade available" in lowered or "already at latest" in lowered:
            return StepResult("unchanged")

        upgraded = self._parse_upgraded(combined)
        reboot_needed = (
            "systemctl reboot" in lowered
            or "queued for next boot" in lowered
            or "upgraded:" in lowered
            or bool(upgraded)
        )
        if upgraded:
            count = len(upgraded)
            return StepResult(
                "ok",
                f"{count} package{'s' if count != 1 else ''} upgraded",
                details=upgraded,
                reboot_required=reboot_needed,
            )

        return StepResult("ok", "OS deployment staged", reboot_required=reboot_needed)
