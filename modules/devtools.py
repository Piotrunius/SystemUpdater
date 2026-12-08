"""
Developer tools, language runtimes, and shell extensions modules.
"""

import json
import os
import platform
import re

from modules.base import BaseModule, UpdateContext
from ui import StepResult


class OhMyZshModule(BaseModule):
    name = "Oh My Zsh"
    key = "omz"
    category = "Development Environment"
    description = "Updates Oh My Zsh framework"
    is_single_entity = True
    default_timeout = 120

    def is_available(self, ctx: UpdateContext) -> bool:
        omz_dir = os.path.expanduser("~/.oh-my-zsh")
        return os.path.isdir(omz_dir) and ctx.which("git") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        omz_dir = os.path.expanduser("~/.oh-my-zsh")
        code, out, err = ctx.run_cmd(
            ["git", "-C", omz_dir, "pull", "--rebase", "origin", "master"],
            timeout=self.default_timeout,
        )
        if code != 0:
            return StepResult(
                "error", "Oh My Zsh update failed", error_output=err or out
            )

        if "Already up to date" in out or "Already up-to-date" in out:
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class RustupModule(BaseModule):
    name = "Rust"
    key = "rustup"
    category = "Development Environment"
    description = "Updates Rust compiler toolchains and rustup itself"
    unit_name = "toolchain"
    unit_name_plural = "toolchains"
    default_timeout = 600

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("rustup") is None:
            return "not-installed"
        tc_dir = os.path.expanduser("~/.rustup/toolchains")
        if os.path.isdir(tc_dir):
            try:
                toolchains = [t for t in os.listdir(tc_dir) if not t.startswith(".")]
                if toolchains:
                    return "active"
            except OSError:
                toolchains = []
        code, out, _ = ctx.run_cmd(
            ["rustup", "toolchain", "list"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip() and "no installed toolchains" not in l.lower()
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        def filter_rust_output(text: str) -> str:
            return re.sub(r"\s*\([0-9a-f]{7,12}(?:\s+\d{4}-\d{2}-\d{2})?\)", "", text)

        self_updated = False
        s_code, s_out, s_err = ctx.run_cmd(
            ["rustup", "self", "update"],
            timeout=120,
            output_filter=filter_rust_output,
        )
        s_combined = f"{s_out}\n{s_err}"
        s_lower = s_combined.lower()
        if s_code == 0 and (
            re.search(r"\brustup updated\b", s_combined)
            or ("rustup" in s_lower and "updated -" in s_lower)
        ):
            self_updated = True

        code, out, err = ctx.run_cmd(
            ["rustup", "update"],
            timeout=self.default_timeout,
            output_filter=filter_rust_output,
        )
        if code != 0:
            return StepResult("error", "rustup update failed", error_output=err or out)

        details = re.findall(r"([\w\.\-]+)\s+updated\s+-", out)
        if (self_updated or re.search(r"\brustup updated\b", out)) and (
            "rustup" not in details
        ):
            details.append("rustup")

        if details:
            count = len(details)
            return StepResult(
                "ok",
                f"{count} toolchain{'s' if count != 1 else ''} updated",
                details=details,
            )

        if "unchanged" in out and "update available" not in out:
            return StepResult("unchanged")

        return StepResult("ok", "toolchain updated")


class PipModule(BaseModule):
    name = "Pip"
    key = "pip"
    category = "Development Environment"
    description = "Upgrades pip and user-installed Python packages"
    unit_name = "package"
    unit_name_plural = "packages"
    default_timeout = 300

    def _get_target(self, ctx: UpdateContext) -> list[str] | None:
        # 1. Standalone pip binary (user pip in ~/.local/bin or system pip)
        pip_bin = ctx.which("pip3") or ctx.which("pip")
        if pip_bin:
            return [pip_bin]

        # 2. Python module pip (python3 -m pip)
        py_bin = ctx.which("python3") or ctx.which("python")
        if py_bin:
            # Only use if this Python environment is NOT PEP 668 externally managed
            code_managed, _, _ = ctx.run_cmd(
                [
                    py_bin,
                    "-c",
                    (
                        "import sysconfig, os, sys; "
                        "stdlib = sysconfig.get_path('stdlib'); "
                        "sys.exit(0 if os.path.exists(os.path.join(stdlib, 'EXTERNALLY-MANAGED')) else 1)"
                    ),
                ],
                read_only=True,
            )
            if code_managed != 0:
                return [py_bin, "-m", "pip"]

        return None

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._get_target(ctx) is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        target = self._get_target(ctx)
        if not target:
            return StepResult("skipped", "pip not available or externally managed")

        updated: list[str] = []

        code, out, err = ctx.run_cmd(target + ["install", "--upgrade", "pip"])
        if code != 0:
            combined = f"{out}\n{err}".lower()
            if "externally-managed-environment" in combined:
                return StepResult("unchanged")
            return StepResult("error", "pip upgrade failed", error_output=err or out)

        if "Requirement already satisfied" not in out and out.strip():
            updated.append("pip")

        list_code, list_out, _ = ctx.run_cmd(
            target + ["list", "--user", "--outdated", "--format=json"],
            timeout=60,
            read_only=True,
        )
        outdated_names: list[str] = []
        if list_code == 0 and list_out.strip():
            try:
                parsed = json.loads(list_out)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict):
                            name = str(item.get("name", "")).strip()
                            if name and name.lower() != "pip":
                                outdated_names.append(name)
            except json.JSONDecodeError:
                pass

        if outdated_names:
            u_code, u_out, u_err = ctx.run_cmd(
                target + ["install", "--user", "--upgrade", *outdated_names],
                timeout=self.default_timeout,
            )
            u_combined = f"{u_out}\n{u_err}".lower()
            if u_code != 0 and "externally-managed-environment" not in u_combined:
                return StepResult(
                    "error",
                    "pip user package upgrade failed",
                    error_output=u_err or u_out,
                )
            if u_code == 0:
                updated.extend(outdated_names)

        if not updated:
            return StepResult("unchanged")

        details = list(dict.fromkeys(updated))
        count = len(details)
        return StepResult(
            "ok",
            f"{count} package{'s' if count != 1 else ''} updated",
            details=details,
        )


class NpmModule(BaseModule):
    name = "Npm"
    key = "npm"
    category = "Development Environment"
    description = "Updates globally installed Node.js npm packages"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("npm") is None:
            return "not-installed"
        code, out, _ = ctx.run_cmd(
            ["npm", "ls", "-g", "--depth=0", "--json"], timeout=10, read_only=True
        )
        if not out.strip() and code != 0:
            return "unavailable"
        try:
            data = json.loads(out)
            deps = data.get("dependencies", {})
            has_packages = any(pkg.lower() != "npm" for pkg in deps)
            return "active" if has_packages else "no-targets"
        except (json.JSONDecodeError, ValueError, TypeError):
            return "unavailable" if code != 0 else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["npm", "outdated", "-g", "--json"], read_only=True
        )
        if code not in (0, 1):
            return StepResult(
                "error", "npm outdated check failed", error_output=err or out
            )

        try:
            outdated = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            return StepResult(
                "error", "npm outdated returned invalid JSON", error_output=err or out
            )

        if not isinstance(outdated, dict):
            return StepResult(
                "error", "npm outdated returned unexpected data", error_output=out
            )
        if code == 1 and not outdated:
            return StepResult(
                "error", "npm outdated check failed", error_output=err or out
            )

        if not outdated:
            return StepResult("unchanged")

        up_code, up_out, up_err = ctx.run_cmd(
            ["npm", "update", "-g"], timeout=self.default_timeout
        )
        if up_code != 0:
            return StepResult(
                "error", "npm update failed", error_output=up_err or up_out
            )

        details = list(outdated.keys())
        count = len(details)
        return StepResult(
            "ok", f"{count} package{'s' if count != 1 else ''} updated", details=details
        )


