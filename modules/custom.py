"""
User-defined custom commands module.
Executes custom commands defined in the SystemUpdater config file ([pre_commands], [commands], [post_commands]).
"""

from modules.base import BaseModule, UpdateContext
from ui import StepResult

_STATUS_PREFIX = "SYSUPDATE_STATUS="


def _parse_status_marker(stdout: str) -> StepResult | None:
    """Parse optional trailing SYSUPDATE_STATUS= marker from custom command stdout."""
    last_value = ""
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith(_STATUS_PREFIX):
            last_value = stripped[len(_STATUS_PREFIX) :].strip()

    if not last_value:
        return None

    kind, _, msg = last_value.partition(":")
    kind_norm = kind.strip().lower()
    message = msg.strip()

    if kind_norm == "unchanged":
        return StepResult("unchanged", message)
    if kind_norm == "ok":
        return StepResult("ok", message or "Completed")
    if kind_norm in ("warn", "warning"):
        return StepResult("warning", message or "Completed with warnings")
    return None


class CustomCommandModule(BaseModule):
    def __init__(
        self,
        name: str,
        command: str,
        category: str = "Custom Commands",
        key: str = "custom",
    ):
        self.name = name
        self.command = command
        self.category = category
        self.key = key
        self.description = f"User custom command: {command}"
        self.requires_sudo = "sudo" in command

    def is_available(self, ctx: UpdateContext) -> bool:
        return bool(self.command.strip())

    def run(self, ctx: UpdateContext) -> StepResult:
        # Execute using bash to support pipes and shell builtins if needed
        cmd = ["bash", "-c", self.command]
        code, out, err = ctx.run_cmd(cmd, timeout=300)

        if code != 0:
            return StepResult("error", "Custom command failed", error_output=err or out)

        parsed = _parse_status_marker(out)
        if parsed is not None:
            return parsed

        return StepResult("ok", "Completed")