class PnpmModule(BaseModule):
    name = "Pnpm"
    key = "pnpm"
    category = "Development Environment"
    description = "Updates globally installed pnpm packages"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("pnpm") is None:
            return "not-installed"
        code, out, err = ctx.run_cmd(["pnpm", "ls", "-g"], timeout=10, read_only=True)
        output = f"{out}\n{err}".strip().lower()
        if "no global packages found" in output or not output:
            return "no-targets"
        return "active" if code == 0 else "unavailable"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        ls_code, ls_out, ls_err = ctx.run_cmd(["pnpm", "ls", "-g"])
        ls_output = f"{ls_out}\n{ls_err}"
        if "no global packages found" in ls_output.lower() or not ls_output.strip():
            return StepResult("unchanged")
        if ls_code != 0:
            return StepResult(
                "error", "pnpm package list failed", error_output=ls_err or ls_out
            )

        code, out, err = ctx.run_cmd(
            ["pnpm", "update", "-g"], timeout=self.default_timeout
        )
        combined = ((out or "") + "\n" + (err or "")).lower()

        if (
            "no global packages" in combined
            or "already up to date" in combined
            or "nothing to update" in combined
        ):
            return StepResult("unchanged")

        if code != 0:
            return StepResult("error", "pnpm update failed", error_output=err or out)

        return StepResult("ok", "updated")


class BunModule(BaseModule):
    name = "Bun"
    key = "bun"
    category = "Development Environment"
    description = "Updates globally installed Bun packages"
    default_timeout = 240

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("bun") is None:
            return "not-installed"
        code, out, err = ctx.run_cmd(
            ["bun", "pm", "ls", "-g"], timeout=10, read_only=True
        )
        output = f"{out}\n{err}".strip().lower()
        if (
            "proto::detect::failed" in output
            or "has the tool been installed" in output
            or "no version is set" in output
            or "not installed" in output
        ):
            return "not-installed"
        if (
            "no package.json was found" in output
            or "no global packages" in output
            or "(0 installed)" in output
            or re.search(r"\b0\s+installed\b", output) is not None
            or not output
            or output == "node_modules"
        ):
            return "no-targets"
        return "active" if code == 0 else "unavailable"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["bun", "update", "-g"], timeout=self.default_timeout
        )
        combined = (out or "") + "\n" + (err or "")
        if (
            "proto::detect::failed" in combined.lower()
            or "has the tool been installed" in combined.lower()
            or "no version is set" in combined.lower()
        ):
            return StepResult("unchanged", "no active version configured")

        if (
            "No package.json" in combined
            or "nothing to update" in combined
            or "no global packages" in combined.lower()
        ):
            return StepResult("unchanged")

        if code != 0:
            return StepResult("error", "bun update failed", error_output=err or out)

        matches = re.findall(r"(?:installed|\+)\s+([@\w\.\-\/]+)@([\w\.\-]+)", combined)
        if matches:
            details = [p for p, _ in matches]
            return StepResult(
                "ok",
                f"{len(details)} package{'s' if len(details) != 1 else ''} updated",
                details=details,
            )

        return StepResult("ok", "updated")


class MicroModule(BaseModule):
    name = "Micro"
    key = "micro"
    category = "Development Environment"
    description = "Updates plugins installed in the Micro text editor"
    unit_name = "plugin"
    unit_name_plural = "plugins"
    default_timeout = 120

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("micro") is None:
            return "not-installed"
        plugins_dir = os.path.expanduser("~/.config/micro/plugins")
        if os.path.isdir(plugins_dir):
            try:
                custom = [p for p in os.listdir(plugins_dir) if not p.startswith(".")]
                if custom:
                    return "active"
            except OSError:
                custom = []
        code, out, _ = ctx.run_cmd(
            ["micro", "-plugin", "list"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        custom = [
            l.strip()
            for l in out.splitlines()
            if l.strip()
            and "(built-in)" not in l.lower()
            and "installed:" not in l.lower()
        ]
        return "active" if custom else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["micro", "-plugin", "update"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "micro plugin update failed", error_output=err or out
            )

        if "Nothing to install" in out or "Nothing to update" in out:
            return StepResult("unchanged")

        plugins = []
        for line in out.splitlines():
            m = re.search(
                r"(?:Updated|Installed|Updating)\s+plugin\s+([\w\.\-_]+)",
                line,
                re.IGNORECASE,
            )
            if m:
                plugins.append(m.group(1))
        plugins = list(dict.fromkeys(plugins))

        if plugins:
            count = len(plugins)
            return StepResult(
                "ok",
                f"{count} plugin{'s' if count != 1 else ''} updated",
                details=plugins,
            )

        return StepResult("ok", "updated")


class GhExtensionsModule(BaseModule):
    name = "GitHub CLI"
    key = "gh"
    category = "Development Environment"
    description = "Updates installed GitHub CLI extensions"
    unit_name = "extension"
    unit_name_plural = "extensions"
    default_timeout = 180

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("gh") is None:
            return "not-installed"
        ext_dir = os.path.expanduser("~/.local/share/gh/extensions")
        if os.path.isdir(ext_dir):
            try:
                entries = [e for e in os.listdir(ext_dir) if not e.startswith(".")]
                if entries:
                    return "active"
            except OSError:
                entries = []
        code, out, _ = ctx.run_cmd(
            ["gh", "extension", "list"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        if "no installed extensions found" in out.lower() or not out.strip():
            return "no-targets"
        return "active"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["gh", "extension", "upgrade", "--all"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "gh extension upgrade failed", error_output=err or out
            )

        if "no installed extensions found" in out.lower() or not out.strip():
            return StepResult("unchanged")

        matches = re.findall(
            r"[Uu]pgraded\s+(?:extension\s+)?([\w\.\-\/]+)",
            out,
        )
        if matches:
            details = matches
            count = len(details)
            return StepResult(
                "ok",
                f"{count} extension{'s' if count != 1 else ''} updated",
                details=details,
            )

        return StepResult("ok", "updated")


class SkillsModule(BaseModule):
    name = "Agents"
    key = "skills"
    category = "Development Environment"
    description = "Updates global Agent Skills via npx skills"
    unit_name = "skill"
    unit_name_plural = "skills"
    default_timeout = 240

    @classmethod
    def _find_lock_file(cls) -> str | None:
        xdg_state = os.environ.get("XDG_STATE_HOME")
        if xdg_state and os.path.isabs(xdg_state):
            candidate = os.path.join(xdg_state, "skills", ".skill-lock.json")
            if os.path.isfile(candidate):
                return candidate
        local_state = os.path.expanduser("~/.local/state/skills/.skill-lock.json")
        if os.path.isfile(local_state):
            return local_state
        legacy = os.path.expanduser("~/.agents/.skill-lock.json")
        if os.path.isfile(legacy):
            return legacy
        return None

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("npx") is None:
            return "not-installed"
        lock_file = self._find_lock_file()
        if not lock_file:
            return "no-targets"
        try:
            with open(lock_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                skills = data.get("skills")
                if isinstance(skills, dict):
                    has_updatable = any(
                        isinstance(entry, dict)
                        and entry.get("sourceType") != "local"
                        and (
                            (entry.get("skillFolderHash") and entry.get("skillPath"))
                            or (
                                entry.get("sourceType") == "well-known"
                                and entry.get("sourceBaseUrl")
                            )
                            or bool(entry.get("source"))
                        )
                        for entry in skills.values()
                    )
                    if has_updatable:
                        return "active"
        except (OSError, json.JSONDecodeError, ValueError, TypeError):
            return "unavailable"
        return "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        lock_file = self._find_lock_file()
        env_extra = {}
        xdg_state = os.environ.get("XDG_STATE_HOME")
        if (
            xdg_state
            and os.path.isabs(xdg_state)
            and lock_file
            and not os.path.isfile(
                os.path.join(xdg_state, "skills", ".skill-lock.json")
            )
        ):
            env_extra["XDG_STATE_HOME"] = ""

        code, out, err = ctx.run_cmd(
            ["npx", "-y", "skills", "update", "--global"],
            timeout=self.default_timeout,
            env_extra=env_extra or None,
        )
        if code != 0:
            return StepResult("error", "Skills update failed", error_output=err or out)

        if (
            "All global skills are up to date" in out
            or "No global skills tracked in lock file" in out
            or "No global skills found" in out
        ):
            return StepResult("unchanged")

        skills = []
        for line in out.splitlines():
            line_s = line.strip()
            if re.search(r"[Uu]pdated\s+\d+\s+skill", line_s):
                continue
            m = re.search(r"[Uu]pdated\s+([@\w\.\-\/]+)", line_s)
            if m:
                cand = m.group(1).rstrip("…").rstrip(".")
                if (
                    not cand.isdigit()
                    and "skill" not in cand.lower()
                    and not cand.startswith("from")
                ):
                    skills.append(cand)
        skills = list(dict.fromkeys(skills))

        count = len(skills)
        if count == 0:
            m_cnt = re.search(r"[Uu]pdated\s+(\d+)\s+skill", out)
            if m_cnt:
                count = int(m_cnt.group(1))
            else:
                return StepResult("unchanged")
            return StepResult("ok", f"{count} skill{'s' if count != 1 else ''} updated")

        return StepResult(
            "ok", f"{count} skill{'s' if count != 1 else ''} updated", details=skills
        )


class AntigravityModule(BaseModule):
    name = "Antigravity"
    key = "antigravity"
    category = "Development Environment"
    description = "Updates Antigravity extensions"
    unit_name = "extension"
    unit_name_plural = "extensions"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("antigravity") is None:
            return "not-installed"
        ext_dir = os.path.expanduser("~/.antigravity/extensions")
        if os.path.isdir(ext_dir):
            try:
                subdirs = [
                    d
                    for d in os.listdir(ext_dir)
                    if not d.startswith(".") and os.path.isdir(os.path.join(ext_dir, d))
                ]
                if subdirs:
                    return "active"
            except OSError:
                subdirs = []
        code, out, _ = ctx.run_cmd(
            ["antigravity", "--list-extensions"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip() and not l.startswith("[") and not l.startswith("Warning:")
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["antigravity", "--update-extensions"], timeout=self.default_timeout
        )
        clean_err = "\n".join(
            l for l in err.splitlines() if "antigravityAnalytics" not in l
        ).strip()
        if ctx.command_log:
            ctx.command_log[-1]["stderr"] = clean_err
        if code != 0 and clean_err:
            return StepResult(
                "error", "Antigravity update failed", error_output=clean_err
            )

        if "No extension to update" in out:
            return StepResult("unchanged")

        exts = []
        for line in out.splitlines():
            m = re.search(
                r"Extension\s+'([^']+)'\s+(?:v[^\s]+\s+)?was successfully updated",
                line,
                re.IGNORECASE,
            )
            if not m:
                m = re.search(r"Updated\s+extension\s+([^\s]+)", line, re.IGNORECASE)
            if m:
                exts.append(m.group(1))
        exts = list(dict.fromkeys(exts))

        if exts:
            count = len(exts)
            return StepResult(
                "ok",
                f"{count} extension{'s' if count != 1 else ''} updated",
                details=exts,
            )

        return StepResult("ok", "updated")


class YarnModule(BaseModule):
    name = "Yarn"
    key = "yarn"
    category = "Development Environment"
    description = "Updates globally installed Yarn packages"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("yarn") is None:
            return "not-installed"
        global_files = [
            os.path.expanduser("~/.config/yarn/global/package.json"),
            os.path.expanduser("~/.local/share/yarn/global/package.json"),
            os.path.expanduser("~/.yarn/global/package.json"),
        ]
        xdg_config = os.environ.get("XDG_CONFIG_HOME")
        if xdg_config and os.path.isabs(xdg_config):
            global_files.insert(
                0, os.path.join(xdg_config, "yarn", "global", "package.json")
            )
        for p in global_files:
            if os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict) and bool(data.get("dependencies")):
                        return "active"
                except (OSError, json.JSONDecodeError, ValueError, TypeError):
                    continue
        code, out, _ = ctx.run_cmd(
            ["yarn", "global", "list", "--depth=0"], timeout=10, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip()
            and not l.startswith("yarn global")
            and not l.startswith("Done in")
            and not l.startswith("info ")
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["yarn", "global", "upgrade"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult("error", "yarn upgrade failed", error_output=err or out)

        if "success Already up-to-date" in out:
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class UvModule(BaseModule):
    name = "Uv"
    key = "uv"
    category = "Development Environment"
    description = "Updates uv executable and all installed uv tools"
    unit_name = "tool"
    unit_name_plural = "tools"
    default_timeout = 240

    @staticmethod
    def _is_package_manager_managed(uv_bin: str | None) -> bool:
        if not uv_bin:
            return False
        candidates = [uv_bin]
        try:
            candidates.append(os.path.realpath(uv_bin))
        except OSError:
            pass
        for path in candidates:
            lowered = path.lower()
            if (
                "linuxbrew" in lowered
                or "/opt/homebrew/" in lowered
                or "/usr/local/cellar/" in lowered
                or "/usr/local/opt/uv" in lowered
            ):
                return True
            if platform.system() == "Linux" and path in ("/usr/bin/uv", "/bin/uv"):
                return True
        return False

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("uv") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        pm_managed = self._is_package_manager_managed(ctx.which("uv"))
        self_code = 0
        self_out = ""
        self_err = ""
        if not pm_managed:
            self_code, self_out, self_err = ctx.run_cmd(
                ["uv", "self", "update"], timeout=30
            )
        code, out, err = ctx.run_cmd(
            ["uv", "tool", "upgrade", "--all"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "uv tool upgrade failed", error_output=err or out
            )

        self_updated = False
        if not pm_managed and self_code != 0:
            self_output_combined = (self_err + " " + self_out).lower()
            is_pm_managed = any(
                phrase in self_output_combined
                for phrase in (
                    "standalone installer",
                    "package-manager",
                    "package manager",
                    "not supported",
                    "disable",
                )
            )
            if not is_pm_managed:
                return StepResult(
                    "error",
                    "uv tools were checked, but uv itself could not be updated",
                    error_output=self_err or self_out,
                )
        elif not pm_managed:
            self_combined = f"{self_out}\n{self_err}".lower()
            if self_combined.strip() and not any(
                phrase in self_combined
                for phrase in (
                    "you're on the latest version",
                    "already on the latest",
                    "up to date",
                    "up-to-date",
                )
            ):
                self_updated = True

        tools_combined = f"{out or ''}\n{err or ''}"
        upgraded_tools = list(
            dict.fromkeys(
                re.findall(r"^\s*Updated\s+([\w\.\-_]+)", tools_combined, re.MULTILINE)
            )
        )
        tools_unchanged = (
            "Nothing to upgrade" in tools_combined or not tools_combined.strip()
        )
        if tools_unchanged and not self_updated and not upgraded_tools:
            return StepResult("unchanged")

        details = upgraded_tools if upgraded_tools else (["uv"] if self_updated else [])
        if details:
            count = len(details)
            return StepResult(
                "ok",
                f"{count} tool{'s' if count != 1 else ''} updated",
                details=details,
            )
        return StepResult("ok", "updated")


class PipxModule(BaseModule):
    name = "Pipx"
    key = "pipx"
    category = "Development Environment"
    description = "Updates all pipx-installed CLI applications"
    unit_name = "app"
    unit_name_plural = "apps"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("pipx") is None:
            return "not-installed"
        code, out, _ = ctx.run_cmd(
            ["pipx", "list", "--short"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip() and not l.strip().lower().startswith("nothing")
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["pipx", "upgrade-all"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "pipx upgrade-all failed", error_output=err or out
            )

        if (
            "versions are already at latest" in out.lower()
            or "no packages to upgrade" in out.lower()
        ):
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class PoetryModule(BaseModule):
    name = "Poetry"
    key = "poetry"
    category = "Development Environment"
    description = "Updates Poetry packaging tool"
    default_timeout = 180

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("poetry") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["poetry", "self", "update"], timeout=self.default_timeout
        )
        combined = f"{out or ''}\n{err or ''}".lower()
        if code != 0:
            if any(
                phrase in combined
                for phrase in (
                    'command "self update" is not defined',
                    "not defined",
                    "not installed via",
                    "externally managed",
                    "pipx",
                    "homebrew",
                )
            ):
                return StepResult("unchanged")
            return StepResult("error", "poetry update failed", error_output=err or out)

        if "You are using the latest version" in out:
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class CondaModule(BaseModule):
    name = "Conda"
    key = "conda"
    category = "Development Environment"
    description = "Updates Conda base environment packages"
    default_timeout = 900

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("conda") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["conda", "update", "-n", "base", "--all", "-y"],
            timeout=self.default_timeout,
        )
        if code != 0:
            return StepResult("error", "conda update failed", error_output=err or out)

        if "# All requested packages already installed" in out:
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class CargoUpdateModule(BaseModule):
    name = "Cargo"
    key = "cargo"
    category = "Development Environment"
    description = "Updates installed cargo crates via cargo-update"
    unit_name = "crate"
    unit_name_plural = "crates"
    default_timeout = 1200

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("cargo-install-update") is None:
            return "not-installed"
        code, out, _ = ctx.run_cmd(
            ["cargo", "install", "--list"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip() and not l.strip().endswith(":")
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["cargo", "install-update", "-a"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "cargo install-update failed", error_output=err or out
            )

        if "No packages need updating" in out or "Everything is up to date" in out:
            return StepResult("unchanged")

        matches = re.findall(
            r"(?:Updating\s+)?([\w\.\-_]+)\s+(?:from\s+v?[\w\.\-_]+\s+to|->)\s+v?([\w\.\-_]+)",
            out,
        )
        if matches:
            details = [crate for crate, _ in matches]
            return StepResult(
                "ok",
                f"{len(details)} crate{'s' if len(details) != 1 else ''} updated",
                details=details,
            )

        return StepResult("ok", "updated")


class ComposerModule(BaseModule):
    name = "Composer"
    key = "composer"
    category = "Development Environment"
    description = "Updates Composer executable and global dependencies"
    default_timeout = 240

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("composer") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        self_code, self_out, self_err = ctx.run_cmd(
            ["composer", "self-update"], timeout=60
        )
        code, out, err = ctx.run_cmd(
            ["composer", "global", "update"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "composer global update failed", error_output=err or out
            )

        self_updated = False
        if self_code != 0:
            self_combined = f"{self_out}\n{self_err}".lower()
            is_pm_managed = any(
                phrase in self_combined
                for phrase in (
                    'command "self-update" is not defined',
                    "not defined",
                    "disabled",
                    "package manager",
                    "permission denied",
                )
            )
            if not is_pm_managed:
                return StepResult(
                    "error",
                    "Composer global packages were checked, but Composer itself could not be updated",
                    error_output=self_err or self_out,
                )
        else:
            self_combined = f"{self_out}\n{self_err}".lower()
            if (
                "already using" not in self_combined
                and "up to date" not in self_combined
                and self_combined.strip()
            ):
                self_updated = True

        combined = f"{out or ''}\n{err or ''}"
        if not self_updated and (
            "Nothing to modify in lock file" in combined
            or "Nothing to install" in combined
            or not combined.strip()
        ):
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class GemModule(BaseModule):
    name = "Ruby"
    key = "gem"
    category = "Development Environment"
    description = "Updates RubyGems system and installed gems"
    unit_name = "gem"
    unit_name_plural = "gems"
    default_timeout = 300

    def _availability(self, ctx: UpdateContext) -> str:
        gem_bin = ctx.which("gem")
        if gem_bin is None:
            return "not-installed"

        # On macOS, Apple's built-in system ruby (/usr/bin/gem) is SIP-protected and read-only
        if platform.system() == "Darwin" and (
            gem_bin == "/usr/bin/gem" or gem_bin.startswith("/System/")
        ):
            return "no-targets"

        code, out, _ = ctx.run_cmd(
            ["gem", "list", "--local"], timeout=5, read_only=True
        )
        if code != 0:
            return "unavailable"
        has_custom_gems = False
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith("***"):
                continue
            m = re.search(r"\(([^)]+)\)", line)
            if m:
                versions = [v.strip() for v in m.group(1).split(",")]
                if any(not v.startswith("default:") for v in versions):
                    has_custom_gems = True
                    break
        return "active" if has_custom_gems else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    @staticmethod
    def _is_homebrew_managed(gem_bin: str) -> bool:
        candidates = [gem_bin]
        try:
            candidates.append(os.path.realpath(gem_bin))
        except OSError:
            pass
        for path in candidates:
            lowered = path.lower()
            if (
                "linuxbrew" in lowered
                or "/opt/homebrew/" in lowered
                or "/usr/local/cellar/" in lowered
                or "/usr/local/opt/ruby" in lowered
            ):
                return True
        return False

    @staticmethod
    def _is_system_gem(gem_bin: str) -> bool:
        candidates = [gem_bin]
        try:
            candidates.append(os.path.realpath(gem_bin))
        except OSError:
            pass
        return platform.system() == "Linux" and any(
            path == "/usr/bin/gem" for path in candidates
        )

    @staticmethod
    def _is_package_manager_managed(gem_bin: str) -> bool:
        return GemModule._is_homebrew_managed(gem_bin) or GemModule._is_system_gem(
            gem_bin
        )

    @staticmethod
    def _parse_updated_gems(output: str) -> list[str]:
        updated: list[str] = []
        for line in output.splitlines():
            line_s = line.strip()
            if not line_s:
                continue
            m_sys = re.search(r"Installing RubyGems\s+", line_s)
            if m_sys:
                updated.append("rubygems-update")
                continue
            m_upd = re.match(r"Updating\s+([\w\.\-_]+)\s*$", line_s)
            if m_upd and m_upd.group(1).lower() != "installed":
                updated.append(m_upd.group(1))
                continue
            m_list = re.match(r"Gems updated:\s*(.+)$", line_s)
            if m_list:
                for token in m_list.group(1).split():
                    cleaned = token.strip(",")
                    if cleaned:
                        updated.append(cleaned)
        return list(dict.fromkeys(updated))

    def run(self, ctx: UpdateContext) -> StepResult:
        gem_bin = ctx.which("gem") or "gem"
        pm_managed = self._is_package_manager_managed(gem_bin)

        outputs: list[str] = []
        errors: list[str] = []

        if not pm_managed:
            s_code, s_out, s_err = ctx.run_cmd(
                [gem_bin, "update", "--system"], timeout=self.default_timeout
            )
            s_combined = (s_out or "") + "\n" + (s_err or "")
            if (
                "Gem::FilePermissionError" in s_combined
                or "write permissions" in s_combined.lower()
                or "permission denied" in s_combined.lower()
            ):
                return StepResult(
                    "warning",
                    "RubyGems directory is not writable (permission denied)",
                    error_output=s_err or s_out,
                )
            if s_code != 0:
                return StepResult(
                    "error", "gem update failed", error_output=s_err or s_out
                )
            outputs.append(s_out or "")

            g_code, g_out, g_err = ctx.run_cmd(
                [gem_bin, "update", "--no-document"], timeout=self.default_timeout
            )
            g_combined = (g_out or "") + "\n" + (g_err or "")
            if (
                "Gem::FilePermissionError" in g_combined
                or "write permissions" in g_combined.lower()
                or "permission denied" in g_combined.lower()
            ):
                return StepResult(
                    "warning",
                    "RubyGems directory is not writable (permission denied)",
                    error_output=g_err or g_out,
                )
            if g_code != 0:
                errors.append(g_err or g_out)
            else:
                outputs.append(g_out or "")
        else:
            # Homebrew or distro-managed Ruby: never run `gem update --system` as it
            # overwrites Cellar/system files and breaks package manager linking.
            # Homebrew gemdir is user-writable so update Homebrew gems directly;
            # distro /usr/bin/gem requires --user-install.
            gem_args = (
                [gem_bin, "update", "--user-install", "--no-document"]
                if self._is_system_gem(gem_bin)
                else [gem_bin, "update", "--no-document"]
            )
            g_code, g_out, g_err = ctx.run_cmd(gem_args, timeout=self.default_timeout)
            g_combined = (g_out or "") + "\n" + (g_err or "")
            if (
                "Gem::FilePermissionError" in g_combined
                or "write permissions" in g_combined.lower()
                or "permission denied" in g_combined.lower()
            ):
                return StepResult(
                    "warning",
                    "RubyGems directory is not writable (permission denied)",
                    error_output=g_err or g_out,
                )
            if g_code != 0:
                errors.append(g_err or g_out)
            else:
                outputs.append(g_out or "")

        if errors:
            return StepResult(
                "error", "gem update failed", error_output="\n".join(errors)
            )

        combined_out = "\n".join(outputs)
        updated = self._parse_updated_gems(combined_out)
        if updated:
            count = len(updated)
            return StepResult(
                "ok",
                f"{count} gem{'s' if count != 1 else ''} updated",
                details=updated,
            )

        if (
            "Latest version already installed" in combined_out
            or "Nothing to update" in combined_out
            or not combined_out.strip()
        ):
            return StepResult("unchanged")

        return StepResult("unchanged")


class MiseModule(BaseModule):
    name = "Mise"
    key = "mise"
    category = "Development Environment"
    description = "Updates mise CLI and installed dev toolchains"
    default_timeout = 600

    def is_available(self, ctx: UpdateContext) -> bool:
        return ctx.which("mise") is not None

    def run(self, ctx: UpdateContext) -> StepResult:
        self_code, self_out, self_err = ctx.run_cmd(
            ["mise", "self-update", "-y"], timeout=60
        )
        code, out, err = ctx.run_cmd(
            ["mise", "upgrade", "-y"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult("error", "mise upgrade failed", error_output=err or out)

        self_updated = False
        if self_code != 0:
            self_combined = f"{self_out}\n{self_err}".lower()
            is_pm_managed = any(
                phrase in self_combined
                for phrase in (
                    "homebrew",
                    "package manager",
                    "apt",
                    "dnf",
                    "pacman",
                    "cargo",
                    "self-update is disabled",
                    "not supported",
                    "cannot self-update",
                )
            )
            if not is_pm_managed:
                return StepResult(
                    "error",
                    "Toolchains were checked, but mise itself could not be updated",
                    error_output=self_err or self_out,
                )
        else:
            self_combined = f"{self_out}\n{self_err}".lower()
            if (
                self_combined.strip()
                and "already up to date" not in self_combined
                and "already on the latest" not in self_combined
            ):
                self_updated = True

        combined = f"{out or ''}\n{err or ''}".lower()
        if not self_updated and (
            not combined.strip()
            or "all tools are up to date" in combined
            or "nothing to upgrade" in combined
        ):
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class AsdfModule(BaseModule):
    name = "Asdf"
    key = "asdf"
    category = "Development Environment"
    description = "Updates asdf version manager plugins"
    unit_name = "plugin"
    unit_name_plural = "plugins"
    default_timeout = 180

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("asdf") is None:
            return "not-installed"
        plugins_dir = os.path.expanduser("~/.asdf/plugins")
        if os.path.isdir(plugins_dir):
            try:
                entries = [e for e in os.listdir(plugins_dir) if not e.startswith(".")]
                if entries:
                    return "active"
            except OSError:
                entries = []
        code, out, _ = ctx.run_cmd(
            ["asdf", "plugin", "list"], timeout=10, read_only=True
        )
        if code != 0:
            return "unavailable"
        lines = [
            l.strip()
            for l in out.splitlines()
            if l.strip() and "no plugins" not in l.lower()
        ]
        return "active" if lines else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["asdf", "plugin", "update", "--all"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "asdf plugin update failed", error_output=err or out
            )

        lines = [
            line.strip().lower() for line in (out or "").splitlines() if line.strip()
        ]
        if not lines or all(
            "already up to date" in line or "up-to-date" in line for line in lines
        ):
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class NeovimModule(BaseModule):
    name = "Neovim"
    key = "neovim"
    category = "Development Environment"
    description = "Updates Neovim plugins via Lazy.nvim"
    unit_name = "plugin"
    unit_name_plural = "plugins"
    default_timeout = 180

    def is_available(self, ctx: UpdateContext) -> bool:
        if ctx.which("nvim") is None:
            return False
        lazy_dir = os.path.expanduser("~/.local/share/nvim/lazy")
        return os.path.isdir(lazy_dir)

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["nvim", "--headless", "+Lazy! sync", "+qa"], timeout=self.default_timeout
        )
        if code != 0:
            return StepResult(
                "error", "Neovim Lazy sync failed", error_output=err or out
            )

        combined = f"{out or ''}\n{err or ''}".lower()
        if (
            not combined.strip()
            or "0 updated" in combined
            or "already up to date" in combined
        ):
            return StepResult("unchanged")

        return StepResult("ok", "updated")


class TmuxPluginsModule(BaseModule):
    name = "Tmux"
    key = "tmux"
    category = "Development Environment"
    description = "Updates tmux plugins via TPM"
    unit_name = "plugin"
    unit_name_plural = "plugins"
    default_timeout = 120

    def is_available(self, ctx: UpdateContext) -> bool:
        tpm_script = os.path.expanduser("~/.tmux/plugins/tpm/bin/update_plugins")
        return os.path.isfile(tpm_script)

    def run(self, ctx: UpdateContext) -> StepResult:
        tpm_script = os.path.expanduser("~/.tmux/plugins/tpm/bin/update_plugins")
        code, out, err = ctx.run_cmd([tpm_script, "all"], timeout=self.default_timeout)
        if code != 0:
            return StepResult("error", "TPM update failed", error_output=err or out)

        combined = f"{out or ''}\n{err or ''}".lower()
        if (
            "already up to date" in combined
            and "updating" not in combined
            and "updated" not in combined
        ) or not combined.strip():
            return StepResult("unchanged")

        return StepResult("ok", "updated")
